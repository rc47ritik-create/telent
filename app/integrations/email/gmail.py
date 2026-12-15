"""Gmail API OAuth 2.0 and REST adapter using httpx with least-privilege read scopes."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from app.integrations.email.exceptions import (
    EmailIntegrationError,
    OAuthConfigurationError,
    OAuthExchangeError,
    ProviderRateLimitError,
    TokenRefreshError,
)
from app.integrations.email.schemas import (
    EmailSyncFetchResult,
    ExternalAttachmentContent,
    ExternalAttachmentMeta,
    ExternalEmailMessage,
    OAuthTokenBundle,
)

GMAIL_READONLY_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
)


def _decode_urlsafe_b64(data: str) -> bytes:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _extract_gmail_headers(headers_list: list[dict[str, str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for entry in headers_list:
        name = str(entry.get("name", "")).strip().lower()
        val = str(entry.get("value", "")).strip()
        if name:
            result[name] = val
    return result


def _collect_gmail_attachments(
    payload: dict[str, Any], out: list[ExternalAttachmentMeta]
) -> None:
    filename = str(payload.get("filename") or "").strip()
    body = payload.get("body") or {}
    att_id = body.get("attachmentId")
    headers = _extract_gmail_headers(payload.get("headers") or [])
    disposition = headers.get("content-disposition", "").lower()
    is_inline = "inline" in disposition and "attachment" not in disposition

    if filename and att_id:
        out.append(
            ExternalAttachmentMeta(
                provider_attachment_id=str(att_id),
                filename=filename[:255],
                content_type=str(payload.get("mimeType") or "application/octet-stream")[:255],
                size_bytes=max(0, int(body.get("size") or 0)),
                is_inline=is_inline,
            )
        )

    for part in payload.get("parts") or []:
        if isinstance(part, dict):
            _collect_gmail_attachments(part, out)


class GmailEmailProvider:
    """Async Gmail API adapter with incremental history sync and OAuth 2.0 PKCE."""

    provider_name = "gmail"
    _AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    _TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
    _REVOKE_URL = "https://oauth2.googleapis.com/revoke"
    _USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
    _GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

    def __init__(
        self,
        *,
        client_id: str | None,
        client_secret: str | None,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._http_client = http_client
        self._timeout = timeout_seconds

    def _require_configured(self) -> tuple[str, str]:
        if not self._client_id or not self._client_secret:
            raise OAuthConfigurationError("gmail")
        return self._client_id, self._client_secret

    def build_authorization_url(
        self,
        *,
        state: str,
        code_challenge: str,
        redirect_uri: str,
    ) -> str:
        client_id, _ = self._require_configured()
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(GMAIL_READONLY_SCOPES),
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{self._AUTH_URL}?{urlencode(params)}"

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> httpx.Response:
        async def _send(client: httpx.AsyncClient) -> httpx.Response:
            return await client.request(
                method,
                url,
                headers=headers,
                params=params,
                data=data,
                timeout=self._timeout,
            )

        if self._http_client is not None:
            resp = await _send(self._http_client)
        else:
            async with httpx.AsyncClient() as client:
                resp = await _send(client)

        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", "60") or 60)
            raise ProviderRateLimitError("gmail", retry_after_seconds=retry_after)
        return resp

    async def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> OAuthTokenBundle:
        client_id, client_secret = self._require_configured()
        resp = await self._request(
            "POST",
            self._TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
        )
        if resp.status_code >= 400:
            raise OAuthExchangeError("Gmail rejected the authorization code exchange.")

        payload = resp.json()
        access_token = str(payload.get("access_token") or "")
        if not access_token:
            raise OAuthExchangeError("Gmail token response did not include an access token.")

        expires_in = int(payload.get("expires_in") or 3600)
        expires_at = datetime.now(tz=UTC) + timedelta(seconds=expires_in)
        scope_str = str(payload.get("scope") or "")
        scopes = [s for s in scope_str.split() if s]

        profile_resp = await self._request(
            "GET",
            self._USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        email_address: str | None = None
        display_name: str | None = None
        subject_id: str | None = None
        if profile_resp.status_code == 200:
            profile = profile_resp.json()
            raw_email = profile.get("email")
            email_address = str(raw_email).strip().lower() if raw_email else None
            display_name = profile.get("name")
            subject_id = str(profile.get("sub")) if profile.get("sub") else None

        return OAuthTokenBundle(
            access_token=access_token,
            refresh_token=payload.get("refresh_token"),
            expires_at=expires_at,
            scopes=scopes or list(GMAIL_READONLY_SCOPES),
            email_address=email_address,
            display_name=display_name,
            subject_id=subject_id,
        )

    async def refresh_access_token(self, *, refresh_token: str) -> OAuthTokenBundle:
        client_id, client_secret = self._require_configured()
        resp = await self._request(
            "POST",
            self._TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code in (400, 401):
            raise TokenRefreshError("Gmail refresh token was rejected or revoked.")
        if resp.status_code >= 400:
            raise EmailIntegrationError("Gmail token refresh failed.")

        payload = resp.json()
        access_token = str(payload.get("access_token") or "")
        if not access_token:
            raise TokenRefreshError("Gmail refresh response missing access_token.")
        expires_in = int(payload.get("expires_in") or 3600)
        scope_str = str(payload.get("scope") or "")
        return OAuthTokenBundle(
            access_token=access_token,
            refresh_token=payload.get("refresh_token") or refresh_token,
            expires_at=datetime.now(tz=UTC) + timedelta(seconds=expires_in),
            scopes=[s for s in scope_str.split() if s],
        )

    async def fetch_messages(
        self,
        *,
        access_token: str,
        cursor: str | None = None,
        max_results: int = 50,
    ) -> EmailSyncFetchResult:
        auth_headers = {"Authorization": f"Bearer {access_token}"}
        message_ids: list[str] = []
        next_cursor = cursor

        if cursor:
            hist_resp = await self._request(
                "GET",
                f"{self._GMAIL_API_BASE}/history",
                headers=auth_headers,
                params={
                    "startHistoryId": cursor,
                    "historyTypes": "messageAdded",
                    "maxResults": max_results,
                },
            )
            if hist_resp.status_code == 401:
                raise TokenRefreshError("Gmail access token expired during history sync.")
            if hist_resp.status_code == 404:
                # History ID expired; fall back cleanly to bounded message listing.
                cursor = None
            elif hist_resp.status_code >= 400:
                raise EmailIntegrationError("Failed to fetch Gmail incremental history.")
            else:
                hist_data = hist_resp.json()
                next_cursor = str(hist_data.get("historyId") or cursor)
                for record in hist_data.get("history") or []:
                    for added in record.get("messagesAdded") or []:
                        msg = added.get("message") or {}
                        if msg.get("id"):
                            message_ids.append(str(msg["id"]))

        if not cursor:
            list_resp = await self._request(
                "GET",
                f"{self._GMAIL_API_BASE}/messages",
                headers=auth_headers,
                params={"maxResults": max_results, "q": "has:attachment"},
            )
            if list_resp.status_code == 401:
                raise TokenRefreshError("Gmail access token expired during message list.")
            if list_resp.status_code >= 400:
                raise EmailIntegrationError("Failed to list Gmail messages.")
            list_data = list_resp.json()
            for item in list_data.get("messages") or []:
                if item.get("id"):
                    message_ids.append(str(item["id"]))

        dedup_ids = list(dict.fromkeys(message_ids))[:max_results]
        messages: list[ExternalEmailMessage] = []
        highest_history_id: str | None = next_cursor

        for msg_id in dedup_ids:
            msg_resp = await self._request(
                "GET",
                f"{self._GMAIL_API_BASE}/messages/{msg_id}",
                headers=auth_headers,
                params={"format": "full"},
            )
            if msg_resp.status_code == 401:
                raise TokenRefreshError("Gmail access token expired.")
            if msg_resp.status_code >= 400:
                continue
            raw_msg = msg_resp.json()
            if raw_msg.get("historyId"):
                highest_history_id = str(raw_msg["historyId"])
            messages.append(self._parse_gmail_message(raw_msg))

        return EmailSyncFetchResult(
            messages=messages,
            next_cursor=highest_history_id,
            has_more=False,
        )

    def _parse_gmail_message(self, raw_msg: dict[str, Any]) -> ExternalEmailMessage:
        payload = raw_msg.get("payload") or {}
        headers = _extract_gmail_headers(payload.get("headers") or [])
        sender_name, sender_addr = parseaddr(headers.get("from", ""))
        sender_email = (sender_addr or "unknown@invalid").strip().lower()

        raw_to = headers.get("to", "")
        recipients = [
            parseaddr(part)[1].strip().lower() for part in raw_to.split(",") if parseaddr(part)[1]
        ]

        received_at = datetime.now(tz=UTC)
        if raw_msg.get("internalDate"):
            try:
                ms = int(raw_msg["internalDate"])
                received_at = datetime.fromtimestamp(ms / 1000.0, tz=UTC)
            except (ValueError, TypeError):
                pass
        elif headers.get("date"):
            import contextlib

            with contextlib.suppress(Exception):
                parsed_dt = parsedate_to_datetime(headers["date"])
                received_at = (
                    parsed_dt.replace(tzinfo=UTC) if parsed_dt.tzinfo is None else parsed_dt
                )

        attachments: list[ExternalAttachmentMeta] = []
        _collect_gmail_attachments(payload, attachments)

        return ExternalEmailMessage(
            provider_message_id=str(raw_msg["id"]),
            provider_thread_id=str(raw_msg["threadId"]) if raw_msg.get("threadId") else None,
            internet_message_id=headers.get("message-id"),
            sender_email=sender_email,
            sender_name=sender_name.strip() or None,
            recipient_emails=recipients,
            subject=(headers.get("subject") or "")[:500],
            body_preview=str(raw_msg.get("snippet") or "")[:4000] or None,
            received_at=received_at,
            attachments=attachments,
            raw_headers_subset={
                k: headers[k]
                for k in ("from", "to", "subject", "message-id", "date")
                if k in headers
            },
        )

    async def download_attachment(
        self,
        *,
        access_token: str,
        message_id: str,
        attachment_id: str,
    ) -> ExternalAttachmentContent:
        resp = await self._request(
            "GET",
            f"{self._GMAIL_API_BASE}/messages/{message_id}/attachments/{attachment_id}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code == 401:
            raise TokenRefreshError("Gmail access token expired while downloading attachment.")
        if resp.status_code >= 400:
            raise EmailIntegrationError("Failed to download Gmail attachment.")
        data = resp.json()
        raw_b64 = str(data.get("data") or "")
        return ExternalAttachmentContent(
            provider_attachment_id=attachment_id,
            filename="attachment",
            content_type="application/octet-stream",
            content_bytes=_decode_urlsafe_b64(raw_b64),
        )

    async def revoke_token(self, *, token: str) -> None:
        try:
            await self._request("POST", self._REVOKE_URL, params={"token": token})
        except Exception:
            # Disconnection remains durable locally even if remote revoke fails.
            return
