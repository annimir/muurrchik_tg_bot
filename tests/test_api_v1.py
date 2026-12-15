import unittest

from fastapi.testclient import TestClient

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class PublicApiTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from web.app import create_app

        self.client = TestClient(create_app())
        self.user = queries.ensure_user(100, 'player')
        queries.db(
            "INSERT INTO games (code, name) VALUES ('genshin', 'Genshin Impact')"
        ).close()
        queries.toggle_user_game(self.user['id'], 'genshin')
        queries.upsert_user_card_bio(self.user['id'], 'Public bio')
        queries.set_birthday(self.user['tg_id'], self.user['tag'], 5, 1, 2000)
        queries.db(
            'INSERT INTO user_titles (user_id, name) VALUES (%s, %s)',
            (self.user['id'], 'Архонт тестов'),
        ).close()
        self.character = queries.create_character_row(
            self.user['id'], 'Hero', None, 'photo-file', 'Character bio', True,
        )
        self.tag = queries.create_tag('adventure')
        queries.log_tag_usage(
            self.tag['id'], 10, self.user['tg_id'], 'photo', chat_id=200,
            media_file_id='photo-file', media_file_unique_id='photo-unique',
            caption='Forest photo #adventure', media_width=1200, media_height=800,
        )
        queries.log_tag_usage(
            self.tag['id'], 11, self.user['tg_id'], 'video_link', chat_id=200,
            media_url='https://youtu.be/video-id', caption='Video link',
        )

    def tearDown(self):
        self.client.close()

    def test_media_filters_details_and_cors(self):
        response = self.client.get(
            '/api/v1/media?kind=photo&tag=Adventure', headers={'Origin': 'https://next.murrlestia.ru'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['access-control-allow-origin'], 'https://next.murrlestia.ru')
        payload = response.json()
        self.assertEqual(payload['total'], 1)
        self.assertEqual(payload['page'], 1)
        self.assertEqual(payload['pages'], 1)
        item = payload['items'][0]
        self.assertEqual(item['kind'], 'photo')
        self.assertEqual(item['alt'], 'Forest photo')
        self.assertEqual(item['author']['href'], f'/users/{self.user["id"]}')
        self.assertEqual(item['tags'], ['adventure'])
        self.assertEqual((item['width'], item['height']), (1200, 800))
        self.assertEqual(item['thumbnailUrl'], f'http://testserver/media/files/{item["id"]}/thumbnail')
        self.assertNotIn('tg_id', item)

        detail = self.client.get(f'/api/v1/media/{item["id"]}')
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json(), item)
        self.assertEqual(self.client.post(f'/api/v1/media/{item["id"]}').status_code, 405)

        links = self.client.get('/api/v1/media?kind=link').json()
        self.assertEqual(links['total'], 1)
        self.assertEqual(links['items'][0]['kind'], 'link')
        self.assertEqual(links['items'][0]['sourceUrl'], 'https://youtu.be/video-id')
        self.assertTrue(links['items'][0]['image'].endswith('/static/api-media-link.svg'))
        self.assertNotIn('thumbnailUrl', links['items'][0])

        self.assertEqual(self.client.get('/api/v1/media?tag=unknown').json()['total'], 0)
        self.assertEqual(self.client.get('/api/v1/media?kind=unknown').status_code, 400)
        self.assertEqual(self.client.get('/api/v1/media?date_from=invalid').status_code, 400)
        self.assertEqual(self.client.get('/api/v1/media/999999').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/media?page=0').status_code, 422)
        self.assertNotIn(
            'access-control-allow-origin',
            self.client.get('/api/v1/media', headers={'Origin': 'https://example.com'}).headers,
        )

    def test_media_supports_repeated_tag_and_game_filters(self):
        queries.db("INSERT INTO games (code, name) VALUES ('hsr', 'Honkai: Star Rail')").close()
        queries.db(
            '''
            INSERT INTO character_catalog (id, game_code, name, image, data, position)
            VALUES ('hsr-test', 'hsr', 'HSR Test', '/static/api-media-link.svg', '{}', 0)
            '''
        ).close()
        second_tag = queries.create_tag('secondary')
        queries.log_tag_usage(
            second_tag['id'], 12, self.user['tg_id'], 'photo', chat_id=200,
            media_file_id='second-photo', media_file_unique_id='second-unique',
        )
        queries.db(
            '''
            INSERT INTO tag_character (tag_id, character_id, relation)
            SELECT %s, id, 'main' FROM character_catalog WHERE game_code = 'genshin' ORDER BY id LIMIT 1
            ''',
            (self.tag['id'],),
        ).close()
        queries.db(
            '''
            INSERT INTO tag_character (tag_id, character_id, relation)
            SELECT %s, id, 'main' FROM character_catalog WHERE game_code = 'hsr' ORDER BY id LIMIT 1
            ''',
            (second_tag['id'],),
        ).close()

        response = self.client.get('/api/v1/media?kind=photo&tag=Adventure&tag=Secondary&tag=Adventure')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['total'], 2)
        self.assertEqual(len({item['id'] for item in response.json()['items']}), 2)

        response = self.client.get('/api/v1/media?kind=photo&game=genshin&game=hsr')
        self.assertEqual(response.json()['total'], 2, response.text)
        self.assertEqual(self.client.get('/api/v1/media?kind=photo&tag=Adventure&tag=unknown').json()['total'], 1)
        self.assertEqual(self.client.get('/api/v1/media?tag=unknown').json()['total'], 0)
        self.assertEqual(self.client.get('/api/v1/media?game=unknown').status_code, 400)

    def test_players_profiles_and_news(self):
        from database.news import create_news

        news = create_news(100, 'Public news', 'Summary', 'Full text', True)
        tier_list = queries.db(
            'INSERT INTO tier_list (user_id, title) VALUES (%s, %s) RETURNING *',
            (self.user['id'], 'My tier list'),
        ).one()
        queries.db(
            'INSERT INTO tier_list_game (tier_list_id, game_code) VALUES (%s, %s)',
            (tier_list['id'], 'genshin'),
        ).close()

        players = self.client.get('/api/v1/players')
        self.assertEqual(players.status_code, 200)
        summary = players.json()[0]
        self.assertEqual(summary['slug'], str(self.user['id']))
        self.assertEqual(summary['name'], 'player')
        self.assertEqual(summary['role'], 'Архонт тестов')
        self.assertEqual(summary['games'], ['Genshin Impact'])
        self.assertEqual(summary['characters'][0]['name'], 'Hero')
        self.assertNotIn('tg_id', summary)

        response = self.client.get(f'/api/v1/players/{self.user["id"]}')
        self.assertEqual(response.status_code, 200)
        profile = response.json()
        self.assertEqual(profile['bio'], 'Public bio')
        self.assertEqual(profile['birthday'], '5 января 2000')
        self.assertEqual(profile['media'][0]['author']['name'], 'player')
        self.assertEqual(profile['tierlists'], [{
            'title': 'My tier list',
            'game': 'Genshin Impact',
            'href': f'/tierlists/{tier_list["id"]}',
        }])
        self.assertEqual(profile['news'], [{
            'id': str(news['id']),
            'title': 'Public news',
            'description': 'Summary',
            'publishedAt': news['published_at'].date().isoformat(),
            'href': f'http://testserver/news/{news["id"]}',
            'authorSlug': str(self.user['id']),
            'source': 'community',
        }])

        news_response = self.client.get('/api/v1/news')
        self.assertEqual(news_response.status_code, 200)
        self.assertEqual(news_response.json(), profile['news'])
        self.assertEqual(self.client.get('/api/v1/players/not-a-player').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/players/999999').status_code, 404)
        static = self.client.get('/static/api-media-link.svg')
        self.assertEqual(static.status_code, 200)
        self.assertIn('origin', static.headers['vary'].lower())

    def test_openapi_schema_contains_routes_and_response_models(self):
        response = self.client.get(
            '/api/v1/openapi.json', headers={'Origin': 'https://next.murrlestia.ru'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['access-control-allow-origin'], 'https://next.murrlestia.ru')
        schema = response.json()
        self.assertEqual(schema['info']['title'], 'P.A.I.M.O.N. — архив сообщества')
        self.assertEqual(schema['info']['version'], '0.11.0')
        self.assertEqual(set(schema['paths']), {
            '/api/v1/media', '/api/v1/media/{usage_id}', '/api/v1/news',
            '/api/v1/players', '/api/v1/players/{slug}',
            '/api/v1/characters', '/api/v1/characters/{character_id}',
            '/api/v1/character-catalog', '/api/v1/character-catalog/{character_id}',
            '/api/v1/tierlists', '/api/v1/tierlists/catalog', '/api/v1/tierlists/{tier_list_id}',
            '/api/v1/calendar/events', '/api/v1/calendar/feeds/{game}',
            '/api/v1/calendar/news/{game}/{category}', '/api/v1/calendar/versions/{code}',
            '/api/v1/calendar/genshin-characters', '/api/v1/calendar/zenless-catalog/{name}',
            '/api/v1/news/{news_id}', '/api/v1/tags', '/api/v1/games', '/api/v1/lore',
            '/api/v1/insights', '/api/v1/commands',
            '/api/v1/stats', '/api/v1/search',
        })
        self.assertEqual(
            schema['paths']['/api/v1/media']['get']['responses']['200']['content']['application/json']['schema']['$ref'],
            '#/components/schemas/MediaPage',
        )
        parameters = {
            parameter['name']: parameter for parameter in schema['paths']['/api/v1/media']['get']['parameters']
        }
        self.assertEqual(parameters['tag']['schema']['type'], 'array')
        self.assertEqual(parameters['game']['schema']['type'], 'array')
        self.assertTrue({
            'MediaAuthor', 'MediaItem', 'MediaPage', 'NewsItem', 'PlayerCharacter',
            'PlayerProfile', 'PlayerSummary', 'PlayerTierlist', 'HTTPValidationError', 'ValidationError',
        } <= set(schema['components']['schemas']))
        self.assertFalse(any(name.startswith('Body_admin') for name in schema['components']['schemas']))
        self.assertIn(
            'authorNote', schema['components']['schemas']['TierListSummary']['properties'],
        )
        self.assertEqual(self.client.get('/docs').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/docs').status_code, 404)
