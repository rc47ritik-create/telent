"""Microsoft Graph API OAuth 2.0 and Outlook mail ingestion adapter."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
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

MICROSOFT_READONLY_SCOPES: tuple[str, ...] = (
    "https://graph.microsoft.com/Mail.Read",
    "https://graph.microsoft.com/User.Read",
    "offline_access",
    "openid",
    "profile",
    "email",
)


class MicrosoftGraphEmailProvider:
    """Async Microsoft Graph Outlook adapter using delta queries and OAuth 2.0 PKCE."""

    provider_name = "microsoft"
    _GRAPH_BASE = "https://graph.microsoft.com/v1.0"

    def __init__(
        self,
        *,
        client_id: str | None,
        client_secret: str | None,
        tenant_id: str = "common",
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._tenant_id = tenant_id
        self._http_client = http_client
        self._timeout = timeout_seconds

    @property
    def _auth_url(self) -> str:
        return f"https://login.microsoftonline.com/{self._tenant_id}/oauth2/v2.0/authorize"

    @property
    def _token_url(self) -> str:
        return f"https://login.microsoftonline.com/{self._tenant_id}/oauth2/v2.0/token"

    def _require_configured(self) -> tuple[str, str]:
        if not self._client_id or not self._client_secret:
            raise OAuthConfigurationError("microsoft")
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
            "response_mode": "query",
            "scope": " ".join(MICROSOFT_READONLY_SCOPES),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "consent",
        }
        return f"{self._auth_url}?{urlencode(params)}"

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
            raise ProviderRateLimitError("microsoft", retry_after_seconds=retry_after)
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
            self._token_url,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
        )
        if resp.status_code >= 400:
            raise OAuthExchangeError("Microsoft rejected the authorization code exchange.")

        payload = resp.json()
        access_token = str(payload.get("access_token") or "")
        if not access_token:
            raise OAuthExchangeError("Microsoft token response missing access_token.")

        expires_in = int(payload.get("expires_in") or 3600)
        scope_str = str(payload.get("scope") or "")

        me_resp = await self._request(
            "GET",
            f"{self._GRAPH_BASE}/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        email_address: str | None = None
        display_name: str | None = None
        subject_id: str | None = None
        if me_resp.status_code == 200:
            me = me_resp.json()
            raw_mail = me.get("mail") or me.get("userPrincipalName")
            email_address = str(raw_mail).strip().lower() if raw_mail else None
            display_name = me.get("displayName")
            subject_id = str(me.get("id")) if me.get("id") else None

        return OAuthTokenBundle(
            access_token=access_token,
            refresh_token=payload.get("refresh_token"),
            expires_at=datetime.now(tz=UTC) + timedelta(seconds=expires_in),
            scopes=[s for s in scope_str.split() if s] or list(MICROSOFT_READONLY_SCOPES),
            email_address=email_address,
            display_name=display_name,
            subject_id=subject_id,
        )

    async def refresh_access_token(self, *, refresh_token: str) -> OAuthTokenBundle:
        client_id, client_secret = self._require_configured()
        resp = await self._request(
            "POST",
            self._token_url,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
                "scope": " ".join(MICROSOFT_READONLY_SCOPES),
            },
        )
        if resp.status_code in (400, 401):
            raise TokenRefreshError("Microsoft refresh token was rejected or revoked.")
        if resp.status_code >= 400:
            raise EmailIntegrationError("Microsoft Graph token refresh failed.")

        payload = resp.json()
        access_token = str(payload.get("access_token") or "")
        if not access_token:
            raise TokenRefreshError("Microsoft refresh response missing access_token.")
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
        url = (
            cursor
            if cursor and cursor.startswith("https://")
            else f"{self._GRAPH_BASE}/me/mailFolders/inbox/messages/delta"
        )
        params = (
            None
            if cursor and cursor.startswith("https://")
            else {
                "$top": max_results,
                "$select": (
                    "id,conversationId,internetMessageId,subject,bodyPreview,"
                    "receivedDateTime,from,toRecipients,hasAttachments"
                ),
            }
        )
        resp = await self._request("GET", url, headers=auth_headers, params=params)
        if resp.status_code == 401:
            raise TokenRefreshError("Microsoft Graph access token expired.")
        if resp.status_code >= 400:
            raise EmailIntegrationError("Failed to fetch Outlook messages from Microsoft Graph.")

        data = resp.json()
        next_cursor = data.get("@odata.deltaLink") or data.get("@odata.nextLink") or cursor
        has_more = bool(data.get("@odata.nextLink"))

        messages: list[ExternalEmailMessage] = []
        for item in (data.get("value") or [])[:max_results]:
            msg_id = str(item.get("id") or "")
            if not msg_id:
                continue
            attachments: list[ExternalAttachmentMeta] = []
            if item.get("hasAttachments"):
                att_resp = await self._request(
                    "GET",
                    f"{self._GRAPH_BASE}/me/messages/{msg_id}/attachments",
                    headers=auth_headers,
                    params={"$select": "id,name,contentType,size,isInline"},
                )
                if att_resp.status_code == 200:
                    for att in att_resp.json().get("value") or []:
                        attachments.append(
                            ExternalAttachmentMeta(
                                provider_attachment_id=str(att["id"]),
                                filename=str(att.get("name") or "attachment")[:255],
                                content_type=str(
                                    att.get("contentType") or "application/octet-stream"
                                )[:255],
                                size_bytes=max(0, int(att.get("size") or 0)),
                                is_inline=bool(att.get("isInline", False)),
                            )
                        )

            from_email_data = (item.get("from") or {}).get("emailAddress") or {}
            sender_email = str(from_email_data.get("address") or "unknown@invalid").strip().lower()
            sender_name = from_email_data.get("name")
            recipients = [
                str((r.get("emailAddress") or {}).get("address") or "").strip().lower()
                for r in (item.get("toRecipients") or [])
                if (r.get("emailAddress") or {}).get("address")
            ]

            received_at = datetime.now(tz=UTC)
            if item.get("receivedDateTime"):
                import contextlib

                with contextlib.suppress(ValueError):
                    received_at = datetime.fromisoformat(
                        str(item["receivedDateTime"]).replace("Z", "+00:00")
                    )

            messages.append(
                ExternalEmailMessage(
                    provider_message_id=msg_id,
                    provider_thread_id=item.get("conversationId"),
                    internet_message_id=item.get("internetMessageId"),
                    sender_email=sender_email,
                    sender_name=sender_name,
                    recipient_emails=recipients,
                    subject=str(item.get("subject") or "")[:500],
                    body_preview=str(item.get("bodyPreview") or "")[:4000] or None,
                    received_at=received_at,
                    attachments=attachments,
                    raw_headers_subset={
                        "internetMessageId": item.get("internetMessageId"),
                        "receivedDateTime": item.get("receivedDateTime"),
                    },
                )
            )

        return EmailSyncFetchResult(
            messages=messages,
            next_cursor=next_cursor,
            has_more=has_more,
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
            f"{self._GRAPH_BASE}/me/messages/{message_id}/attachments/{attachment_id}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code == 401:
            raise TokenRefreshError("Microsoft Graph token expired during attachment download.")
        if resp.status_code >= 400:
            raise EmailIntegrationError("Failed to download attachment from Microsoft Graph.")

        att = resp.json()
        content_b64 = str(att.get("contentBytes") or "")
        return ExternalAttachmentContent(
            provider_attachment_id=attachment_id,
            filename=str(att.get("name") or "attachment"),
            content_type=str(att.get("contentType") or "application/octet-stream"),
            content_bytes=base64.b64decode(content_b64) if content_b64 else b"",
        )

    async def revoke_token(self, *, token: str) -> None:
        _ = token
        # Microsoft Graph v2 OAuth relies on session revocation / local token deletion.
        return
