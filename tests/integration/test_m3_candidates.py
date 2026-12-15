"""Integration tests for M3 Candidate Management, Duplicates, Soft Delete vs Anonymization."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from sqlalchemy import text
from tests.integration._m2_helpers import open_m2_harness
from tests.integration.test_m3_jobs import _setup_two_org_actors


@pytest.mark.integration
async def test_m3_candidates_crud_duplicates_filtering_soft_delete_and_anonymization(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    async with open_m2_harness(test_settings, live_db_manager, live_redis_manager) as h:
        ctx = await _setup_two_org_actors(h)
        rec_a_hdrs = {"Authorization": f"Bearer {ctx['org_a_recruiter']}"}
        hr_a_hdrs = {"Authorization": f"Bearer {ctx['org_a_hr']}"}
        admin_a_hdrs = {"Authorization": f"Bearer {ctx['org_a_admin']}"}
        rec_b_hdrs = {"Authorization": f"Bearer {ctx['org_b_recruiter']}"}
        cand_hdrs = {"Authorization": f"Bearer {ctx['candidate']}"}

        # 1. Create candidate with normalized email & phone
        c1_payload = {
            "first_name": "Jordan",
            "last_name": "Rivera",
            "email": "  Jordan.Rivera@Example.COM ",
            "phone_number": "+1 (415) 555-0101",
            "current_location": "San Francisco, CA",
            "city": "San Francisco",
            "country": "USA",
            "headline": "Senior Distributed Systems Engineer",
            "current_title": "Staff Engineer",
            "current_employer": "CloudScale",
            "total_experience_months": 84,
            "highest_education": "M.S. Computer Science",
            "primary_skills": ["Python", "PostgreSQL", "FastAPI"],
            "secondary_skills": ["Redis", "Kafka"],
            "certifications": ["AWS Solutions Architect"],
            "linkedin_url": "https://linkedin.com/in/jordan-rivera",
            "source": "referral",
        }
        c1_resp = await h.client.post("/api/v1/candidates", headers=rec_a_hdrs, json=c1_payload)
        assert c1_resp.status_code == 201, c1_resp.text
        c1 = c1_resp.json()
        assert c1["email"] == "jordan.rivera@example.com"
        assert c1["normalized_phone"] == "+14155550101"
        assert c1["potential_phone_duplicate"] is False

        # Case-insensitive email duplicate inside Org A -> 409
        dup_email = dict(c1_payload, email="JORDAN.RIVERA@example.com")
        assert (
            await h.client.post("/api/v1/candidates", headers=rec_a_hdrs, json=dup_email)
        ).status_code == 409

        # Same email in Org B is allowed (strict tenant isolation)
        org_b_c = await h.client.post("/api/v1/candidates", headers=rec_b_hdrs, json=c1_payload)
        assert org_b_c.status_code == 201
        assert org_b_c.json()["organization_id"] == ctx["org_b"]

        # Same phone in Org A -> allowed with potential_phone_duplicate signal
        c2_payload = {
            "first_name": "Jamie",
            "last_name": "Rivera",
            "email": "jamie.rivera@example.com",
            "phone_number": "+1 415 555 0101",
            "city": "Austin",
            "country": "USA",
            "total_experience_months": 36,
            "primary_skills": ["Go", "Kubernetes"],
            "source": "job_portal",
        }
        c2_resp = await h.client.post("/api/v1/candidates", headers=rec_a_hdrs, json=c2_payload)
        assert c2_resp.status_code == 201
        c2 = c2_resp.json()
        assert c2["potential_phone_duplicate"] is True

        # Explicit duplicate review endpoint (/duplicates registered before /{id})
        dup_check = await h.client.get(
            "/api/v1/candidates/duplicates",
            params={"email": "jordan.rivera@example.com", "phone_number": "+14155550101"},
            headers=hr_a_hdrs,
        )
        assert dup_check.status_code == 200
        dup_data = dup_check.json()
        assert dup_data["has_exact_email_duplicate"] is True
        assert dup_data["has_potential_phone_duplicate"] is True
        assert len(dup_data["phone_matches"]) == 2

        # Cross-tenant isolation: Org B cannot see Org A candidate
        assert (
            await h.client.get(f"/api/v1/candidates/{c1['id']}", headers=rec_b_hdrs)
        ).status_code == 404
        assert (
            await h.client.get(
                "/api/v1/candidates/duplicates?email=jordan.rivera@example.com",
                headers=rec_b_hdrs,
            )
        ).json()["has_exact_email_duplicate"] is True  # matches Org B's own record only
        assert (
            await h.client.get(
                "/api/v1/candidates/duplicates?email=jamie.rivera@example.com",
                headers=rec_b_hdrs,
            )
        ).json()["has_exact_email_duplicate"] is False

        # 2. Search & skill filtering (JSONB exact case-insensitive) + sorting/pagination
        skill_search = (
            await h.client.get(
                "/api/v1/candidates?skill=python&min_experience_months=60",
                headers=hr_a_hdrs,
            )
        ).json()
        assert skill_search["meta"]["total"] == 1
        assert skill_search["items"][0]["id"] == c1["id"]

        name_search = (
            await h.client.get(
                "/api/v1/candidates?search=Rivera&sort_by=first_name&sort_order=asc&limit=1&offset=0",
                headers=hr_a_hdrs,
            )
        ).json()
        assert name_search["meta"]["total"] == 2
        assert name_search["meta"]["has_more"] is True
        assert name_search["items"][0]["first_name"] == "Jamie"

        # 3. RBAC enforcement
        assert (await h.client.get("/api/v1/candidates", headers=cand_hdrs)).status_code == 403
        assert (
            await h.client.post("/api/v1/candidates", headers=hr_a_hdrs, json=c2_payload)
        ).status_code == 403
        assert (
            await h.client.delete(f"/api/v1/candidates/{c2['id']}", headers=rec_a_hdrs)
        ).status_code == 403

        # 4. Soft deletion when candidate has ZERO applications (c2)
        del_c2 = await h.client.delete(f"/api/v1/candidates/{c2['id']}", headers=admin_a_hdrs)
        assert del_c2.status_code == 200
        assert del_c2.json()["action"] == "soft_deleted"
        assert del_c2.json()["profile_status"] == "archived"
        assert (
            await h.client.get(f"/api/v1/candidates/{c2['id']}", headers=rec_a_hdrs)
        ).status_code == 404

        # Soft-deleted candidate's email can be recreated cleanly in Org A
        recreate_c2 = await h.client.post("/api/v1/candidates", headers=rec_a_hdrs, json=c2_payload)
        assert recreate_c2.status_code == 201

        # 5. Controlled anonymization when candidate HAS applications (c1)
        job_resp = await h.client.post(
            "/api/v1/jobs",
            headers=rec_a_hdrs,
            json={
                "job_code": "PLAT-99",
                "title": "Platform Architect",
                "department": "Engineering",
                "category": "Architecture",
                "description": "Design multi-tenant recruitment backend systems.",
                "responsibilities": "Lead technical architecture and data security.",
                "employment_type": "full_time",
                "work_arrangement": "remote",
                "location": "Remote",
            },
        )
        job_id = job_resp.json()["id"]
        await h.client.post(f"/api/v1/jobs/{job_id}/publish", headers=rec_a_hdrs)
        app_resp = await h.client.post(
            "/api/v1/applications",
            headers=rec_a_hdrs,
            json={"job_id": job_id, "candidate_id": c1["id"], "source": "referral"},
        )
        assert app_resp.status_code == 201

        anon_c1 = await h.client.delete(f"/api/v1/candidates/{c1['id']}", headers=admin_a_hdrs)
        assert anon_c1.status_code == 200
        assert anon_c1.json()["action"] == "anonymized"
        assert anon_c1.json()["profile_status"] == "anonymized"
        assert anon_c1.json()["retained_applications_count"] == 1

        # Candidate history retains application timeline while PII is scrubbed
        history_resp = await h.client.get(
            f"/api/v1/candidates/{c1['id']}/history", headers=hr_a_hdrs
        )
        assert history_resp.status_code == 200
        hist = history_resp.json()
        assert hist["candidate"]["first_name"] == "Anonymized"
        assert hist["candidate"]["email"].endswith("@anonymized.invalid")
        assert hist["candidate"]["phone_number"] is None
        assert hist["candidate"]["primary_skills"] == ["Python", "PostgreSQL", "FastAPI"]
        assert len(hist["applications"]) == 1
        assert hist["applications"][0]["job_code"] == "PLAT-99"
        assert len(hist["applications"][0]["status_history"]) == 1

        async with h.db_manager.session() as session:
            ev = (
                (
                    await session.execute(
                        text(
                            "SELECT event_type FROM audit_logs WHERE event_type LIKE 'candidate.%'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "candidate.created" in ev
            assert "candidate.deleted" in ev
            assert "candidate.anonymized" in ev
