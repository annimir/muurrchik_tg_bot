import hashlib
import hmac
import sys
import types
import unittest
from unittest.mock import patch

from fastapi import Response

from web.charts import build_daily_bars, build_line_chart, build_pie_chart
from web.rendering import media_caption, media_url

config_module = types.ModuleType('config.config')
config_module.config = types.SimpleNamespace(
    web_session_cookie_max_age_seconds=34560000, web_secure_cookies=False,
)
with patch.dict(sys.modules, {'config.config': config_module}):
    from web.auth import SESSION_COOKIE, set_session_cookie, verify_telegram_login


class TelegramLoginTests(unittest.TestCase):
    def test_verifies_signature_and_rejects_tampering(self):
        bot_token = '123456:test-token'
        now = 1_800_000_000
        fields = {'id': '100', 'first_name': 'Admin', 'auth_date': str(now - 30)}
        check_string = '\n'.join(f'{key}={fields[key]}' for key in sorted(fields))
        secret = hashlib.sha256(bot_token.encode()).digest()
        fields['hash'] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()

        self.assertTrue(verify_telegram_login(fields, bot_token, now=now))
        self.assertTrue(verify_telegram_login(
            {**fields, 'next': '/account', 'admin': ''}, bot_token, now=now,
        ))
        self.assertFalse(verify_telegram_login({**fields, 'id': '200'}, bot_token, now=now))
        self.assertFalse(verify_telegram_login(fields, bot_token, now=now + 601))

    def test_session_cookie_is_persistent_and_http_only(self):
        response = Response()
        set_session_cookie(response, 'opaque-token')

        cookie = response.headers['set-cookie']
        self.assertIn(f'{SESSION_COOKIE}=opaque-token', cookie)
        self.assertIn('Max-Age=34560000', cookie)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=lax', cookie)


class ChartTests(unittest.TestCase):
    def test_chart_contains_all_series_and_daily_values(self):
        rows = [
            {'day': __import__('datetime').date(2026, 1, 1), 'total': 2, 'photo': 1, 'video': 1, 'video_link': 0},
            {'day': __import__('datetime').date(2026, 1, 2), 'total': 4, 'photo': 2, 'video': 1, 'video_link': 1},
        ]

        chart = build_line_chart(rows)
        bars = build_daily_bars(rows[-1])

        self.assertEqual(len(chart['series']), 4)
        self.assertEqual(chart['maximum'], 4)
        self.assertEqual([bar['value'] for bar in bars], [4, 2, 1, 1])
        self.assertEqual(bars[0]['percent'], 100)

    def test_pie_chart_groups_remaining_tags(self):
        rows = [
            {'id': index, 'name': f'tag-{index}', 'cnt': 11 - index}
            for index in range(1, 11)
        ]

        chart = build_pie_chart(rows, limit=2)

        self.assertEqual(chart['total'], 55)
        self.assertEqual(len(chart['segments']), 3)
        self.assertEqual(chart['segments'][0]['cnt'], 10)
        self.assertEqual(chart['segments'][0]['percent_label'], '18,2')
        self.assertEqual(chart['segments'][-1]['name'], 'Остальные')
        self.assertEqual(chart['segments'][-1]['cnt'], 36)
        self.assertAlmostEqual(sum(segment['percent'] for segment in chart['segments']), 100)


class RenderingTests(unittest.TestCase):
    def test_media_caption_removes_hashtags_and_empty_lines(self):
        self.assertEqual(media_caption('Photo #царица\n#forest\nNext line'), 'Photo\nNext line')
        self.assertEqual(media_caption('#царица'), '')
        self.assertEqual(media_caption('https://example.com/#fragment'), 'https://example.com/#fragment')

    def test_media_url_keeps_multiple_tags_and_filters(self):
        self.assertEqual(
            media_url(tag_ids=[2, 5], kind='photo', page=3),
            '/media?tag=2&tag=5&kind=photo&sort=newest&page=3',
        )
        self.assertEqual(
            media_url(kind=['photo', 'video'], sort=['oldest', 'tag']),
            '/media?kind=photo&kind=video&sort=oldest&sort=tag',
        )
