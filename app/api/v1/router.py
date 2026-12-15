"""Version 1 API router aggregating M1, M2, M3, and M4 domain routers."""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    applications,
    audit,
    auth,
    candidates,
    email_accounts,
    health,
    ingested_emails,
    jobs,
    organizations,
    resume_reviews,
    resumes,
    statistics,
    system,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(system.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(organizations.router)
api_v1_router.include_router(audit.router)
api_v1_router.include_router(jobs.router)
api_v1_router.include_router(candidates.router)
api_v1_router.include_router(applications.router)
api_v1_router.include_router(statistics.router)
api_v1_router.include_router(email_accounts.router)
api_v1_router.include_router(ingested_emails.router)
api_v1_router.include_router(resumes.router)
api_v1_router.include_router(resume_reviews.router)
api_v1_router.include_router(resume_reviews.candidate_history_router)

# Future Milestone Router Extension Points:
# - M5: knowledge_base & RAG router
# - M6: AI matching router
# - M7-M10: interview orchestration & evaluation routers
