import json
import os
import time

import httpx
import redis

FRESH_TTL_SECONDS = 15 * 60
STALE_TTL_SECONDS = 48 * 60 * 60


class ExternalSourceUnavailable(Exception):
    pass


class ExternalJsonCache:
    def __init__(self, url=None, client=None):
        self.url = url or os.getenv('REDIS_URL', 'redis://localhost:6379/0')
        self._client = client

    @property
    def client(self):
        if self._client is None:
            self._client = redis.Redis.from_url(
                self.url,
                decode_responses=True,
                socket_connect_timeout=3,
                socket_timeout=5,
            )
        return self._client

    @staticmethod
    def _fetch_json(url, timeout):
        response = httpx.get(
            url,
            timeout=timeout,
            follow_redirects=True,
            headers={'Accept': 'application/json', 'User-Agent': 'Paimon-External-Cache/1.0'},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, (dict, list)):
            raise ValueError('External API returned a non-JSON payload')
        return payload

    def _read(self, key):
        try:
            raw = self.client.get(key)
        except redis.RedisError:
            return None
        if raw is None:
            return None
        try:
            entry = json.loads(raw)
            fetched_at = float(entry['fetchedAt'])
            payload = entry['payload']
            if not isinstance(payload, (dict, list)):
                return None
            return {'fetchedAt': fetched_at, 'payload': payload}
        except (KeyError, TypeError, ValueError):
            return None

    def _write(self, key, payload, stale_ttl):
        entry = json.dumps(
            {'fetchedAt': time.time(), 'payload': payload},
            ensure_ascii=False,
            separators=(',', ':'),
        )
        try:
            self.client.set(key, entry, ex=stale_ttl)
        except redis.RedisError:
            pass

    def get_json(
        self,
        key,
        url,
        *,
        timeout=25,
        fresh_ttl=FRESH_TTL_SECONDS,
        stale_ttl=STALE_TTL_SECONDS,
    ):
        cache_key = f'external-json:{key}'
        entry = self._read(cache_key)
        now = time.time()
        if entry and 0 <= now - entry['fetchedAt'] < fresh_ttl:
            return entry['payload']

        try:
            lock = self.client.lock(
                f'{cache_key}:lock',
                timeout=max(10, timeout + 5),
                blocking=True,
                blocking_timeout=timeout,
            )
            locked = lock.acquire()
        except redis.RedisError:
            lock = None
            locked = False

        if not locked and lock is not None:
            current = self._read(cache_key)
            if current:
                return current['payload']
            raise ExternalSourceUnavailable

        try:
            if locked:
                current = self._read(cache_key)
                now = time.time()
                if current and 0 <= now - current['fetchedAt'] < fresh_ttl:
                    return current['payload']
                if current:
                    entry = current
            try:
                payload = self._fetch_json(url, timeout)
            except (httpx.HTTPError, ValueError) as exc:
                now = time.time()
                if entry and 0 <= now - entry['fetchedAt'] < stale_ttl:
                    return entry['payload']
                raise ExternalSourceUnavailable from exc
            self._write(cache_key, payload, stale_ttl)
            return payload
        finally:
            if locked:
                try:
                    lock.release()
                except redis.RedisError:
                    pass


external_json_cache = ExternalJsonCache()


def get_cached_json(key, url, **kwargs):
    return external_json_cache.get_json(key, url, **kwargs)
