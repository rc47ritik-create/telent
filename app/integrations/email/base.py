"""Abstract email integration provider interface (Gmail / Microsoft Graph)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.integrations.email.schemas import (
    EmailSyncFetchResult,
    ExternalAttachmentContent,
    OAuthTokenBundle,
)


@runtime_checkable
class EmailProvider(Protocol):
    """Provider abstraction decoupling email ingestion domain from Gmail/Microsoft APIs."""

    provider_name: str

    def build_authorization_url(
        self,
        *,
        state: str,
        code_challenge: str,
        redirect_uri: str,
    ) -> str:
        """Build OAuth 2.0 consent URL with least-privilege scopes and PKCE."""
        ...

    async def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> OAuthTokenBundle:
        """Exchange OAuth authorization code for access/refresh tokens and mailbox profile."""
        ...

    async def refresh_access_token(self, *, refresh_token: str) -> OAuthTokenBundle:
        """Refresh an expired OAuth access token."""
        ...

    async def fetch_messages(
        self,
        *,
        access_token: str,
        cursor: str | None = None,
        max_results: int = 50,
    ) -> EmailSyncFetchResult:
        """Fetch inbound messages incrementally (via cursor) or bounded initial list."""
        ...

    async def download_attachment(
        self,
        *,
        access_token: str,
        message_id: str,
        attachment_id: str,
    ) -> ExternalAttachmentContent:
        """Download raw bytes of a specific attachment."""
        ...

    async def revoke_token(self, *, token: str) -> None:
        """Best-effort revocation of OAuth credentials on account disconnect."""
        ...
