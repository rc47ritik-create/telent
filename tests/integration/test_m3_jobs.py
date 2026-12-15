"""Integration tests for M3 Job Management, Requirements, Workflow, Search, RBAC & Isolation."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from scripts.bootstrap_platform_admin import bootstrap_platform_admin
from sqlalchemy import text
from tests.integration._m2_helpers import (
    M2LiveHarness,
    login_bearer,
    open_m2_harness,
    register_and_verify_candidate,
)


async def _setup_two_org_actors(h: M2LiveHarness) -> dict[str, str]:
    admin_email = "platform.admin@talentpulse.io"
    admin_pw = "PlatformAdminStrongPass_2026!"
    staff_pw = "StaffMemberStrongPass_2026!"
    await bootstrap_platform_admin(
        email=admin_email,
        password=admin_pw,
        first_name="Platform",
        last_name="Admin",
        settings=h.settings,
    )
    p_tok = (await login_bearer(h.client, email=admin_email, password=admin_pw))["access_token"]
    p_hdrs = {"Authorization": f"Bearer {p_tok}"}

    org_a = (
        await h.client.post(
            "/api/v1/organizations",
            headers=p_hdrs,
            json={"name": "Acme Corp", "slug": "acme-corp"},
        )
    ).json()["id"]
    org_b = (
        await h.client.post(
            "/api/v1/organizations",
            headers=p_hdrs,
            json={"name": "Beta Corp", "slug": "beta-corp"},
        )
    ).json()["id"]

    members = [
        ("org_a_admin", org_a, "admin.a@acme.example.com", "organization_admin"),
        ("org_a_recruiter", org_a, "recruiter.a@acme.example.com", "recruiter"),
        ("org_a_hr", org_a, "hr.a@acme.example.com", "hr_manager"),
        ("org_b_admin", org_b, "admin.b@beta.example.com", "organization_admin"),
        ("org_b_recruiter", org_b, "recruiter.b@beta.example.com", "recruiter"),
    ]
    tokens: dict[str, str] = {"org_a": org_a, "org_b": org_b, "platform_admin": str(p_tok)}
    for key, oid, email, role in members:
        resp = await h.client.post(
            f"/api/v1/organizations/{oid}/members",
            headers=p_hdrs,
            json={
                "email": email,
                "role_name": role,
                "first_name": key,
                "last_name": "User",
                "temporary_password": staff_pw,
            },
        )
        assert resp.status_code == 201, resp.text
        tok = (await login_bearer(h.client, email=email, password=staff_pw))["access_token"]
        tokens[key] = str(tok)

    # Also register an external candidate user
    _, cand_email = await register_and_verify_candidate(
        h, email="candidate.ext@example.com", password=staff_pw
    )
    cand_tok = (await login_bearer(h.client, email=cand_email, password=staff_pw))["access_token"]
    tokens["candidate"] = str(cand_tok)
    return tokens


@pytest.mark.integration
async def test_m3_jobs_crud_lifecycle_requirements_search_rbac_and_tenant_isolation(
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

        # 1. Recruiter A creates a draft job with structured requirements
        job_payload = {
            "job_code": "ENG-2026-01",
            "title": "Staff Python Platform Engineer",
            "department": "Engineering",
            "category": "Backend",
            "description": "Architect resilient FastAPI and PostgreSQL platform services.",
            "responsibilities": "Lead architecture, code reviews, and production reliability.",
            "required_skills": ["Python", "FastAPI", "PostgreSQL"],
            "preferred_skills": ["Redis", "Kubernetes"],
            "required_qualifications": ["B.S. in Computer Science or equivalent"],
            "min_experience_years": 5,
            "max_experience_years": 10,
            "employment_type": "full_time",
            "work_arrangement": "hybrid",
            "location": "San Francisco, CA",
            "openings_count": 2,
            "salary_min": 180000,
            "salary_max": 230000,
            "salary_currency": "USD",
            "priority": "high",
            "requirements": [
                {
                    "category": "technical_skill",
                    "name": "Python",
                    "requirement_level": "required",
                    "importance": "must_have",
                    "min_years": 5,
                    "weight": 40,
                }
            ],
        }
        create_resp = await h.client.post("/api/v1/jobs", headers=rec_a_hdrs, json=job_payload)
        assert create_resp.status_code == 201, create_resp.text
        job1 = create_resp.json()
        assert job1["status"] == "draft"
        assert job1["organization_id"] == ctx["org_a"]
        assert len(job1["requirements"]) == 1

        # Duplicate job_code in same org -> 409; same job_code in Org B -> 201
        dup_resp = await h.client.post("/api/v1/jobs", headers=rec_a_hdrs, json=job_payload)
        assert dup_resp.status_code == 409
        org_b_resp = await h.client.post("/api/v1/jobs", headers=rec_b_hdrs, json=job_payload)
        assert org_b_resp.status_code == 201
        assert org_b_resp.json()["organization_id"] == ctx["org_b"]

        # Mass-assignment organization_id rejected -> 422
        spoof_body = dict(job_payload, job_code="ENG-2026-02", organization_id=ctx["org_b"])
        assert (
            await h.client.post("/api/v1/jobs", headers=rec_a_hdrs, json=spoof_body)
        ).status_code == 422

        # 2. Candidate and HR Manager RBAC enforcement
        assert (await h.client.get("/api/v1/jobs", headers=cand_hdrs)).status_code == 403
        assert (
            await h.client.post("/api/v1/jobs", headers=hr_a_hdrs, json=job_payload)
        ).status_code == 403
        assert (
            await h.client.get(f"/api/v1/jobs/{job1['id']}", headers=hr_a_hdrs)
        ).status_code == 200

        # 3. Cross-tenant isolation & X-Organization-ID spoofing protection
        assert (
            await h.client.get(f"/api/v1/jobs/{job1['id']}", headers=rec_b_hdrs)
        ).status_code == 404
        assert (
            await h.client.patch(
                f"/api/v1/jobs/{job1['id']}",
                headers=rec_b_hdrs,
                json={"title": "Tampered"},
            )
        ).status_code == 404
        spoof_hdr = dict(rec_b_hdrs, **{"X-Organization-ID": ctx["org_a"]})
        assert (await h.client.get("/api/v1/jobs", headers=spoof_hdr)).status_code == 403

        # 4. Update & replace requirements
        patch_resp = await h.client.patch(
            f"/api/v1/jobs/{job1['id']}",
            headers=rec_a_hdrs,
            json={"openings_count": 3, "priority": "urgent"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["openings_count"] == 3
        assert patch_resp.json()["priority"] == "urgent"

        put_reqs = await h.client.put(
            f"/api/v1/jobs/{job1['id']}/requirements",
            headers=rec_a_hdrs,
            json={
                "requirements": [
                    {
                        "category": "technical_skill",
                        "name": "FastAPI",
                        "requirement_level": "required",
                        "importance": "must_have",
                    },
                    {
                        "category": "experience",
                        "name": "Async PostgreSQL",
                        "requirement_level": "preferred",
                        "importance": "high",
                    },
                ]
            },
        )
        assert put_reqs.status_code == 200
        assert len(put_reqs.json()) == 2
        get_reqs = await h.client.get(f"/api/v1/jobs/{job1['id']}/requirements", headers=hr_a_hdrs)
        assert len(get_reqs.json()) == 2

        # 5. Status lifecycle: draft -> open -> paused -> open -> closed -> archived
        # Invalid transition draft -> paused -> 409
        assert (
            await h.client.post(f"/api/v1/jobs/{job1['id']}/pause", headers=rec_a_hdrs)
        ).status_code == 409

        pub = await h.client.post(f"/api/v1/jobs/{job1['id']}/publish", headers=rec_a_hdrs)
        assert pub.status_code == 200
        assert pub.json()["status"] == "open"
        assert pub.json()["published_at"] is not None

        paused = await h.client.post(
            f"/api/v1/jobs/{job1['id']}/pause",
            headers=rec_a_hdrs,
            json={"reason": "Headcount review"},
        )
        assert paused.status_code == 200 and paused.json()["status"] == "paused"

        reopened = await h.client.post(f"/api/v1/jobs/{job1['id']}/reopen", headers=rec_a_hdrs)
        assert reopened.status_code == 200 and reopened.json()["status"] == "open"

        closed = await h.client.post(f"/api/v1/jobs/{job1['id']}/close", headers=rec_a_hdrs)
        assert closed.status_code == 200 and closed.json()["status"] == "closed"

        # Recruiter cannot archive; organization_admin can
        assert (
            await h.client.post(f"/api/v1/jobs/{job1['id']}/archive", headers=rec_a_hdrs)
        ).status_code == 403
        archived = await h.client.post(f"/api/v1/jobs/{job1['id']}/archive", headers=admin_a_hdrs)
        assert archived.status_code == 200 and archived.json()["status"] == "archived"

        # Archived job cannot be modified or reopened
        assert (
            await h.client.patch(
                f"/api/v1/jobs/{job1['id']}", headers=admin_a_hdrs, json={"title": "Nope"}
            )
        ).status_code == 409
        assert (
            await h.client.post(f"/api/v1/jobs/{job1['id']}/reopen", headers=admin_a_hdrs)
        ).status_code == 409

        # 6. Create second open job and verify search/filter/sort/pagination & archived exclusion
        j2_payload = dict(
            job_payload,
            job_code="DATA-2026-01",
            title="Analytics Data Scientist",
            department="Data",
            category="Machine Learning",
            work_arrangement="remote",
            location="Remote - US",
            min_experience_years=2,
            max_experience_years=6,
            requirements=[],
        )
        job2 = (await h.client.post("/api/v1/jobs", headers=rec_a_hdrs, json=j2_payload)).json()
        await h.client.post(f"/api/v1/jobs/{job2['id']}/publish", headers=rec_a_hdrs)

        # Default listing excludes archived job1
        default_list = (await h.client.get("/api/v1/jobs", headers=rec_a_hdrs)).json()
        assert default_list["meta"]["total"] == 1
        assert default_list["items"][0]["id"] == job2["id"]

        # include_archived=true returns both sorted by title asc
        all_list = (
            await h.client.get(
                "/api/v1/jobs?include_archived=true&sort_by=title&sort_order=asc&limit=1&offset=0",
                headers=rec_a_hdrs,
            )
        ).json()
        assert all_list["meta"]["total"] == 2
        assert all_list["meta"]["has_more"] is True
        assert all_list["items"][0]["job_code"] == "DATA-2026-01"

        # Search + filter
        filtered = (
            await h.client.get(
                "/api/v1/jobs?search=Analytics&work_arrangement=remote&min_experience_lte=3",
                headers=hr_a_hdrs,
            )
        ).json()
        assert filtered["meta"]["total"] == 1
        assert filtered["items"][0]["id"] == job2["id"]

        # 7. Audit events captured for jobs and spoofing
        async with h.db_manager.session() as session:
            events = (
                (
                    await session.execute(
                        text(
                            "SELECT event_type FROM audit_logs "
                            "WHERE event_type LIKE 'job.%' "
                            "OR event_type = 'authz.tenant_spoofing_denied'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "job.created" in events
            assert "job.published" in events
            assert "job.archived" in events
            assert "job.requirements_updated" in events
            assert "authz.tenant_spoofing_denied" in events
