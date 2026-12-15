"""Integration tests for M3 Applications Workflow, Concurrency, Assignments, Notes & Stats."""

from __future__ import annotations

import asyncio

import pytest
from app.core.config import Settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from sqlalchemy import text
from tests.integration._m2_helpers import open_m2_harness
from tests.integration.test_m3_jobs import _setup_two_org_actors


@pytest.mark.integration
async def test_m3_applications_concurrency_workflow_assignments_notes_and_statistics(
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

        # Resolve user IDs for Org A recruiter/HR and Org B recruiter via /auth/me
        rec_a_id = (await h.client.get("/api/v1/auth/me", headers=rec_a_hdrs)).json()["user"]["id"]
        hr_a_id = (await h.client.get("/api/v1/auth/me", headers=hr_a_hdrs)).json()["user"]["id"]
        rec_b_id = (await h.client.get("/api/v1/auth/me", headers=rec_b_hdrs)).json()["user"]["id"]

        # Create draft job + open job + candidate in Org A
        job_draft = (
            await h.client.post(
                "/api/v1/jobs",
                headers=rec_a_hdrs,
                json={
                    "job_code": "APP-DRAFT-1",
                    "title": "Draft Role",
                    "department": "Engineering",
                    "category": "Backend",
                    "description": "Draft role not open for applications yet.",
                    "responsibilities": "Maintain backend systems.",
                    "employment_type": "full_time",
                    "work_arrangement": "remote",
                    "location": "Remote",
                },
            )
        ).json()
        job_open = (
            await h.client.post(
                "/api/v1/jobs",
                headers=rec_a_hdrs,
                json={
                    "job_code": "APP-OPEN-1",
                    "title": "Senior Backend Engineer",
                    "department": "Engineering",
                    "category": "Backend",
                    "description": "Production FastAPI & PG16 backend engineer role.",
                    "responsibilities": "Design, build, and scale core APIs.",
                    "employment_type": "full_time",
                    "work_arrangement": "hybrid",
                    "location": "New York, NY",
                },
            )
        ).json()
        await h.client.post(f"/api/v1/jobs/{job_open['id']}/publish", headers=rec_a_hdrs)

        cand = (
            await h.client.post(
                "/api/v1/candidates",
                headers=rec_a_hdrs,
                json={
                    "first_name": "Elena",
                    "last_name": "Vance",
                    "email": "elena.vance@example.com",
                    "primary_skills": ["Python", "SQL"],
                    "source": "company_website",
                },
            )
        ).json()

        # 1. Cannot apply to draft job -> 400
        draft_apply = await h.client.post(
            "/api/v1/applications",
            headers=rec_a_hdrs,
            json={"job_id": job_draft["id"], "candidate_id": cand["id"]},
        )
        assert draft_apply.status_code == 400

        # 2. Concurrent duplicate active application protection (asyncio.gather)
        r1, r2 = await asyncio.gather(
            h.client.post(
                "/api/v1/applications",
                headers=rec_a_hdrs,
                json={
                    "job_id": job_open["id"],
                    "candidate_id": cand["id"],
                    "source": "company_website",
                    "internal_remarks": "Strong referral background",
                },
            ),
            h.client.post(
                "/api/v1/applications",
                headers=rec_a_hdrs,
                json={
                    "job_id": job_open["id"],
                    "candidate_id": cand["id"],
                    "source": "company_website",
                },
            ),
        )
        codes = sorted([r1.status_code, r2.status_code])
        assert codes == [201, 409], f"Expected [201, 409], got {codes}: {r1.text} / {r2.text}"
        app_data = r1.json() if r1.status_code == 201 else r2.json()
        app_id = app_data["id"]
        assert app_data["status"] == "received"
        assert app_data["reference_number"].startswith("APP-")

        # 3. Workflow transitions + invalid transitions + immutable history
        # Skipping RECEIVED -> SHORTLISTED or HIRED is 409
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/status",
                headers=rec_a_hdrs,
                json={"status": "shortlisted", "reason": "Try skip"},
            )
        ).status_code == 409

        # RECEIVED -> UNDER_REVIEW -> SHORTLISTED -> REJECTED
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/status",
                headers=rec_a_hdrs,
                json={"status": "under_review", "reason": "Initial resume screening"},
            )
        ).status_code == 200
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/status",
                headers=hr_a_hdrs,
                json={"status": "shortlisted", "reason": "Meets all technical criteria"},
            )
        ).status_code == 200
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/status",
                headers=hr_a_hdrs,
                json={"status": "rejected", "reason": "Role frozen temporarily"},
            )
        ).status_code == 200

        # Reopen REJECTED -> UNDER_REVIEW: recruiter denied (403), org_admin allowed (200)
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/status",
                headers=rec_a_hdrs,
                json={"status": "under_review", "reason": "Reopen attempt", "reopen": True},
            )
        ).status_code == 403
        reopen_resp = await h.client.post(
            f"/api/v1/applications/{app_id}/status",
            headers=admin_a_hdrs,
            json={"status": "under_review", "reason": "Headcount restored", "reopen": True},
        )
        assert reopen_resp.status_code == 200 and reopen_resp.json()["status"] == "under_review"

        # Complete SHORTLISTED -> HIRED (terminal)
        await h.client.post(
            f"/api/v1/applications/{app_id}/status",
            headers=rec_a_hdrs,
            json={"status": "shortlisted", "reason": "Final panel passed"},
        )
        hired_resp = await h.client.post(
            f"/api/v1/applications/{app_id}/status",
            headers=hr_a_hdrs,
            json={"status": "hired", "reason": "Offer accepted"},
        )
        assert hired_resp.status_code == 200 and hired_resp.json()["status"] == "hired"
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/status",
                headers=admin_a_hdrs,
                json={"status": "under_review", "reason": "Invalid after hire", "reopen": True},
            )
        ).status_code == 409

        # Chronological immutable history
        hist_resp = await h.client.get(f"/api/v1/applications/{app_id}/history", headers=hr_a_hdrs)
        assert hist_resp.status_code == 200
        history = hist_resp.json()
        assert [item["new_status"] for item in history] == [
            "received",
            "under_review",
            "shortlisted",
            "rejected",
            "under_review",
            "shortlisted",
            "hired",
        ]
        assert history[4]["is_reopen"] is True

        # 4. Team assignment validation (same-org allowed, cross-org/wrong-role rejected)
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/assign-recruiter",
                headers=rec_a_hdrs,
                json={"user_id": rec_a_id},
            )
        ).status_code == 200
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/assign-hr",
                headers=hr_a_hdrs,
                json={"user_id": hr_a_id},
            )
        ).status_code == 200
        # Cross-org recruiter assignment rejected (400)
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/assign-recruiter",
                headers=rec_a_hdrs,
                json={"user_id": rec_b_id},
            )
        ).status_code == 400
        # HR Manager cannot be assigned as recruiter (400)
        assert (
            await h.client.post(
                f"/api/v1/applications/{app_id}/assign-recruiter",
                headers=rec_a_hdrs,
                json={"user_id": hr_a_id},
            )
        ).status_code == 400

        # 5. Internal notes on application & candidate + author/admin protection + candidate denied
        note_app = await h.client.post(
            f"/api/v1/applications/{app_id}/notes",
            headers=rec_a_hdrs,
            json={"content": "Strong distributed systems fundamentals."},
        )
        assert note_app.status_code == 201
        note_id = note_app.json()["id"]

        # HR Manager (not author, not org_admin) cannot edit/delete recruiter's note -> 403
        assert (
            await h.client.patch(
                f"/api/v1/applications/{app_id}/notes/{note_id}",
                headers=hr_a_hdrs,
                json={"content": "Overwrite"},
            )
        ).status_code == 403
        # Author can edit
        upd_note = await h.client.patch(
            f"/api/v1/applications/{app_id}/notes/{note_id}",
            headers=rec_a_hdrs,
            json={"content": "Strong distributed systems & PostgreSQL skills."},
        )
        assert upd_note.status_code == 200
        # Candidate role completely denied notes & applications -> 403
        assert (
            await h.client.get(f"/api/v1/applications/{app_id}/notes", headers=cand_hdrs)
        ).status_code == 403
        assert (
            await h.client.get(f"/api/v1/candidates/{cand['id']}/notes", headers=cand_hdrs)
        ).status_code == 403
        # Cross-tenant Org B denied notes -> 404
        assert (
            await h.client.get(f"/api/v1/applications/{app_id}/notes", headers=rec_b_hdrs)
        ).status_code == 404
        # Org admin can delete another user's note
        assert (
            await h.client.delete(
                f"/api/v1/applications/{app_id}/notes/{note_id}", headers=admin_a_hdrs
            )
        ).status_code == 200
        assert (
            await h.client.get(f"/api/v1/applications/{app_id}/notes", headers=rec_a_hdrs)
        ).json()["meta"]["total"] == 0

        # 6. Job & Organization Statistics endpoints
        job_stats = (
            await h.client.get(f"/api/v1/jobs/{job_open['id']}/statistics", headers=hr_a_hdrs)
        ).json()
        assert job_stats["total_applications"] == 1
        assert job_stats["status_counts"]["hired"] == 1
        assert job_stats["assigned_applications"] == 1

        org_stats = (await h.client.get("/api/v1/statistics/recruitment", headers=hr_a_hdrs)).json()
        assert org_stats["total_jobs"] == 2
        assert org_stats["jobs_by_status"]["draft"] == 1
        assert org_stats["jobs_by_status"]["open"] == 1
        assert org_stats["total_candidates"] == 1
        assert org_stats["total_applications"] == 1
        assert org_stats["applications_by_status"]["hired"] == 1

        # Org B stats are completely isolated (0 jobs/candidates/apps)
        org_b_stats = (
            await h.client.get("/api/v1/statistics/recruitment", headers=rec_b_hdrs)
        ).json()
        assert org_b_stats["total_jobs"] == 0
        assert org_b_stats["total_applications"] == 0

        # 7. Sub-resource listings, PATCH updates, reapplication, and multi-org X-Organization-ID
        assert (
            await h.client.patch(
                f"/api/v1/candidates/{cand['id']}",
                headers=rec_a_hdrs,
                json={"headline": "Principal Backend Engineer"},
            )
        ).json()["headline"] == "Principal Backend Engineer"
        assert (
            await h.client.patch(
                f"/api/v1/applications/{app_id}",
                headers=rec_a_hdrs,
                json={"internal_remarks": "Accepted offer for Q2 start"},
            )
        ).json()["internal_remarks"] == "Accepted offer for Q2 start"

        job_apps = (
            await h.client.get(
                f"/api/v1/jobs/{job_open['id']}/applications?status=hired",
                headers=hr_a_hdrs,
            )
        ).json()
        assert job_apps["meta"]["total"] == 1
        cand_apps = (
            await h.client.get(
                f"/api/v1/candidates/{cand['id']}/applications",
                headers=hr_a_hdrs,
            )
        ).json()
        assert cand_apps["meta"]["total"] == 1

        # Withdraw and re-apply workflow on a new candidate
        cand2 = (
            await h.client.post(
                "/api/v1/candidates",
                headers=rec_a_hdrs,
                json={
                    "first_name": "Sam",
                    "last_name": "Reapply",
                    "email": "sam.reapply@example.com",
                },
            )
        ).json()
        first_app = (
            await h.client.post(
                "/api/v1/applications",
                headers=rec_a_hdrs,
                json={"job_id": job_open["id"], "candidate_id": cand2["id"]},
            )
        ).json()
        await h.client.post(
            f"/api/v1/applications/{first_app['id']}/status",
            headers=rec_a_hdrs,
            json={"status": "withdrawn", "reason": "Candidate paused search"},
        )
        # Reapplication requires allow_reapplication=true
        assert (
            await h.client.post(
                "/api/v1/applications",
                headers=rec_a_hdrs,
                json={"job_id": job_open["id"], "candidate_id": cand2["id"]},
            )
        ).status_code == 409
        reapp = await h.client.post(
            "/api/v1/applications",
            headers=rec_a_hdrs,
            json={
                "job_id": job_open["id"],
                "candidate_id": cand2["id"],
                "allow_reapplication": True,
            },
        )
        assert reapp.status_code == 201 and reapp.json()["id"] != first_app["id"]

        # Multi-org user must supply X-Organization-ID header
        p_hdrs = {"Authorization": f"Bearer {ctx['platform_admin']}"}
        await h.client.post(
            f"/api/v1/organizations/{ctx['org_b']}/members",
            headers=p_hdrs,
            json={
                "email": "recruiter.a@acme.example.com",
                "role_name": "recruiter",
                "first_name": "Rec",
                "last_name": "Multi",
            },
        )
        assert (await h.client.get("/api/v1/jobs", headers=rec_a_hdrs)).status_code == 400
        org_b_jobs = await h.client.get(
            "/api/v1/jobs",
            headers=dict(rec_a_hdrs, **{"X-Organization-ID": ctx["org_b"]}),
        )
        assert org_b_jobs.status_code == 200 and org_b_jobs.json()["meta"]["total"] == 0

        # 8. Audit events recorded
        async with h.db_manager.session() as session:
            evs = (
                (
                    await session.execute(
                        text(
                            "SELECT event_type FROM audit_logs "
                            "WHERE event_type LIKE 'application.%' OR event_type LIKE 'note.%'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "application.created" in evs
            assert "application.updated" in evs
            assert "application.status_changed" in evs
            assert "application.recruiter_assigned" in evs
            assert "application.hr_assigned" in evs
            assert "note.created" in evs
            assert "note.updated" in evs
            assert "note.deleted" in evs
