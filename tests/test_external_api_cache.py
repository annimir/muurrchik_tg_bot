import json
import os
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import httpx
import redis

from services.external_api_cache import ExternalJsonCache, ExternalSourceUnavailable

TEST_REDIS_URL = os.getenv('TEST_REDIS_URL')


class ExternalJsonCacheFallbackTests(unittest.TestCase):
    def test_fetches_directly_when_redis_is_unavailable(self):
        client = redis.Redis.from_url(
            'redis://127.0.0.1:1/15',
            decode_responses=True,
            socket_connect_timeout=0.05,
            socket_timeout=0.05,
        )
        cache = ExternalJsonCache(client=client)
        with patch.object(cache, '_fetch_json', return_value={'events': []}) as fetch:
            self.assertEqual(cache.get_json('unavailable', 'https://example.com/feed'), {'events': []})
        fetch.assert_called_once()
        client.close()


@unittest.skipUnless(TEST_REDIS_URL, 'Требуется TEST_REDIS_URL')
class ExternalJsonCacheRedisTests(unittest.TestCase):
    def setUp(self):
        self.client = redis.Redis.from_url(TEST_REDIS_URL, decode_responses=True)
        self.client.ping()
        self.cache = ExternalJsonCache(client=self.client)
        self.name = 'test:' + uuid.uuid4().hex
        self.key = 'external-json:' + self.name

    def tearDown(self):
        self.client.delete(self.key, self.key + ':lock')
        self.client.close()

    def test_reuses_fresh_values_and_serves_stale_values_during_outages(self):
        with patch.object(self.cache, '_fetch_json', return_value={'events': [1]}) as fetch:
            first = self.cache.get_json(self.name, 'https://example.com/feed')
            second = self.cache.get_json(self.name, 'https://example.com/feed')
        self.assertEqual(first, {'events': [1]})
        self.assertEqual(second, first)
        self.assertEqual(fetch.call_count, 1)
        self.assertGreater(self.client.ttl(self.key), 47 * 60 * 60)

        stale = {'fetchedAt': time.time() - 16 * 60, 'payload': {'events': ['last-known-good']}}
        self.client.set(self.key, json.dumps(stale), ex=60 * 60)
        with patch.object(self.cache, '_fetch_json', side_effect=httpx.ConnectError('offline')):
            self.assertEqual(
                self.cache.get_json(self.name, 'https://example.com/feed'),
                {'events': ['last-known-good']},
            )

        expired = {'fetchedAt': time.time() - 49 * 60 * 60, 'payload': {'events': []}}
        self.client.set(self.key, json.dumps(expired), ex=60 * 60)
        with patch.object(self.cache, '_fetch_json', side_effect=httpx.ConnectError('offline')):
            with self.assertRaises(ExternalSourceUnavailable):
                self.cache.get_json(self.name, 'https://example.com/feed')

    def test_joins_concurrent_refreshes(self):
        def slow_fetch(url, timeout):
            time.sleep(0.15)
            return {'events': ['shared']}

        with patch.object(self.cache, '_fetch_json', side_effect=slow_fetch) as fetch:
            with ThreadPoolExecutor(max_workers=6) as executor:
                results = list(executor.map(
                    lambda _: self.cache.get_json(self.name, 'https://example.com/feed'),
                    range(6),
                ))

        self.assertEqual(results, [{'events': ['shared']}] * 6)
        self.assertEqual(fetch.call_count, 1)
