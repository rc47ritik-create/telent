"""Factory resolving Gmail and Microsoft Graph EmailProvider adapters from Settings."""

from __future__ import annotations

from app.core.config import Settings
from app.core.exceptions import BadRequestError
from app.integrations.email.base import EmailProvider
from app.integrations.email.gmail import GmailEmailProvider
from app.integrations.email.microsoft_graph import MicrosoftGraphEmailProvider
from app.modules.email_ingestion.models import EmailAccountProvider


class EmailProviderFactory:
    """Resolves configured or test-injected EmailProvider instances by provider enum."""

    def __init__(
        self,
        settings: Settings,
        *,
        overrides: dict[EmailAccountProvider, EmailProvider] | None = None,
    ) -> None:
        self._settings = settings
        self._providers: dict[EmailAccountProvider, EmailProvider] = {
            EmailAccountProvider.GMAIL: GmailEmailProvider(
                client_id=settings.GMAIL_CLIENT_ID,
                client_secret=(
                    settings.GMAIL_CLIENT_SECRET.get_secret_value()
                    if settings.GMAIL_CLIENT_SECRET
                    else None
                ),
            ),
            EmailAccountProvider.MICROSOFT: MicrosoftGraphEmailProvider(
                client_id=settings.MICROSOFT_CLIENT_ID,
                client_secret=(
                    settings.MICROSOFT_CLIENT_SECRET.get_secret_value()
                    if settings.MICROSOFT_CLIENT_SECRET
                    else None
                ),
                tenant_id=settings.MICROSOFT_TENANT_ID,
            ),
        }
        if overrides:
            self._providers.update(overrides)

    def get_provider(self, provider: EmailAccountProvider | str) -> EmailProvider:
        key = (
            provider
            if isinstance(provider, EmailAccountProvider)
            else EmailAccountProvider(str(provider).lower())
        )
        instance = self._providers.get(key)
        if instance is None:
            raise BadRequestError(f"Unsupported email provider: {provider}")
        return instance

    def get_redirect_uri(self, provider: EmailAccountProvider) -> str:
        if provider == EmailAccountProvider.GMAIL:
            return self._settings.effective_gmail_redirect_uri
        return self._settings.effective_microsoft_redirect_uri
