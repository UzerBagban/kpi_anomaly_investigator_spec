"""Hybrid Redis cache with automatic thread-safe in-memory TTL fallback."""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import threading
import time
from typing import Any, Dict, Optional, Tuple

import redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CacheLookup:
    """Result of a cache read operation."""

    value: Optional[Any]
    hit: bool
    backend: str
    ttl_remaining: Optional[int] = None


class HybridCache:
    """JSON cache backed by Redis with seamless in-memory TTL fallback."""

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379/0",
        ttl_seconds: int = 300,
        key_prefix: str = "kpi_investigator",
        redis_client: Optional[redis.Redis] = None,
        max_memory_entries: int = 256,
    ) -> None:
        self.redis_url = redis_url
        self.ttl_seconds = max(1, int(ttl_seconds))
        self.key_prefix = key_prefix.strip(":") or "kpi_investigator"
        self.max_memory_entries = max(1, int(max_memory_entries))
        self._lock = threading.RLock()
        self._memory: Dict[str, Tuple[float, str]] = {}
        self._client: Optional[redis.Redis] = redis_client

        if self._client is None and self.redis_url:
            try:
                self._client = redis.Redis.from_url(
                    self.redis_url,
                    decode_responses=True,
                    protocol=2,
                    socket_connect_timeout=1.0,
                    socket_timeout=1.0,
                )
            except Exception as exc:
                logger.warning("Redis client initialization failed; using memory cache: %s", exc)
                self._client = None

    def _full_key(self, key: str) -> str:
        return f"{self.key_prefix}:{key}"

    def is_redis_available(self) -> bool:
        """Checks whether Redis responds to PING."""
        if self._client is None:
            return False
        try:
            return bool(self._client.ping())
        except RedisError:
            return False

    def get(self, key: str) -> CacheLookup:
        """Retrieves a cached JSON payload from Redis, falling back to memory."""
        namespaced = self._full_key(key)
        if self._client is not None:
            try:
                raw = self._client.get(namespaced)
                if raw is not None:
                    ttl = self._client.ttl(namespaced)
                    ttl_val = int(ttl) if isinstance(ttl, int) and ttl >= 0 else None
                    return CacheLookup(
                        value=json.loads(raw),
                        hit=True,
                        backend="redis",
                        ttl_remaining=ttl_val,
                    )
                return CacheLookup(value=None, hit=False, backend="redis")
            except (RedisError, json.JSONDecodeError) as exc:
                logger.debug("Redis GET fallback to memory for %s: %s", namespaced, exc)

        now = time.monotonic()
        with self._lock:
            entry = self._memory.get(namespaced)
            if entry is None:
                return CacheLookup(value=None, hit=False, backend="memory")
            expires_at, raw = entry
            if expires_at <= now:
                self._memory.pop(namespaced, None)
                return CacheLookup(value=None, hit=False, backend="memory")
            return CacheLookup(
                value=json.loads(raw),
                hit=True,
                backend="memory",
                ttl_remaining=max(0, int(expires_at - now)),
            )

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> str:
        """Stores a JSON-serializable payload in Redis (or memory fallback)."""
        namespaced = self._full_key(key)
        ttl = max(1, int(ttl_seconds if ttl_seconds is not None else self.ttl_seconds))
        encoded = json.dumps(value)

        if self._client is not None:
            try:
                self._client.set(namespaced, encoded, ex=ttl)
                return "redis"
            except RedisError as exc:
                logger.debug("Redis SET fallback to memory for %s: %s", namespaced, exc)

        now = time.monotonic()
        with self._lock:
            expired = [k for k, (exp, _) in self._memory.items() if exp <= now]
            for k in expired:
                self._memory.pop(k, None)
            if namespaced not in self._memory and len(self._memory) >= self.max_memory_entries:
                oldest_key = min(self._memory, key=lambda k: self._memory[k][0])
                self._memory.pop(oldest_key, None)
            self._memory[namespaced] = (now + ttl, encoded)
        return "memory"

    def invalidate_prefix(self, prefix: str = "") -> Dict[str, Any]:
        """Deletes all cached keys matching the given prefix across active backends."""
        pattern = f"{self._full_key(prefix)}*"
        deleted_redis = 0
        backend = "memory"

        if self._client is not None:
            try:
                batch: list[str] = []
                for key in self._client.scan_iter(match=pattern, count=200):
                    batch.append(key)
                    if len(batch) >= 200:
                        deleted_redis += int(self._client.delete(*batch))
                        batch.clear()
                if batch:
                    deleted_redis += int(self._client.delete(*batch))
                backend = "redis"
            except RedisError as exc:
                logger.debug("Redis invalidation fallback to memory: %s", exc)

        full_prefix = self._full_key(prefix)
        with self._lock:
            mem_keys = [k for k in self._memory if k.startswith(full_prefix)]
            for k in mem_keys:
                self._memory.pop(k, None)

        return {
            "backend": backend,
            "deleted": deleted_redis if backend == "redis" else len(mem_keys),
        }

    def stats(self) -> Dict[str, Any]:
        """Returns current cache backend status and key count."""
        if self.is_redis_available() and self._client is not None:
            try:
                key_count = sum(
                    1 for _ in self._client.scan_iter(match=f"{self.key_prefix}:*", count=200)
                )
                return {
                    "backend": "redis",
                    "redis_connected": True,
                    "ttl_seconds": self.ttl_seconds,
                    "cached_keys": key_count,
                }
            except RedisError:
                pass

        now = time.monotonic()
        with self._lock:
            expired = [k for k, (exp, _) in self._memory.items() if exp <= now]
            for k in expired:
                self._memory.pop(k, None)
            count = len(self._memory)
        return {
            "backend": "memory",
            "redis_connected": False,
            "ttl_seconds": self.ttl_seconds,
            "cached_keys": count,
        }
