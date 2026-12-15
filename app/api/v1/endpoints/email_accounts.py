"""Email account OAuth 2.0 connection, management, sync, and webhook endpoints."""

from __future__ import annotations

import base64
import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, Query, Request, status
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import TenantContext, require_org_permission
from app.api.v1.dependencies import get_db_session, get_email_ingestion_service
from app.core.exceptions import BadRequestError
from app.modules.email_ingestion.models import EmailAccountProvider
from app.modules.email_ingestion.schemas import (
    EmailAccountListResponse,
    EmailAccountRead,
    EmailAccountUpdate,
    EmailOAuthCallbackResponse,
    EmailOAuthConnectRequest,
    EmailOAuthConnectResponse,
    EmailSyncHistoryListResponse,
    EmailSyncTriggerResponse,
    EmailWebhookAckResponse,
)
from app.modules.email_ingestion.service import EmailIngestionService

router = APIRouter(prefix="/email-accounts", tags=["Email Ingestion"])


class OAuthCallbackPayload(BaseModel):
    """Authenticated API payload for completing an OAuth authorization code exchange."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=4096)
    state: str = Field(min_length=1, max_length=2048)


@router.post(
    "/connect",
    response_model=EmailOAuthConnectResponse,
    status_code=status.HTTP_200_OK,
    summary="Initiate OAuth 2.0 PKCE consent flow for Gmail or Microsoft Outlook",
)
async def initiate_email_oauth_connect(
    payload: EmailOAuthConnectRequest,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.connect"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailOAuthConnectResponse:
    result = await email_service.initiate_oauth_connect(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        payload=payload,
    )
    await db_session.commit()
    return result


@router.get(
    "/gmail/callback",
    response_model=EmailOAuthCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="Gmail OAuth 2.0 browser redirect callback (verified via signed PKCE state)",
)
async def gmail_oauth_callback_get(
    code: Annotated[str, Query(min_length=1, max_length=4096)],
    state: Annotated[str, Query(min_length=1, max_length=2048)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailOAuthCallbackResponse:
    result = await email_service.complete_oauth_callback(
        db_session,
        provider_enum=EmailAccountProvider.GMAIL,
        code=code,
        state=state,
    )
    await db_session.commit()
    return result


@router.post(
    "/gmail/callback",
    response_model=EmailOAuthCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="Complete Gmail OAuth 2.0 code exchange within authenticated organization scope",
)
async def gmail_oauth_callback_post(
    payload: OAuthCallbackPayload,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.connect"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailOAuthCallbackResponse:
    result = await email_service.complete_oauth_callback(
        db_session,
        provider_enum=EmailAccountProvider.GMAIL,
        code=payload.code,
        state=payload.state,
        actor=tenant.principal,
        expected_organization_id=tenant.organization_id,
    )
    await db_session.commit()
    return result


@router.get(
    "/microsoft/callback",
    response_model=EmailOAuthCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="Microsoft Outlook OAuth 2.0 browser redirect callback (verified via signed state)",
)
async def microsoft_oauth_callback_get(
    code: Annotated[str, Query(min_length=1, max_length=4096)],
    state: Annotated[str, Query(min_length=1, max_length=2048)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailOAuthCallbackResponse:
    result = await email_service.complete_oauth_callback(
        db_session,
        provider_enum=EmailAccountProvider.MICROSOFT,
        code=code,
        state=state,
    )
    await db_session.commit()
    return result


@router.post(
    "/microsoft/callback",
    response_model=EmailOAuthCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="Complete Microsoft Outlook OAuth 2.0 code exchange within organization scope",
)
async def microsoft_oauth_callback_post(
    payload: OAuthCallbackPayload,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.connect"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailOAuthCallbackResponse:
    result = await email_service.complete_oauth_callback(
        db_session,
        provider_enum=EmailAccountProvider.MICROSOFT,
        code=payload.code,
        state=payload.state,
        actor=tenant.principal,
        expected_organization_id=tenant.organization_id,
    )
    await db_session.commit()
    return result


@router.get(
    "",
    response_model=EmailAccountListResponse,
    status_code=status.HTTP_200_OK,
    summary="List connected recruitment email accounts in organization scope",
)
async def list_email_accounts(
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
    include_disconnected: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EmailAccountListResponse:
    return await email_service.list_accounts(
        db_session,
        organization_id=tenant.organization_id,
        limit=limit,
        offset=offset,
        include_disconnected=include_disconnected,
    )


@router.get(
    "/{account_id}",
    response_model=EmailAccountRead,
    status_code=status.HTTP_200_OK,
    summary="Get a connected recruitment email account by ID",
)
async def get_email_account(
    account_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailAccountRead:
    return await email_service.get_account(
        db_session, organization_id=tenant.organization_id, account_id=account_id
    )


@router.patch(
    "/{account_id}",
    response_model=EmailAccountRead,
    status_code=status.HTTP_200_OK,
    summary="Update sync schedule or ingestion filter rules for an email account",
)
async def update_email_account(
    account_id: UUID,
    payload: EmailAccountUpdate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.update"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailAccountRead:
    updated = await email_service.update_account(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        account_id=account_id,
        payload=payload,
    )
    await db_session.commit()
    return updated


@router.delete(
    "/{account_id}",
    response_model=EmailAccountRead,
    status_code=status.HTTP_200_OK,
    summary="Disconnect an email account, revoke provider tokens, and purge stored secrets",
)
async def disconnect_email_account(
    account_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.disconnect"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailAccountRead:
    disconnected = await email_service.disconnect_account(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        account_id=account_id,
    )
    await db_session.commit()
    return disconnected


@router.post(
    "/{account_id}/sync",
    response_model=EmailSyncTriggerResponse,
    status_code=status.HTTP_200_OK,
    summary="Manually synchronize a connected recruitment inbox and extract resume attachments",
)
async def trigger_email_sync(
    account_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.sync"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailSyncTriggerResponse:
    result = await email_service.sync_account(
        db_session,
        organization_id=tenant.organization_id,
        account_id=account_id,
        actor_user_id=tenant.principal.user_id,
    )
    await db_session.commit()
    return result


@router.get(
    "/{account_id}/sync-history",
    response_model=EmailSyncHistoryListResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronization execution history for an email account",
)
async def list_email_sync_history(
    account_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_accounts.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EmailSyncHistoryListResponse:
    return await email_service.list_sync_history(
        db_session,
        organization_id=tenant.organization_id,
        account_id=account_id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/webhooks/gmail",
    response_model=EmailWebhookAckResponse,
    status_code=status.HTTP_200_OK,
    summary="Receive Gmail Pub/Sub push notification verified via token",
)
async def receive_gmail_webhook(
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
    body: Annotated[dict[str, Any], Body()],
    x_goog_channel_token: Annotated[str | None, Header()] = None,
    token: Annotated[str | None, Query()] = None,
) -> EmailWebhookAckResponse:
    verification_token = x_goog_channel_token or token
    email_address: str | None = None
    history_id: str | None = None

    if "message" in body and isinstance(body["message"], dict):
        raw_data = body["message"].get("data")
        if isinstance(raw_data, str) and raw_data:
            try:
                decoded = json.loads(base64.b64decode(raw_data).decode("utf-8"))
                email_address = decoded.get("emailAddress")
                history_id = str(decoded.get("historyId")) if decoded.get("historyId") else None
            except Exception as exc:
                raise BadRequestError("Malformed Gmail Pub/Sub message payload.") from exc
    else:
        email_address = body.get("emailAddress") or body.get("email_address")
        history_id = body.get("historyId") or body.get("history_id")

    if not email_address:
        raise BadRequestError("Gmail webhook notification missing emailAddress.")

    ack = await email_service.handle_gmail_webhook(
        db_session,
        verification_token=verification_token,
        email_address=str(email_address),
        history_id=str(history_id) if history_id else None,
    )
    await db_session.commit()
    return ack


@router.post(
    "/webhooks/microsoft",
    response_model=EmailWebhookAckResponse,
    status_code=status.HTTP_200_OK,
    summary="Receive Microsoft Graph change notifications and validation handshake",
)
async def receive_microsoft_webhook(
    request: Request,
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
    validation_token: Annotated[str | None, Query(alias="validationToken")] = None,
) -> Response:
    if validation_token is not None:
        return PlainTextResponse(content=validation_token, status_code=status.HTTP_200_OK)

    payload = await request.json()
    notifications = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(notifications, list):
        raise BadRequestError("Microsoft webhook notification requires a 'value' list.")

    ack = await email_service.handle_microsoft_webhook(
        db_session,
        notifications=[n for n in notifications if isinstance(n, dict)],
    )
    await db_session.commit()
    return Response(content=ack.model_dump_json(), media_type="application/json")
