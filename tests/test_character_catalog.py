import unittest
from datetime import date

from fastapi.testclient import TestClient

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class CharacterCatalogTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from web.app import create_app

        queries.db(
            "INSERT INTO games (code, name) VALUES "
            "('genshin', 'Genshin Impact'), ('hsr', 'Honkai: Star Rail'), ('zzz', 'Zenless Zone Zero'), "
            "('hi3', 'Honkai Impact 3rd')"
        ).close()
        self.user = queries.ensure_user(100, 'player')
        self.other_user = queries.ensure_user(200, 'other')
        self.client = TestClient(create_app())
        from services.tierlist_catalog import list_tierlist_characters

        list_tierlist_characters()

    def tearDown(self):
        self.client.close()

    def test_rizly_has_shared_game_birthday_owner_and_tag(self):
        queries.create_character_row(
            self.user['id'], 'Ризли', date(2000, 11, 23), None, 'Bio', True,
        )
        tag = queries.create_tag('ризли')
        queries.log_tag_usage(
            tag['id'], 10, self.user['tg_id'], 'photo', chat_id=200,
            media_file_id='wriothesley-photo', media_file_unique_id='wriothesley-unique',
        )

        detail = self.client.get('/api/v1/character-catalog/wriothesley')
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()['game'], 'genshin')
        self.assertEqual((detail.json()['birthMonth'], detail.json()['birthDay']), (11, 23))
        self.assertEqual(detail.json()['owners'][0]['name'], 'player')
        self.assertEqual(
            detail.json()['owners'][0]['characterHref'],
            f'/character-cards/{detail.json()["owners"][0]["characterId"]}',
        )
        self.assertEqual(detail.json()['tags'][0]['name'], 'ризли')
        self.assertEqual(detail.json()['media'][0]['alt'], 'Материал: ризли')

        player = next(item for item in self.client.get('/api/v1/players').json() if item['name'] == 'player')
        self.assertEqual(player['characters'][0]['catalogId'], 'wriothesley')
        self.assertEqual(player['characters'][0]['gameCode'], 'genshin')
        self.assertEqual(player['characters'][0]['birthDay'], 23)

        genshin = self.client.get('/api/v1/media?game=genshin')
        self.assertEqual(genshin.status_code, 200, genshin.text)
        self.assertEqual(genshin.json()['total'], 1)
        self.assertEqual(genshin.json()['items'][0]['gameCodes'], ['genshin'])
        self.assertEqual(self.client.get('/api/v1/media?game=hsr').json()['total'], 0)
        self.assertEqual(self.client.get('/api/v1/media?game=unknown').status_code, 400)

    def test_furina_and_focalors_stay_distinct_but_share_tag(self):
        from services.tierlist_catalog import get_tierlist_character, save_tierlist_character
        from web.queries import add_admin_tag_alias

        fokalors = {**get_tierlist_character('furina'), 'id': 'fokalors', 'name': 'Фокалорс'}
        save_tierlist_character(100, 'fokalors', fokalors)
        focalors = queries.create_character_row(
            self.user['id'], 'Фокалорс', None, None, 'Focalors role', True,
        )
        furina = queries.create_character_row(
            self.other_user['id'], 'Фурина', None, None, 'Furina role', True,
        )
        furina_tag = queries.create_tag('фурина')
        add_admin_tag_alias(100, furina_tag['id'], '', focalors['id'])

        self.assertNotEqual(focalors['catalog_id'], furina['catalog_id'])
        self.assertEqual(focalors['catalog_id'], 'fokalors')
        self.assertEqual(furina['catalog_id'], 'furina')
        self.assertEqual([tag['name'] for tag in queries.get_character_tags(focalors['id'])], ['фурина'])

        detail = self.client.get('/api/v1/character-catalog/fokalors')
        self.assertEqual(detail.json()['owners'][0]['name'], 'player')
        self.assertEqual(detail.json()['tags'][0]['name'], 'фурина')

    def test_unowned_birthdays_are_included_and_filtered_by_game(self):
        events = self.client.get(
            '/api/v1/calendar/events?date_from=2026-11-23&date_to=2026-11-23'
            '&type=character_birthday&game=genshin'
        )
        self.assertEqual(events.status_code, 200, events.text)
        rizly = next(item for item in events.json() if item['characterSlug'] == 'wriothesley')
        self.assertEqual(rizly['gameCode'], 'genshin')
        self.assertEqual(rizly['start'], '2026-11-23')
        self.assertEqual(rizly['href'], '/characters/wriothesley')

        hsr = self.client.get(
            '/api/v1/calendar/events?date_from=2026-11-23&date_to=2026-11-23'
            '&type=character_birthday&game=hsr'
        )
        self.assertFalse(any(item['characterSlug'] == 'wriothesley' for item in hsr.json()))

    def test_curated_game_and_community_links(self):
        from services.character_catalog import get_catalog_character, list_unlinked_player_characters
        from services.tierlist_catalog import get_tierlist_character

        expected = {
            'Фанет': ('fanet', 'genshin', 'npc'),
            'Гуй Чжун': ('gui-zhong', 'genshin', 'npc'),
            'Киана Каслана': ('kiana-kaslana', 'hi3', 'playable'),
            'Сенти': ('senti', 'hi3', 'playable'),
            'Шерстяка': ('sherstyaka', 'hsr', 'npc'),
        }
        for name, (catalog_id, game, availability) in expected.items():
            character = queries.create_character_row(self.user['id'], name, None, None, None, False)
            self.assertEqual(character['catalog_id'], catalog_id)
            self.assertEqual(get_catalog_character(catalog_id)['game_code'], game)
            self.assertEqual(get_tierlist_character(catalog_id)['availability'], availability)

        for name, catalog_id in [('Себастьян', 'community-sebastian'), ('Сэнсома Томура', 'community-sensoma-tomura')]:
            character = queries.create_character_row(self.user['id'], name, None, None, None, False)
            self.assertEqual(character['catalog_id'], catalog_id)
            self.assertEqual(get_catalog_character(catalog_id)['kind'], 'community')
        self.assertEqual(list_unlinked_player_characters(), [])

    def test_custom_role_is_community_and_not_a_tierlist_character(self):
        from services.tierlist_catalog import list_tierlist_characters

        character = queries.create_character_row(
            self.user['id'], 'Совершенно новая роль', date(2000, 1, 2), None, None, True,
        )
        self.assertTrue(character['catalog_id'].startswith('community-'))
        self.assertFalse(any(item['id'] == character['catalog_id'] for item in list_tierlist_characters()))

        events = self.client.get(
            '/api/v1/calendar/events?date_from=2026-01-02&date_to=2026-01-02&type=character_birthday'
        )
        custom = next(item for item in events.json() if item['characterSlug'] == character['catalog_id'])
        self.assertEqual(custom['title'], 'Совершенно новая роль')
        self.assertEqual(custom['href'], f'/character-cards/{character["id"]}')


if __name__ == '__main__':
    unittest.main()
