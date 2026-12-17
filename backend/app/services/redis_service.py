from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

import redis

from app.config import get_settings

logger = logging.getLogger(__name__)

_redis_client: redis.Redis | None = None


def get_redis_client() -> redis.Redis:
    """Return a shared Redis client, falling back to FakeRedis if Redis is unavailable in dev/test."""
    global _redis_client
    if _redis_client is not None:
        return _redis_client

    settings = get_settings()
    redis_url = (settings.redis_url or "").strip()
    if not redis_url:
        import fakeredis

        _redis_client = fakeredis.FakeRedis(decode_responses=True)
        return _redis_client

    client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1.0)
    try:
        client.ping()
        _redis_client = client
    except Exception as exc:
        logger.warning("Redis unavailable at %s (%s); using in-memory FakeRedis fallback.", settings.redis_url, exc)
        import fakeredis

        _redis_client = fakeredis.FakeRedis(decode_responses=True)
    return _redis_client


def set_redis_client(client: redis.Redis | None) -> None:
    """Override Redis client (primarily for testing)."""
    global _redis_client
    _redis_client = client


@dataclass
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class RedisService:
    def __init__(self, client: redis.Redis | None = None):
        self.client = client or get_redis_client()

    def check_rate_limit(
        self,
        subject: str,
        limit: int | None = None,
        window_seconds: int | None = None,
    ) -> RateLimitResult:
        """Sliding-window rate limiter backed by Redis sorted sets."""
        settings = get_settings()
        limit = limit or settings.rate_limit_requests
        window = window_seconds or settings.rate_limit_window_seconds

        now = time.time()
        window_start = now - window
        key = f"ratelimit:{subject}"

        pipe = self.client.pipeline(transaction=True)
        pipe.zremrangebyscore(key, 0, window_start)
        pipe.zcard(key)
        _, current_count = pipe.execute()

        if current_count >= limit:
            oldest = self.client.zrange(key, 0, 0, withscores=True)
            retry_after = 1
            if oldest:
                retry_after = max(1, int(window - (now - oldest[0][1])) + 1)
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                retry_after_seconds=retry_after,
            )

        member = f"{now}:{uuid.uuid4().hex}"
        pipe = self.client.pipeline(transaction=True)
        pipe.zadd(key, {member: now})
        pipe.expire(key, window)
        pipe.execute()

        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=max(0, limit - (current_count + 1)),
            retry_after_seconds=0,
        )

    def get_idempotency_record(self, key: str) -> dict[str, Any] | None:
        raw = self.client.get(f"idempotency:{key}")
        if not raw:
            return None
        return json.loads(raw)

    def acquire_idempotency_lock(self, key: str, ttl_seconds: int | None = None) -> bool:
        ttl = ttl_seconds or get_settings().idempotency_ttl_seconds
        payload = json.dumps({"state": "in_progress"})
        return bool(self.client.set(f"idempotency:{key}", payload, nx=True, ex=ttl))

    def store_idempotency_response(
        self, key: str, response_payload: dict[str, Any], ttl_seconds: int | None = None
    ) -> None:
        ttl = ttl_seconds or get_settings().idempotency_ttl_seconds
        payload = json.dumps({"state": "completed", "response": response_payload}, default=str)
        self.client.set(f"idempotency:{key}", payload, ex=ttl)

    def release_idempotency_lock(self, key: str) -> None:
        self.client.delete(f"idempotency:{key}")

