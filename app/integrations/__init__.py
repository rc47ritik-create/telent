"""External service integration infrastructure and provider contracts."""

from app.integrations.contracts import (
    ASRProviderProtocol,
    AvatarSessionProtocol,
    EmailIngestionProviderProtocol,
    LLMProviderProtocol,
    ObjectStorageProtocol,
    TTSProviderProtocol,
)
from app.integrations.redis import RedisCacheStore, RedisManager, RedisQueueBackend

__all__ = [
    "ASRProviderProtocol",
    "AvatarSessionProtocol",
    "EmailIngestionProviderProtocol",
    "LLMProviderProtocol",
    "ObjectStorageProtocol",
    "RedisCacheStore",
    "RedisManager",
    "RedisQueueBackend",
    "TTSProviderProtocol",
]
