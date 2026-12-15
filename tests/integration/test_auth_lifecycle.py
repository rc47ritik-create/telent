"""Integration tests for M2 authentication lifecycle, rotation, replay, CSRF, and security."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from app.core.config import Settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from app.modules.authentication.email import DevCaptureEmailProvider, DisabledEmailProvider
from httpx import ASGITransport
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
async def test_candidate_registration_normalization_mass_assignment_and_verification(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    async with open_m2_harness(test_settings, live_db_manager, live_redis_manager) as h:
        assert isinstance(h.email_provider, DevCaptureEmailProvider)

        # Reject mass-assignment fields (role, status, is_admin)
        mass_resp = await h.client.post(
            "/api/v1/auth/register",
            json={
                "email": "attacker@example.com",
                "password": "StrongPassword_2026!",
                "first_name": "Mal",
                "last_name": "Actor",
                "role": "platform_admin",
                "is_admin": True,
            },
        )
        assert mass_resp.status_code == 422

        # Register with mixed case and whitespace
        reg_resp = await h.client.post(
            "/api/v1/auth/register",
            json={
                "email": "  Alice.Smith+M2@Example.COM ",
                "password": "StrongPassword_2026!",
                "first_name": "Alice",
                "last_name": "Smith",
            },
        )
        assert reg_resp.status_code == 201
        body = reg_resp.json()
        assert body["verification_required"] is True
        assert body["user"]["email"] == "alice.smith+m2@example.com"
        assert body["user"]["status"] == "pending_verification"
        assert "password_hash" not in body["user"]

        # Duplicate normalized email rejected with 409
        dup_resp = await h.client.post(
            "/api/v1/auth/register",
            json={
                "email": "ALICE.SMITH+M2@example.com",
                "password": "AnotherStrongPass_2026!",
                "first_name": "Alice",
                "last_name": "Duplicate",
            },
        )
        assert dup_resp.status_code == 409

        # Unverified account cannot sign in
        unverified_login = await h.client.post(
            "/api/v1/auth/login",
            json={
                "email": "alice.smith+m2@example.com",
                "password": "StrongPassword_2026!",
            },
        )
        assert unverified_login.status_code == 401

        # Verify via captured email token (single-use)
        raw_token = h.email_provider.captured[0].token
        verify_ok = await h.client.post("/api/v1/auth/verify-email", json={"token": raw_token})
        assert verify_ok.status_code == 200

        verify_replay = await h.client.post("/api/v1/auth/verify-email", json={"token": raw_token})
        assert verify_replay.status_code == 400

        # Invalid/random token fails cleanly
        verify_bad = await h.client.post("/api/v1/auth/verify-email", json={"token": "x" * 32})
        assert verify_bad.status_code == 400

        # Verified user logs in and receives candidate role via /me
        tokens = await login_bearer(
            h.client,
            email="alice.smith+m2@example.com",
            password="StrongPassword_2026!",
        )
        me_resp = await h.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        assert me_resp.status_code == 200
        assert me_resp.json()["platform_roles"] == ["candidate"]


@pytest.mark.integration
async def test_resend_verification_and_forgot_password_fail_honestly_when_email_disabled(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    async with open_m2_harness(test_settings, live_db_manager, live_redis_manager) as h:
        await register_and_verify_candidate(h, email="user@example.com")

        # Unknown and known emails both return generic 202 when provider succeeds
        r1 = await h.client.post(
            "/api/v1/auth/forgot-password", json={"email": "nobody@example.com"}
        )
        r2 = await h.client.post("/api/v1/auth/forgot-password", json={"email": "user@example.com"})
        assert r1.status_code == 202
        assert r2.status_code == 202
        assert r1.json()["message"] == r2.json()["message"]

    # Now switch to DisabledEmailProvider -> existing account recovery fails honestly with 503
    async with open_m2_harness(
        test_settings,
        live_db_manager,
        live_redis_manager,
        email_provider=DisabledEmailProvider(),
        REQUIRE_EMAIL_VERIFICATION=False,
    ) as h2:
        reg_no_verify = await h2.client.post(
            "/api/v1/auth/register",
            json={
                "email": "active@example.com",
                "password": "StrongPassword_2026!",
                "first_name": "Active",
                "last_name": "User",
            },
        )
        assert reg_no_verify.status_code == 201
        err_resp = await h2.client.post(
            "/api/v1/auth/forgot-password", json={"email": "active@example.com"}
        )
        assert err_resp.status_code == 503


@pytest.mark.integration
async def test_login_lockout_rate_limit_and_status_enforcement(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    async with open_m2_harness(
        test_settings,
        live_db_manager,
        live_redis_manager,
        LOGIN_MAX_FAILED_ATTEMPTS=3,
        LOGIN_RATE_LIMIT_MAX_ATTEMPTS=5,
    ) as h:
        user_id, email = await register_and_verify_candidate(h, email="victim@example.com")

        # Wrong password and unknown user return the exact same generic error message
        unknown_resp = await h.client.post(
            "/api/v1/auth/login",
            json={"email": "missing@example.com", "password": "WrongPassword_2026!"},
        )
        wrong_resp = await h.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "WrongPassword_2026!"},
        )
        assert unknown_resp.status_code == 401
        assert wrong_resp.status_code == 401
        assert unknown_resp.json()["message"] == wrong_resp.json()["message"]

        # 2 more failed attempts trigger account lockout (threshold=3)
        for _ in range(2):
            fail = await h.client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": "WrongPassword_2026!"},
            )
            assert fail.status_code == 401

        # Even correct password is rejected while locked
        locked_attempt = await h.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "CandidateStrongPass_2026!"},
        )
        assert locked_attempt.status_code == 401

        # Verify audit log recorded auth.account_locked
        async with live_db_manager.session() as session:
            locked_events = (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM audit_logs "
                        "WHERE resource_id = :uid AND event_type = 'auth.account_locked'"
                    ),
                    {"uid": user_id},
                )
            ).scalar_one()
            assert locked_events == 1

        # 5th attempt is still within limit=5 (returns 401), 6th hits rate limiter (429)
        fifth = await h.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "WrongPassword_2026!"},
        )
        assert fifth.status_code == 401
        rate_limited = await h.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "WrongPassword_2026!"},
        )
        assert rate_limited.status_code == 429

        # Reset rate limits & lockout, suspend user -> login rejected
        await live_redis_manager.client.flushdb()
        async with live_db_manager.transaction() as session:
            await session.execute(
                text(
                    "UPDATE users SET locked_until = NULL, failed_login_attempts = 0, "
                    "status = 'suspended' WHERE id = :uid"
                ),
                {"uid": user_id},
            )
        suspended_resp = await h.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "CandidateStrongPass_2026!"},
        )
        assert suspended_resp.status_code == 401


@pytest.mark.integration
async def test_refresh_rotation_replay_detection_and_concurrent_race(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    async with open_m2_harness(test_settings, live_db_manager, live_redis_manager) as h:
        user_id, email = await register_and_verify_candidate(h, email="rotator@example.com")
        bundle1 = await login_bearer(h.client, email=email, password="CandidateStrongPass_2026!")

        # Stored token_hash never equals raw refresh token
        async with live_db_manager.session() as session:
            stored_hash = (
                await session.execute(
                    text("SELECT token_hash FROM auth_sessions WHERE id = :sid"),
                    {"sid": bundle1["session_id"]},
                )
            ).scalar_one()
            assert stored_hash != bundle1["refresh_token"]
            assert len(stored_hash) == 64

        # Valid refresh rotates token pair
        refresh1 = await h.client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": bundle1["refresh_token"]},
        )
        assert refresh1.status_code == 200
        bundle2 = refresh1.json()
        assert bundle2["refresh_token"] != bundle1["refresh_token"]
        assert bundle2["access_token"] != bundle1["access_token"]

        # Replay old refresh token -> 401 and revokes family + invalidates active access token
        replay_resp = await h.client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": bundle1["refresh_token"]},
        )
        assert replay_resp.status_code == 401

        # Newly minted bundle2 refresh AND access token are now both revoked!
        revoked_refresh2 = await h.client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": bundle2["refresh_token"]},
        )
        assert revoked_refresh2.status_code == 401

        revoked_me = await h.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {bundle2['access_token']}"},
        )
        assert revoked_me.status_code == 401

        async with live_db_manager.session() as session:
            reuse_count = (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM audit_logs "
                        "WHERE actor_user_id = :uid AND event_type = 'auth.refresh_reuse_detected'"
                    ),
                    {"uid": user_id},
                )
            ).scalar_one()
            assert reuse_count == 2

        # Concurrent refresh race test: at most one succeeds!
        bundle_race = await login_bearer(
            h.client, email=email, password="CandidateStrongPass_2026!"
        )
        r_a, r_b = await asyncio.gather(
            h.client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": bundle_race["refresh_token"]},
            ),
            h.client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": bundle_race["refresh_token"]},
            ),
        )
        statuses = sorted([r_a.status_code, r_b.status_code])
        assert statuses == [200, 401]


@pytest.mark.integration
async def test_immediate_access_token_revocation_and_session_management(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    async with open_m2_harness(test_settings, live_db_manager, live_redis_manager) as h:
        _, email = await register_and_verify_candidate(h, email="sessions@example.com")

        s1 = await login_bearer(h.client, email=email, password="CandidateStrongPass_2026!")
        s2 = await login_bearer(h.client, email=email, password="CandidateStrongPass_2026!")

        # List sessions returns 2 active sessions without token hashes
        list_resp = await h.client.get(
            "/api/v1/auth/sessions",
            headers={"Authorization": f"Bearer {s1['access_token']}"},
        )
        assert list_resp.status_code == 200
        items = list_resp.json()["items"]
        assert len(items) == 2
        assert "token_hash" not in items[0]
        assert any(item["is_current"] is True for item in items)

        # Revoke s2 via DELETE /sessions/{id} -> s2 access token immediately rejected (401)
        del_resp = await h.client.delete(
            f"/api/v1/auth/sessions/{s2['session_id']}",
            headers={"Authorization": f"Bearer {s1['access_token']}"},
        )
        assert del_resp.status_code == 200

        s2_me = await h.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {s2['access_token']}"},
        )
        assert s2_me.status_code == 401

        # s1 remains valid, then logout-all immediately invalidates s1
        s1_me_before = await h.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {s1['access_token']}"},
        )
        assert s1_me_before.status_code == 200

        logout_all = await h.client.post(
            "/api/v1/auth/logout-all",
            headers={"Authorization": f"Bearer {s1['access_token']}"},
        )
        assert logout_all.status_code == 200

        s1_me_after = await h.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {s1['access_token']}"},
        )
        assert s1_me_after.status_code == 401


@pytest.mark.integration
async def test_password_reset_and_change_password_revoke_sessions(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    async with open_m2_harness(test_settings, live_db_manager, live_redis_manager) as h:
        assert isinstance(h.email_provider, DevCaptureEmailProvider)
        _, email = await register_and_verify_candidate(h, email="recovery@example.com")

        old_session = await login_bearer(
            h.client, email=email, password="CandidateStrongPass_2026!"
        )

        # Forgot password sends single-use token
        before_count = len(h.email_provider.captured)
        fp = await h.client.post("/api/v1/auth/forgot-password", json={"email": email})
        assert fp.status_code == 202
        reset_token = h.email_provider.captured[before_count].token

        # Complete password reset
        reset_ok = await h.client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "new_password": "ResetStrongPass_2027!"},
        )
        assert reset_ok.status_code == 200

        # Reusing reset token fails
        reset_again = await h.client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "new_password": "AnotherPass_2027!"},
        )
        assert reset_again.status_code == 400

        # Old access & refresh tokens are immediately invalid
        assert (
            await h.client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {old_session['access_token']}"},
            )
        ).status_code == 401

        # Sign in with new password, test wrong current password & valid change-password
        new_session = await login_bearer(h.client, email=email, password="ResetStrongPass_2027!")
        bad_change = await h.client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {new_session['access_token']}"},
            json={
                "current_password": "WrongCurrentPassword_2027!",
                "new_password": "FinalStrongPass_2028!",
            },
        )
        assert bad_change.status_code == 401

        good_change = await h.client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {new_session['access_token']}"},
            json={
                "current_password": "ResetStrongPass_2027!",
                "new_password": "FinalStrongPass_2028!",
            },
        )
        assert good_change.status_code == 200

        # Session from before change-password is now revoked
        assert (
            await h.client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {new_session['access_token']}"},
            )
        ).status_code == 401

        # Expired reset token check
        await h.client.post("/api/v1/auth/forgot-password", json={"email": email})
        exp_token = h.email_provider.captured[-1].token
        async with live_db_manager.transaction() as session:
            await session.execute(
                text("UPDATE password_reset_tokens SET expires_at = :past"),
                {"past": datetime.now(tz=UTC) - timedelta(minutes=5)},
            )
        exp_resp = await h.client.post(
            "/api/v1/auth/reset-password",
            json={"token": exp_token, "new_password": "ShouldNotWork_2029!"},
        )
        assert exp_resp.status_code == 400


@pytest.mark.integration
async def test_browser_cookie_mode_csrf_origin_size_limit_and_log_hygiene(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    raw_password = "BrowserCookiePass_2026!"

    async with open_m2_harness(
        test_settings,
        live_db_manager,
        live_redis_manager,
        MAX_REQUEST_BODY_BYTES=2048,
    ) as h:
        _, email = await register_and_verify_candidate(
            h, email="browser@example.com", password=raw_password
        )

        # Oversized request body rejected with 413
        oversized = await h.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "A" * 3000},
        )
        assert oversized.status_code == 413

        # Untrusted Host rejected by TrustedHostMiddleware
        bad_host = await h.client.get("/api/v1/health/live", headers={"Host": "evil.attacker"})
        assert bad_host.status_code == 400

        # Browser login sets cookies and omits refresh_token from JSON body
        async with httpx.AsyncClient(
            transport=ASGITransport(app=h.app), base_url="http://testserver"
        ) as browser_client:
            login_resp = await browser_client.post(
                "/api/v1/auth/login",
                headers={"X-Client-Type": "browser"},
                json={"email": email, "password": raw_password},
            )
            assert login_resp.status_code == 200
            login_body = login_resp.json()
            assert login_body["refresh_token"] is None
            csrf_cookie = browser_client.cookies.get(h.settings.CSRF_COOKIE_NAME)
            refresh_cookie = browser_client.cookies.get(h.settings.REFRESH_COOKIE_NAME)
            assert csrf_cookie
            assert refresh_cookie

            # Refresh without CSRF header -> 403
            missing_csrf = await browser_client.post("/api/v1/auth/refresh")
            assert missing_csrf.status_code == 403

            # Refresh with untrusted Origin -> 403
            bad_origin = await browser_client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf_cookie, "Origin": "https://evil.example"},
            )
            assert bad_origin.status_code == 403

            # Valid CSRF + Origin rotates cookie refresh token
            good_refresh = await browser_client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf_cookie, "Origin": "http://testserver"},
            )
            assert good_refresh.status_code == 200
            assert good_refresh.json()["refresh_token"] is None
            new_csrf = browser_client.cookies.get(h.settings.CSRF_COOKIE_NAME)
            assert new_csrf

            # Logout clears cookies and invalidates session
            logout_resp = await browser_client.post(
                "/api/v1/auth/logout",
                headers={
                    "X-CSRF-Token": new_csrf,
                    "Origin": "http://testserver",
                    "Authorization": f"Bearer {good_refresh.json()['access_token']}",
                },
            )
            assert logout_resp.status_code == 200
            assert not browser_client.cookies.get(h.settings.REFRESH_COOKIE_NAME)

            # Log hygiene: raw password and refresh token never appear in logs
            combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
            assert raw_password not in combined_logs
            assert refresh_cookie not in combined_logs


@pytest.mark.integration
async def test_bootstrap_platform_admin_idempotency(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    settings = make_m2_test_settings(test_settings)
    await prepare_clean_m2_state(settings, live_db_manager, live_redis_manager)

    await bootstrap_platform_admin(
        email="Admin.Root@TalentPulse.io",
        password="PlatformAdminStrongPass_2026!",
        first_name="Root",
        last_name="Admin",
        settings=settings,
    )
    # Second run is idempotent (no duplicate user/role assignment)
    await bootstrap_platform_admin(
        email="admin.root@talentpulse.io",
        password="PlatformAdminStrongPass_2026!",
        first_name="Root",
        last_name="Admin",
        settings=settings,
    )

    async with live_db_manager.session() as session:
        user_cnt = (
            await session.execute(
                text("SELECT COUNT(*) FROM users WHERE email = 'admin.root@talentpulse.io'")
            )
        ).scalar_one()
        assign_cnt = (
            await session.execute(text("SELECT COUNT(*) FROM user_role_assignments"))
        ).scalar_one()
        assert user_cnt == 1
        assert assign_cnt == 1
