"""Skill normalization, categorization, experience calculation, and untrusted text sanitization."""

from __future__ import annotations

import re

from app.modules.resume_processing.schemas import ParsedEmploymentItem, ParsedSkillGroup

_SKILL_CANONICAL_MAP: dict[str, tuple[str, str]] = {
    "python": ("Python", "programming_languages"),
    "py": ("Python", "programming_languages"),
    "java": ("Java", "programming_languages"),
    "javascript": ("JavaScript", "programming_languages"),
    "js": ("JavaScript", "programming_languages"),
    "typescript": ("TypeScript", "programming_languages"),
    "ts": ("TypeScript", "programming_languages"),
    "go": ("Go", "programming_languages"),
    "golang": ("Go", "programming_languages"),
    "rust": ("Rust", "programming_languages"),
    "c++": ("C++", "programming_languages"),
    "c#": ("C#", "programming_languages"),
    "sql": ("SQL", "programming_languages"),
    "fastapi": ("FastAPI", "frameworks_libraries"),
    "django": ("Django", "frameworks_libraries"),
    "flask": ("Flask", "frameworks_libraries"),
    "react": ("React", "frameworks_libraries"),
    "reactjs": ("React", "frameworks_libraries"),
    "next.js": ("Next.js", "frameworks_libraries"),
    "nextjs": ("Next.js", "frameworks_libraries"),
    "node.js": ("Node.js", "frameworks_libraries"),
    "nodejs": ("Node.js", "frameworks_libraries"),
    "spring boot": ("Spring Boot", "frameworks_libraries"),
    "sqlalchemy": ("SQLAlchemy", "frameworks_libraries"),
    "pydantic": ("Pydantic", "frameworks_libraries"),
    "pytorch": ("PyTorch", "frameworks_libraries"),
    "tensorflow": ("TensorFlow", "frameworks_libraries"),
    "postgresql": ("PostgreSQL", "databases"),
    "postgres": ("PostgreSQL", "databases"),
    "pgvector": ("pgvector", "databases"),
    "mysql": ("MySQL", "databases"),
    "mongodb": ("MongoDB", "databases"),
    "redis": ("Redis", "databases"),
    "elasticsearch": ("Elasticsearch", "databases"),
    "aws": ("AWS", "cloud_devops"),
    "amazon web services": ("AWS", "cloud_devops"),
    "gcp": ("GCP", "cloud_devops"),
    "google cloud": ("GCP", "cloud_devops"),
    "azure": ("Azure", "cloud_devops"),
    "docker": ("Docker", "cloud_devops"),
    "kubernetes": ("Kubernetes", "cloud_devops"),
    "k8s": ("Kubernetes", "cloud_devops"),
    "terraform": ("Terraform", "cloud_devops"),
    "ci/cd": ("CI/CD", "cloud_devops"),
    "github actions": ("GitHub Actions", "cloud_devops"),
    "linux": ("Linux", "cloud_devops"),
    "git": ("Git", "tools_platforms"),
    "kafka": ("Apache Kafka", "tools_platforms"),
    "celery": ("Celery", "tools_platforms"),
    "pytest": ("Pytest", "tools_platforms"),
    "leadership": ("Leadership", "soft_skills"),
    "communication": ("Communication", "soft_skills"),
    "mentoring": ("Mentoring", "soft_skills"),
    "system design": ("System Design", "soft_skills"),
    "agile": ("Agile", "soft_skills"),
}

_KNOWN_SKILLS_PATTERN = re.compile(
    r"(?<![A-Za-z0-9+#.])("
    + "|".join(re.escape(k) for k in sorted(_SKILL_CANONICAL_MAP.keys(), key=len, reverse=True))
    + r")(?![A-Za-z0-9+#.])",
    re.IGNORECASE,
)

_PROMPT_INJECTION_MARKERS = re.compile(
    r"(?i)(<\s*/?\s*system\s*>|ignore\s+previous\s+instructions|"
    r"disregard\s+all\s+prior\s+instructions|you\s+are\s+now\s+in\s+developer\s+mode|"
    r"\[\s*system\s*prompt\s*\])"
)


def sanitize_untrusted_resume_text(raw_text: str, *, max_chars: int = 24000) -> str:
    """Strip control sequences and isolate prompt-injection markers inside untrusted resume text."""
    cleaned = raw_text.replace("\x00", "").replace("\r\n", "\n")
    cleaned = _PROMPT_INJECTION_MARKERS.sub("[FILTERED_DIRECTIVE]", cleaned)
    return cleaned[:max_chars].strip()


def normalize_and_categorize_skills(raw_skills: list[str]) -> ParsedSkillGroup:
    """Deduplicate, canonicalize, and categorize raw skill tokens."""
    buckets: dict[str, list[str]] = {
        "programming_languages": [],
        "frameworks_libraries": [],
        "databases": [],
        "cloud_devops": [],
        "tools_platforms": [],
        "soft_skills": [],
        "other": [],
    }
    seen_lower: set[str] = set()
    all_skills: list[str] = []

    for token in raw_skills:
        item = token.strip().strip("•-*|,.;:")
        if not item or len(item) > 80:
            continue
        lookup = item.lower()
        canonical, category = _SKILL_CANONICAL_MAP.get(lookup, (item, "other"))
        canon_key = canonical.lower()
        if canon_key in seen_lower:
            continue
        seen_lower.add(canon_key)
        buckets[category].append(canonical)
        all_skills.append(canonical)

    return ParsedSkillGroup(
        programming_languages=buckets["programming_languages"],
        frameworks_libraries=buckets["frameworks_libraries"],
        databases=buckets["databases"],
        cloud_devops=buckets["cloud_devops"],
        tools_platforms=buckets["tools_platforms"],
        soft_skills=buckets["soft_skills"],
        other=buckets["other"],
        all_skills=all_skills,
    )


def extract_known_skills_from_text(text: str) -> list[str]:
    """Scan full resume text for canonical technical and soft skills."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _KNOWN_SKILLS_PATTERN.finditer(text):
        key = match.group(1).lower()
        canonical, _ = _SKILL_CANONICAL_MAP[key]
        if canonical.lower() not in seen:
            seen.add(canonical.lower())
            found.append(canonical)
    return found


def calculate_total_experience_months(
    employment_history: list[ParsedEmploymentItem],
    explicit_years: float | None = None,
) -> int | None:
    """Compute conservative experience duration without guessing missing dates."""
    durations = [
        item.duration_months
        for item in employment_history
        if item.duration_months is not None
    ]
    if durations:
        return min(960, sum(durations))
    if explicit_years is not None and explicit_years >= 0:
        return min(960, int(round(explicit_years * 12)))
    return None
