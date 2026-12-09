import unittest

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class WishBannerSyncTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        queries.db(
            "INSERT INTO games (code, name) VALUES ('genshin', 'Genshin Impact'), ('hsr', 'Honkai: Star Rail'), ('zzz', 'Zenless Zone Zero')"
        ).close()
        queries.db(
            '''
            INSERT INTO character_catalog (id, game_code, name, image, data, position)
            VALUES ('acheron', 'hsr', 'Ахерон', '/static/api-media-link.svg',
                '{"name": "Acheron", "rarity": 5}'::jsonb, 0)
            '''
        ).close()

    def test_sync_is_idempotent_and_preserves_manual_visibility(self):
        from database.wishes import list_wish_banners, list_wish_items, set_wish_banner_active
        from services.wish_banner_sync import sync_wish_banners

        feeds = {
            'hsr': {
                'banners': [
                    {
                        'id': 1001, 'name': 'Тестовый баннер HSR',
                        'start_time': 1796700000, 'end_time': 1796800000,
                        'characters': [{'name': 'Ахерон', 'rarity': 5}],
                    },
                    {'id': 1002, 'name': 'Нет соответствия', 'characters': [{'name': 'Неизвестный герой'}]},
                ],
            },
        }
        first = sync_wish_banners(feeds, ('hsr',))
        self.assertEqual(first['hsr']['created'], 1)
        self.assertEqual(first['hsr']['skipped'], 1)
        self.assertEqual(first['hsr']['unmapped'], 1)
        event = queries.db("SELECT * FROM wish_events WHERE game_code = 'hsr'").one()
        banners = list_wish_banners(event['id'])
        self.assertEqual(len(banners), 1)
        banner = banners[0]
        self.assertEqual(banner['mode'], 'auto')
        self.assertEqual(banner['source_event_id'], '1001')
        self.assertIsNotNone(banner['source_data'])
        items = list_wish_items(banner['id'])
        self.assertTrue(any(item['featured'] for item in items))
        self.assertTrue(any(item['rarity'] == 3 for item in items))
        self.assertTrue(any(not item['featured'] for item in items))

        set_wish_banner_active(100, banner['id'], False)
        second = sync_wish_banners(feeds, ('hsr',))
        self.assertEqual(second['hsr']['updated'], 1)
        self.assertEqual(len(list_wish_banners(event['id'])), 1)
        self.assertFalse(list_wish_banners(event['id'])[0]['is_active'])
        self.assertEqual(len(list_wish_items(banner['id'])), len(items))


if __name__ == '__main__':
    unittest.main()
