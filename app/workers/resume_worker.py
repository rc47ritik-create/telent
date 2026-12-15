"""M4 asynchronous worker consuming Redis resume tasks, DB retries, and scheduled email polling."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import socket
from datetime import UTC, datetime
from uuid import UUID

from app.core.config import Settings, load_settings
from app.core.logging import configure_logging
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from app.modules.applications.repository import ApplicationRepository
from app.modules.applications.service import ApplicationService
from app.modules.audit.service import AuditService
from app.modules.authorization.service import AuthorizationService
from app.modules.candidates.service import CandidateService
from app.modules.email_ingestion.models import EmailSyncTrigger
from app.modules.email_ingestion.repository import EmailIngestionRepository
from app.modules.email_ingestion.service import EmailIngestionService
from app.modules.jobs.service import JobService
from app.modules.resume_processing.extraction import DocumentExtractor
from app.modules.resume_processing.file_storage import (
    MalwareScannerProvider,
    ObjectStorageProvider,
    PolicyMalwareScanner,
    build_object_storage_provider,
)
from app.modules.resume_processing.ocr import OCRProvider, build_ocr_provider
from app.modules.resume_processing.parsing import ResumeParser, build_resume_parser
from app.modules.resume_processing.repository import ResumeProcessingRepository
from app.modules.resume_processing.service import ResumeProcessingService
from app.workers.contracts import QueueNamespace
from app.workers.dispatcher import RedisTaskDispatcher

logger = logging.getLogger("app.workers.resume_worker")


class ResumeAndEmailWorker:
    """Async background worker processing queued resumes, retries, and scheduled email syncs."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager,
        redis_manager: RedisManager,
        resume_service: ResumeProcessingService,
        email_service: EmailIngestionService,
        dispatcher: RedisTaskDispatcher,
        worker_id: str | None = None,
    ) -> None:
        self._settings = settings
        self._db = db_manager
        self._redis = redis_manager
        self._resumes = resume_service
        self._emails = email_service
        self._dispatcher = dispatcher
        self._resume_repo = ResumeProcessingRepository()
        self._email_repo = EmailIngestionRepository()
        self._worker_id = worker_id or f"worker-{socket.gethostname()}"
        self._stop_event = asyncio.Event()

    def request_stop(self) -> None:
        """Signal the worker loop to exit gracefully after current unit of work."""
        self._stop_event.set()

    async def publish_heartbeat(self) -> None:
        """Record live worker heartbeat in Redis for health diagnostics."""
        key = f"{self._settings.REDIS_KEY_PREFIX}:worker:heartbeat:{self._worker_id}"
        await self._redis.client.setex(
            key,
            self._settings.RESUME_WORKER_HEARTBEAT_TTL_SECONDS,
            datetime.now(tz=UTC).isoformat(),
        )

    async def process_once(self) -> dict[str, int]:
        """Execute one worker pass: Redis queue, due/stale DB jobs, and inbox polling."""
        await self.publish_heartbeat()
        resumes_executed = 0
        emails_synced = 0

        # 1. Drain immediately queued Redis resume tasks
        while True:
            envelope = await self._dispatcher.pop_next(
                QueueNamespace.RESUME_PARSING, timeout_seconds=0
            )
            if envelope is None:
                break
            raw_job_id = envelope.payload.get("job_id")
            if not raw_job_id:
                continue
            force_ocr = bool(envelope.payload.get("force_ocr", False))
            async with self._db.transaction() as session:
                await self._resumes.pipeline.execute_job(
                    session,
                    job_id=UUID(str(raw_job_id)),
                    worker_id=self._worker_id,
                    force_ocr=force_ocr,
                )
            resumes_executed += 1

        # 2. Pick up due retries, missed dispatches, or crash-orphaned stale locks from DB
        async with self._db.session() as session:
            due_job_ids = await self._resume_repo.list_due_or_stale_job_ids(
                session, now=datetime.now(tz=UTC), limit=10
            )
        for job_id in due_job_ids:
            async with self._db.transaction() as session:
                await self._resumes.pipeline.execute_job(
                    session,
                    job_id=job_id,
                    worker_id=self._worker_id,
                )
            resumes_executed += 1

        # 3. Poll active email accounts due for scheduled sync
        async with self._db.session() as session:
            due_accounts = await self._email_repo.list_accounts_due_for_polling(
                session, now=datetime.now(tz=UTC), limit=10
            )
            due_pairs = [(acc.organization_id, acc.id) for acc in due_accounts]

        for org_id, acc_id in due_pairs:
            try:
                async with self._db.transaction() as session:
                    await self._emails.sync_account(
                        session,
                        organization_id=org_id,
                        account_id=acc_id,
                        trigger=EmailSyncTrigger.POLLING,
                    )
                emails_synced += 1
            except Exception:
                logger.warning(
                    "worker.email_sync.failed",
                    extra={"organization_id": str(org_id), "email_account_id": str(acc_id)},
                )

        return {"resumes_executed": resumes_executed, "emails_synced": emails_synced}

    async def run_forever(self) -> None:
        """Continuously process queues and scheduled email polling until stop signal."""
        logger.info("worker.started", extra={"worker_id": self._worker_id})
        while not self._stop_event.is_set():
            try:
                stats = await self.process_once()
                if stats["resumes_executed"] == 0 and stats["emails_synced"] == 0:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(
                            self._stop_event.wait(),
                            timeout=self._settings.RESUME_WORKER_POLL_INTERVAL_SECONDS,
                        )
            except Exception:
                logger.exception("worker.loop.error", extra={"worker_id": self._worker_id})
                await asyncio.sleep(self._settings.RESUME_WORKER_POLL_INTERVAL_SECONDS)
        logger.info("worker.stopped", extra={"worker_id": self._worker_id})


def build_worker(
    settings: Settings | None = None,
    *,
    db_manager: DatabaseManager | None = None,
    redis_manager: RedisManager | None = None,
    object_storage: ObjectStorageProvider | None = None,
    malware_scanner: MalwareScannerProvider | None = None,
    ocr_provider: OCRProvider | None = None,
    resume_parser: ResumeParser | None = None,
) -> tuple[ResumeAndEmailWorker, DatabaseManager, RedisManager]:
    """Wire worker dependencies cleanly sharing M1-M4 domain services."""
    resolved_settings = settings or load_settings()
    resolved_db = db_manager or DatabaseManager(resolved_settings)
    resolved_redis = redis_manager or RedisManager(resolved_settings)
    audit_service = AuditService()
    authz_service = AuthorizationService(audit_service=audit_service)
    app_repo = ApplicationRepository()
    job_service = JobService(audit_service=audit_service)
    candidate_service = CandidateService(
        audit_service=audit_service,
        application_counter=app_repo.count_for_candidate,
    )
    application_service = ApplicationService(
        app_repo=app_repo,
        job_service=job_service,
        candidate_service=candidate_service,
        authz_service=authz_service,
        audit_service=audit_service,
    )

    storage = object_storage or build_object_storage_provider(resolved_settings)
    scanner = malware_scanner or PolicyMalwareScanner(resolved_settings)
    ocr = ocr_provider or build_ocr_provider(resolved_settings)
    extractor = DocumentExtractor(resolved_settings, ocr)
    parser = resume_parser or build_resume_parser(resolved_settings)
    dispatcher = RedisTaskDispatcher(settings=resolved_settings, redis_manager=resolved_redis)

    resume_service = ResumeProcessingService(
        settings=resolved_settings,
        storage=storage,
        scanner=scanner,
        extractor=extractor,
        parser=parser,
        candidate_service=candidate_service,
        job_service=job_service,
        application_service=application_service,
        authz_service=authz_service,
        audit_service=audit_service,
        dispatcher=dispatcher,
    )
    email_service = EmailIngestionService(
        settings=resolved_settings,
        audit_service=audit_service,
        resume_intake=resume_service,
    )
    worker = ResumeAndEmailWorker(
        settings=resolved_settings,
        db_manager=resolved_db,
        redis_manager=resolved_redis,
        resume_service=resume_service,
        email_service=email_service,
        dispatcher=dispatcher,
    )
    return worker, resolved_db, resolved_redis


async def _main_async() -> None:
    settings = load_settings()
    configure_logging(settings)
    worker, db_manager, redis_manager = build_worker(settings)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.request_stop)

    await db_manager.startup()
    await redis_manager.startup()
    try:
        await worker.run_forever()
    finally:
        await redis_manager.shutdown()
        await db_manager.shutdown()


def main() -> None:
    """CLI entrypoint (`python -m app.workers.resume_worker`)."""
    asyncio.run(_main_async())


if __name__ == "__main__":
    main()
