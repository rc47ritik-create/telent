"""Enterprise Candidate Management domain module."""

from app.modules.candidates.filters import (
    CandidateFilterParams,
    CandidateSortField,
    CandidateSortOrder,
)
from app.modules.candidates.models import Candidate, CandidateProfileStatus, CandidateSource
from app.modules.candidates.repository import CandidateRepository
from app.modules.candidates.schemas import (
    CandidateApplicationHistoryItem,
    CandidateCreate,
    CandidateDeleteResponse,
    CandidateDuplicateCheckResponse,
    CandidateHistoryResponse,
    CandidateListResponse,
    CandidateRead,
    CandidateStatusTransitionSummary,
    CandidateUpdate,
    normalize_candidate_email,
    normalize_phone_number,
)
from app.modules.candidates.service import CandidateService

__all__ = [
    "Candidate",
    "CandidateApplicationHistoryItem",
    "CandidateCreate",
    "CandidateDeleteResponse",
    "CandidateDuplicateCheckResponse",
    "CandidateFilterParams",
    "CandidateHistoryResponse",
    "CandidateListResponse",
    "CandidateProfileStatus",
    "CandidateRead",
    "CandidateRepository",
    "CandidateService",
    "CandidateSortField",
    "CandidateSortOrder",
    "CandidateSource",
    "CandidateStatusTransitionSummary",
    "CandidateUpdate",
    "normalize_candidate_email",
    "normalize_phone_number",
]
