import unittest
from datetime import date
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class PublicCatalogApiTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from web.app import create_app

        self.client = TestClient(create_app())
        self.user = queries.ensure_user(100, 'player')
        queries.db(
            "INSERT INTO games (code, name) VALUES ('genshin', 'Genshin Impact')"
        ).close()
        queries.toggle_user_game(self.user['id'], 'genshin')
        queries.set_birthday(self.user['tg_id'], self.user['tag'], 5, 1, 2000)
        self.character = queries.create_character_row(
            self.user['id'], 'Hero', date(2000, 2, 3), 'photo-file', 'Character bio', True,
        )
        self.tag = queries.create_tag('Hero')
        queries.log_tag_usage(
            self.tag['id'], 10, self.user['tg_id'], 'photo', chat_id=200,
            media_file_id='photo-file', media_file_unique_id='photo-unique', caption='Hero art',
        )
        self.tier_list = queries.db(
            '''
            INSERT INTO tier_list (user_id, title, author_note)
            VALUES (%s, %s, %s) RETURNING *
            ''',
            (self.user['id'], 'My tier list', 'Subjective impressions\nNot a meta ranking'),
        ).one()
        queries.db(
            'INSERT INTO tier_list_game (tier_list_id, game_code) VALUES (%s, %s)',
            (self.tier_list['id'], 'genshin'),
        ).close()
        from services.tierlist_catalog import list_tierlist_characters, reset_tierlist_catalog_cache

        reset_tierlist_catalog_cache()
        list_tierlist_characters()
        queries.db(
            "INSERT INTO tier_list_entry (tier_list_id, character_id, tier, position) VALUES (%s, 'barbara', 'S', 0)",
            (self.tier_list['id'],),
        ).close()

    def tearDown(self):
        self.client.close()

    def test_characters_tierlists_and_full_news(self):
        from database.news import create_news

        news = create_news(100, 'Public news', 'Summary', 'Full text', True, tags=['community'])

        characters = self.client.get('/api/v1/characters')
        self.assertEqual(characters.status_code, 200)
        self.assertEqual(characters.json()[0]['name'], 'Hero')
        self.assertEqual(characters.json()[0]['owner']['name'], 'player')
        detail = self.client.get(f'/api/v1/characters/{self.character["id"]}')
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()['tags'][0]['name'], 'Hero')
        self.assertEqual(detail.json()['media'][0]['alt'], 'Hero art')
        self.assertEqual(detail.json()['birthDate'], '2000-02-03')
        self.assertEqual(self.client.get('/api/v1/characters/999999').status_code, 404)

        tierlists = self.client.get('/api/v1/tierlists')
        self.assertEqual(tierlists.status_code, 200)
        self.assertEqual(tierlists.json()[0]['owner']['name'], 'player')
        self.assertEqual(tierlists.json()[0]['authorNote'], 'Subjective impressions\nNot a meta ranking')
        self.assertEqual(tierlists.json()[0]['rankedCount'], 1)
        self.assertEqual(tierlists.json()[0]['previewRows'][0]['tier'], 'S')
        self.assertEqual(tierlists.json()[0]['previewRows'][0]['characters'][0]['id'], 'barbara')
        tierlist = self.client.get(f'/api/v1/tierlists/{self.tier_list["id"]}')
        self.assertEqual(tierlist.status_code, 200)
        self.assertEqual(tierlist.json()['authorNote'], 'Subjective impressions\nNot a meta ranking')
        self.assertEqual(tierlist.json()['entries'][0]['characterId'], 'barbara')
        self.assertEqual(tierlist.json()['entries'][0]['character']['name'], 'Барбара')
        self.assertEqual(self.client.get('/api/v1/tierlists/999999').status_code, 404)
        catalog = self.client.get('/api/v1/tierlists/catalog?game=genshin')
        self.assertEqual(catalog.status_code, 200)
        self.assertTrue(any(item['id'] == 'barbara' for item in catalog.json()))

        news_response = self.client.get(f'/api/v1/news/{news["id"]}')
        self.assertEqual(news_response.status_code, 200)
        self.assertEqual(news_response.json()['content'], 'Full text')
        self.assertEqual(news_response.json()['tags'], ['community'])
        self.assertEqual(news_response.json()['media'], [])
        self.assertEqual(self.client.get('/api/v1/news/999999').status_code, 404)

    def test_calendar_static_content_stats_and_search(self):
        from database.calendar import create_calendar_event

        today = date.today()
        create_calendar_event(
            100, 'genshin', 'Community event', 'Description', 'event', today, today,
        )
        queries.db(
            '''
            INSERT INTO calendar_activity (game_code, code, name, description, schedule_rule)
            VALUES ('genshin', 'abyss', 'Abyss', 'Monthly', 'month_16') RETURNING id
            '''
        ).close()
        activity_id = queries.db(
            "SELECT id FROM calendar_activity WHERE code = 'abyss'"
        ).one()['id']
        queries.db(
            '''
            INSERT INTO calendar_activity_cycle (activity_id, start_date, end_date, details)
            VALUES (%s, %s, %s, '{"first_half":"First","second_half":"Second"}'::jsonb)
            ''',
            (activity_id, today, today),
        ).close()

        events = self.client.get(
            f'/api/v1/calendar/events?date_from={today.isoformat()}&date_to={today.isoformat()}'
        )
        self.assertEqual(events.status_code, 200)
        kinds = {item['kind'] for item in events.json()}
        self.assertIn('event', kinds)
        self.assertIn('activity', kinds)
        birthdays = self.client.get(
            '/api/v1/calendar/events?date_from=2000-01-01&date_to=2000-12-31'
        )
        self.assertEqual({item['kind'] for item in birthdays.json()}, {
            'player_birthday', 'character_birthday',
        })
        self.assertEqual(self.client.get('/api/v1/calendar/events?type=unknown').status_code, 400)

        self.assertTrue(self.client.get('/api/v1/tags').json()[0]['name'])
        self.assertEqual(self.client.get('/api/v1/games').json(), [{
            'code': 'genshin', 'name': 'Genshin Impact',
        }])
        lore = self.client.get('/api/v1/lore')
        self.assertEqual(lore.status_code, 200)
        self.assertGreater(len(lore.json()['entries']), 0)
        self.assertGreater(lore.json()['games'][0]['entryCount'], 0)
        insights = self.client.get('/api/v1/insights')
        self.assertEqual(insights.status_code, 200)
        self.assertIn('map', insights.json()['insights'])
        self.assertGreater(len(self.client.get('/api/v1/commands').json()), 0)
        stats = self.client.get('/api/v1/stats').json()
        self.assertEqual(stats['users'], 1)
        self.assertEqual(stats['characters'], 1)
        self.assertEqual(stats['media'], 1)

        search = self.client.get('/api/v1/search?q=Hero')
        self.assertEqual(search.status_code, 200)
        groups = search.json()['groups']
        self.assertTrue(groups['media'])
        self.assertTrue(groups['players'])
        self.assertTrue(groups['characters'])
        self.assertEqual(self.client.get('/api/v1/search?q=x').json()['groups']['media'], [])

    def test_external_calendar_uses_only_fixed_sources(self):
        with patch(
            'web.routes.api_calendar_external.get_cached_json',
            return_value={'events': [], 'banners': [], 'challenges': []},
        ) as cached:
            response = self.client.get('/api/v1/calendar/feeds/genshin')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['events'], [])
            cached.assert_called_once_with(
                'ennead:calendar:genshin',
                'https://api.ennead.cc/mihoyo/genshin/calendar?lang=ru',
                timeout=25,
            )

        with patch('web.routes.api_calendar_external.get_cached_json', return_value=[]):
            self.assertEqual(self.client.get('/api/v1/calendar/news/starrail/notices').status_code, 200)
            self.assertEqual(self.client.get('/api/v1/calendar/news/honkai/notices').status_code, 200)
            self.assertEqual(self.client.get('/api/v1/calendar/news/petitplanet/events').status_code, 200)
            self.assertEqual(self.client.get('/api/v1/calendar/versions/sr').status_code, 200)
            self.assertEqual(self.client.get('/api/v1/calendar/genshin-characters').status_code, 200)
            self.assertEqual(self.client.get('/api/v1/calendar/zenless-catalog/avatars').status_code, 200)
        with patch(
            'web.routes.api_calendar_external.get_petitplanet_calendar',
            return_value={'events': [], 'banners': [], 'challenges': []},
        ):
            self.assertEqual(self.client.get('/api/v1/calendar/feeds/petitplanet').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/calendar/feeds/unknown').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/calendar/news/genshin/unknown').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/calendar/versions/unknown').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/calendar/zenless-catalog/unknown').status_code, 404)

    def test_external_calendar_reports_unavailable_source(self):
        from services.external_api_cache import ExternalSourceUnavailable

        with patch(
            'web.routes.api_calendar_external.get_cached_json',
            side_effect=ExternalSourceUnavailable,
        ):
            response = self.client.get('/api/v1/calendar/feeds/genshin')
        self.assertEqual(response.status_code, 502)

    def test_openapi_contains_catalog_without_admin_paths(self):
        schema = self.client.get('/api/v1/openapi.json').json()
        for path in (
            '/api/v1/characters', '/api/v1/characters/{character_id}',
            '/api/v1/character-catalog', '/api/v1/character-catalog/{character_id}', '/api/v1/tierlists',
            '/api/v1/tierlists/catalog', '/api/v1/tierlists/{tier_list_id}',
            '/api/v1/calendar/events', '/api/v1/calendar/feeds/{game}',
            '/api/v1/calendar/news/{game}/{category}', '/api/v1/calendar/versions/{code}',
            '/api/v1/calendar/genshin-characters', '/api/v1/calendar/zenless-catalog/{name}',
            '/api/v1/news/{news_id}', '/api/v1/tags',
            '/api/v1/games', '/api/v1/lore', '/api/v1/insights', '/api/v1/commands',
            '/api/v1/stats', '/api/v1/search',
        ):
            self.assertIn(path, schema['paths'])
        self.assertTrue(all(path.startswith('/api/v1/') for path in schema['paths']))
        self.assertFalse(any(name.startswith('Body_admin') for name in schema['components']['schemas']))
        for name in ('Character', 'CanonicalCharacter', 'CanonicalCharacterOwner', 'TierList', 'TierListPreviewRow', 'CalendarEvent', 'LorePage', 'InsightsPage', 'SearchResponse', 'NewsMediaItem'):
            self.assertIn(name, schema['components']['schemas'])
