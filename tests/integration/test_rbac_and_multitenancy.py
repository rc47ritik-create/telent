"""Integration tests for M2 RBAC, privilege escalation prevention, and tenant isolation."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from app.modules.authorization.constants import ROLE_PERMISSION_MATRIX, SystemRole
from scripts.bootstrap_platform_admin import bootstrap_platform_admin
from sqlalchemy import text
from tests.integration._m2_helpers import (
    login_bearer,
    make_m2_test_settings,
    open_m2_harness,
    prepare_clean_m2_state,
    register_and_verify_candidate,
)


@pytest.mark.integration
async def test_rbac_matrix_privilege_escalation_and_cross_tenant_isolation(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    settings = make_m2_test_settings(test_settings)
    await prepare_clean_m2_state(settings, live_db_manager, live_redis_manager)

    admin_email = "platform.admin@talentpulse.io"
    admin_pw = "PlatformAdminStrongPass_2026!"
    await bootstrap_platform_admin(
        email=admin_email,
        password=admin_pw,
        first_name="Platform",
        last_name="Admin",
        settings=settings,
    )

    async with open_m2_harness(test_settings, live_db_manager, live_redis_manager) as h:
        # Re-bootstrap because open_m2_harness cleans mutable tables
        await bootstrap_platform_admin(
            email=admin_email,
            password=admin_pw,
            first_name="Platform",
            last_name="Admin",
            settings=h.settings,
        )

        admin_tokens = await login_bearer(h.client, email=admin_email, password=admin_pw)
        admin_hdrs = {"Authorization": f"Bearer {admin_tokens['access_token']}"}

        # Create Org A and Org B
        org_a_resp = await h.client.post(
            "/api/v1/organizations",
            headers=admin_hdrs,
            json={"name": "Acme Hiring", "slug": "acme-hiring"},
        )
        org_b_resp = await h.client.post(
            "/api/v1/organizations",
            headers=admin_hdrs,
            json={"name": "Beta Corp", "slug": "beta-corp"},
        )
        assert org_a_resp.status_code == 201
        assert org_b_resp.status_code == 201
        org_a_id = org_a_resp.json()["id"]
        org_b_id = org_b_resp.json()["id"]

        # Platform admin provisions org_admin_a in Org A and org_admin_b in Org B
        staff_pw = "StaffMemberStrongPass_2026!"
        prov_admin_a = await h.client.post(
            f"/api/v1/organizations/{org_a_id}/members",
            headers=admin_hdrs,
            json={
                "email": "orgadmin.a@acme.example.com",
                "role_name": "organization_admin",
                "first_name": "OrgA",
                "last_name": "Admin",
                "temporary_password": staff_pw,
            },
        )
        assert prov_admin_a.status_code == 201
        org_admin_a_id = prov_admin_a.json()["user_id"]

        prov_admin_b = await h.client.post(
            f"/api/v1/organizations/{org_b_id}/members",
            headers=admin_hdrs,
            json={
                "email": "orgadmin.b@beta.example.com",
                "role_name": "organization_admin",
                "first_name": "OrgB",
                "last_name": "Admin",
                "temporary_password": staff_pw,
            },
        )
        assert prov_admin_b.status_code == 201

        org_admin_a_tokens = await login_bearer(
            h.client, email="orgadmin.a@acme.example.com", password=staff_pw
        )
        org_admin_a_hdrs = {"Authorization": f"Bearer {org_admin_a_tokens['access_token']}"}

        # Org Admin A CANNOT create a new organization (platform_admin only)
        create_org_denied = await h.client.post(
            "/api/v1/organizations",
            headers=org_admin_a_hdrs,
            json={"name": "Rogue Org", "slug": "rogue-org"},
        )
        assert create_org_denied.status_code == 403

        # Org Admin A provisions recruiter_a and hr_manager_a in Org A
        rec_resp = await h.client.post(
            f"/api/v1/organizations/{org_a_id}/members",
            headers=org_admin_a_hdrs,
            json={
                "email": "recruiter.a@acme.example.com",
                "role_name": "recruiter",
                "first_name": "Rec",
                "last_name": "A",
                "temporary_password": staff_pw,
            },
        )
        assert rec_resp.status_code == 201
        recruiter_a_id = rec_resp.json()["user_id"]

        hr_resp = await h.client.post(
            f"/api/v1/organizations/{org_a_id}/members",
            headers=org_admin_a_hdrs,
            json={
                "email": "hr.a@acme.example.com",
                "role_name": "hr_manager",
                "first_name": "HR",
                "last_name": "A",
                "temporary_password": staff_pw,
            },
        )
        assert hr_resp.status_code == 201
        hr_a_id = hr_resp.json()["user_id"]

        # Privilege escalation attempts by Org Admin A -> 403 + audit event
        esc1 = await h.client.post(
            f"/api/v1/organizations/{org_a_id}/members",
            headers=org_admin_a_hdrs,
            json={
                "email": "escalated@acme.example.com",
                "role_name": "platform_admin",
                "first_name": "Esc",
                "last_name": "User",
                "temporary_password": staff_pw,
            },
        )
        assert esc1.status_code == 403

        esc2 = await h.client.post(
            f"/api/v1/organizations/{org_a_id}/role-assignments",
            headers=org_admin_a_hdrs,
            json={"user_id": recruiter_a_id, "role_name": "platform_admin"},
        )
        assert esc2.status_code == 403

        # Self-modification prevention: Org Admin A cannot modify own role or own membership
        self_role = await h.client.post(
            f"/api/v1/organizations/{org_a_id}/role-assignments",
            headers=org_admin_a_hdrs,
            json={"user_id": org_admin_a_id, "role_name": "recruiter"},
        )
        assert self_role.status_code == 403

        self_member = await h.client.patch(
            f"/api/v1/organizations/{org_a_id}/members/{org_admin_a_id}",
            headers=org_admin_a_hdrs,
            json={"membership_status": "suspended"},
        )
        assert self_member.status_code == 403

        # Cross-tenant isolation: Org Admin A has zero access to Org B
        assert (
            await h.client.get(f"/api/v1/organizations/{org_b_id}", headers=org_admin_a_hdrs)
        ).status_code == 403
        assert (
            await h.client.get(
                f"/api/v1/organizations/{org_b_id}/members", headers=org_admin_a_hdrs
            )
        ).status_code == 403
        assert (
            await h.client.get(
                f"/api/v1/audit-logs?organization_id={org_b_id}", headers=org_admin_a_hdrs
            )
        ).status_code == 403
        # Org Admin A cannot read global audit logs without organization_id
        assert (
            await h.client.get("/api/v1/audit-logs", headers=org_admin_a_hdrs)
        ).status_code == 403
        # Org Admin A CAN read Org A audit logs
        org_a_audit = await h.client.get(
            f"/api/v1/audit-logs?organization_id={org_a_id}", headers=org_admin_a_hdrs
        )
        assert org_a_audit.status_code == 200
        assert org_a_audit.json()["total"] >= 1

        # Platform Admin can read global audit logs and sees privilege escalation event
        global_audit = await h.client.get(
            "/api/v1/audit-logs?event_type=authz.privilege_escalation_denied",
            headers=admin_hdrs,
        )
        assert global_audit.status_code == 200
        assert global_audit.json()["total"] >= 2

        # Cross-org IDOR protection on role-assignment deletion
        org_admin_b_tokens = await login_bearer(
            h.client, email="orgadmin.b@beta.example.com", password=staff_pw
        )
        org_admin_b_hdrs = {"Authorization": f"Bearer {org_admin_b_tokens['access_token']}"}
        b_member = await h.client.post(
            f"/api/v1/organizations/{org_b_id}/members",
            headers=org_admin_b_hdrs,
            json={
                "email": "recruiter.b@beta.example.com",
                "role_name": "recruiter",
                "first_name": "Rec",
                "last_name": "B",
                "temporary_password": staff_pw,
            },
        )
        assert b_member.status_code == 201
        rec_b_id = b_member.json()["user_id"]
        b_extra_role = await h.client.post(
            f"/api/v1/organizations/{org_b_id}/role-assignments",
            headers=org_admin_b_hdrs,
            json={"user_id": rec_b_id, "role_name": "hr_manager"},
        )
        assert b_extra_role.status_code == 201
        b_assign_id = b_extra_role.json()["id"]

        idor_del = await h.client.delete(
            f"/api/v1/organizations/{org_a_id}/role-assignments/{b_assign_id}",
            headers=org_admin_a_hdrs,
        )
        assert idor_del.status_code == 404

        # Verify role permissions for recruiter, hr_manager, candidate, and dual-org membership
        rec_tokens = await login_bearer(
            h.client, email="recruiter.a@acme.example.com", password=staff_pw
        )
        rec_hdrs = {"Authorization": f"Bearer {rec_tokens['access_token']}"}
        rec_me = await h.client.get("/api/v1/auth/me", headers=rec_hdrs)
        assert rec_me.status_code == 200
        assert set(rec_me.json()["organizations"][0]["permissions"]) == set(
            ROLE_PERMISSION_MATRIX[SystemRole.RECRUITER]
        )

        # Recruiter can read Org A and members, cannot update Org A or assign roles or read audit
        assert (
            await h.client.get(f"/api/v1/organizations/{org_a_id}", headers=rec_hdrs)
        ).status_code == 200
        assert (
            await h.client.get(f"/api/v1/organizations/{org_a_id}/members", headers=rec_hdrs)
        ).status_code == 200
        assert (
            await h.client.patch(
                f"/api/v1/organizations/{org_a_id}",
                headers=rec_hdrs,
                json={"name": "Hijacked"},
            )
        ).status_code == 403
        assert (
            await h.client.post(
                f"/api/v1/organizations/{org_a_id}/role-assignments",
                headers=rec_hdrs,
                json={"user_id": hr_a_id, "role_name": "organization_admin"},
            )
        ).status_code == 403
        assert (
            await h.client.get(f"/api/v1/audit-logs?organization_id={org_a_id}", headers=rec_hdrs)
        ).status_code == 403

        # HR Manager permissions check
        hr_tokens = await login_bearer(h.client, email="hr.a@acme.example.com", password=staff_pw)
        hr_hdrs = {"Authorization": f"Bearer {hr_tokens['access_token']}"}
        hr_me = await h.client.get("/api/v1/auth/me", headers=hr_hdrs)
        assert set(hr_me.json()["organizations"][0]["permissions"]) == set(
            ROLE_PERMISSION_MATRIX[SystemRole.HR_MANAGER]
        )
        assert (
            await h.client.get(f"/api/v1/organizations/{org_a_id}/members", headers=hr_hdrs)
        ).status_code == 200
        assert (
            await h.client.patch(
                f"/api/v1/organizations/{org_a_id}",
                headers=hr_hdrs,
                json={"name": "Denied"},
            )
        ).status_code == 403

        # Candidate isolation check
        _, cand_email = await register_and_verify_candidate(h, email="cand@example.com")
        cand_tokens = await login_bearer(
            h.client, email=cand_email, password="CandidateStrongPass_2026!"
        )
        cand_hdrs = {"Authorization": f"Bearer {cand_tokens['access_token']}"}
        assert (
            await h.client.get(f"/api/v1/organizations/{org_a_id}", headers=cand_hdrs)
        ).status_code == 403

        # Multi-org user: recruiter in Org A AND hr_manager in Org B
        dual_add_b = await h.client.post(
            f"/api/v1/organizations/{org_b_id}/members",
            headers=org_admin_b_hdrs,
            json={
                "email": "recruiter.a@acme.example.com",
                "role_name": "hr_manager",
            },
        )
        assert dual_add_b.status_code == 201
        dual_me = await h.client.get("/api/v1/auth/me", headers=rec_hdrs)
        orgs_by_id = {o["organization_id"]: o for o in dual_me.json()["organizations"]}
        assert orgs_by_id[org_a_id]["roles"] == ["recruiter"]
        assert orgs_by_id[org_b_id]["roles"] == ["hr_manager"]

        # Suspending HR A's membership in Org A bumps token_version and strips Org A access
        susp_resp = await h.client.patch(
            f"/api/v1/organizations/{org_a_id}/members/{hr_a_id}",
            headers=org_admin_a_hdrs,
            json={"membership_status": "suspended"},
        )
        assert susp_resp.status_code == 200
        assert susp_resp.json()["membership_status"] == "suspended"

        # Old token immediately rejected (token_version bumped)
        assert (
            await h.client.get(f"/api/v1/organizations/{org_a_id}", headers=hr_hdrs)
        ).status_code == 401

        # Fresh login succeeds as user, but has zero Org A grants -> 403
        hr_fresh = await login_bearer(h.client, email="hr.a@acme.example.com", password=staff_pw)
        hr_fresh_hdrs = {"Authorization": f"Bearer {hr_fresh['access_token']}"}
        assert (
            await h.client.get(f"/api/v1/organizations/{org_a_id}", headers=hr_fresh_hdrs)
        ).status_code == 403

        # Confirm seeded DB invariant remains intact
        async with live_db_manager.session() as session:
            roles_cnt = (await session.execute(text("SELECT COUNT(*) FROM roles"))).scalar_one()
            assert roles_cnt == 5
