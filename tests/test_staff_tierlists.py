import json
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries

PASSWORD = 'staff-tierlist-password'


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class StaffTierlistsIntegrationTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from database.staff_auth import create_staff_account
        from web.app import create_app

        self.account = create_staff_account('tierlist_staff', 'Tierlist Staff', 'CONTENT', PASSWORD)
        queries.db("INSERT INTO games (code, name) VALUES ('genshin', 'Genshin Impact')").close()
        self.client = TestClient(create_app(), base_url='http://localhost')
        preauth = self.client.post('/api/staff/auth/preauth')
        response = self.client.post('/api/staff/auth/login', json={
            'preauth_token': preauth.json()['preauthToken'],
            'login': 'tierlist_staff', 'password': PASSWORD,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.session = self.client.get('/api/staff/auth/session').json()

    def tearDown(self):
        self.client.close()

    def character_payload(self, image='/static/tierlists/characters/furina.webp'):
        return {
            'id': 'staff_test_character', 'name': 'Staff Test', 'game': 'genshin',
            'region': {'id': 'unknown', 'name': 'Неизвестно'},
            'element': {'id': 'unknown', 'name': 'Неизвестно'},
            'gender': {'id': 'unknown', 'name': 'Неизвестно'},
            'rarity': 5, 'release': None, 'image': image,
            'availability': 'npc', 'affiliations': [],
        }

    def test_catalog_upload_json_conflicts_and_delete(self):
        image = Path('web/static/tierlists/characters/furina.webp').read_bytes()
        response = self.client.post('/api/staff/tierlist-catalog', data={
            'character_json': json.dumps(self.character_payload()),
        }, files={'photo': ('character.webp', image, 'image/webp')}, headers={
            'X-CSRF-Token': self.session['csrfToken'],
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.assertTrue(response.json()['image'].startswith('http://testserver/media/tierlists/'))
        stored = queries.db("SELECT * FROM character_catalog WHERE id = 'staff_test_character'").one()
        self.assertEqual(stored['staff_account_id'], self.account['id'])
        self.assertIsNone(stored['updated_by'])

        detail = self.client.get('/api/staff/tierlist-catalog/staff_test_character')
        version = detail.json()['version']
        payload = self.character_payload(detail.json()['character']['image'].replace('http://testserver', ''))
        payload['name'] = 'Staff Updated'
        updated = self.client.patch('/api/staff/tierlist-catalog/staff_test_character', data={
            'character_json': json.dumps(payload), 'version': version,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()['name'], 'Staff Updated')

        catalog_json = self.client.get('/api/staff/tierlist-catalog/json').json()
        characters = json.loads(catalog_json['json'])
        next(character for character in characters if character['id'] == 'staff_test_character')['name'] = 'Bulk Staff'
        bulk = self.client.put('/api/staff/tierlist-catalog/json', json={
            'characters_json': json.dumps(characters), 'version': catalog_json['version'],
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(bulk.status_code, 200, bulk.text)
        stale = self.client.put('/api/staff/tierlist-catalog/json', json={
            'characters_json': json.dumps(characters), 'version': catalog_json['version'],
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(stale.status_code, 409)

        deleted = self.client.delete(
            '/api/staff/tierlist-catalog/staff_test_character',
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.client.get('/api/staff/tierlist-catalog/staff_test_character').status_code, 404)
        audit = queries.db(
            "SELECT COUNT(*) AS count FROM staff_audit_log WHERE entity_type = 'tierlist_catalog' AND account_id = %s",
            (self.account['id'],),
        ).one()
        self.assertGreaterEqual(audit['count'], 4)

    def test_content_moderates_foreign_tierlist_without_owner_session(self):
        from database.tierlists import create_tier_list

        user = queries.ensure_user(100, 'player')
        tier_list = create_tier_list(user['id'], 'Player List', ['genshin'])
        character_id = tier_list['entries'][0]['character_id']
        listed = self.client.get('/api/staff/tierlists')
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()[0]['owner']['tag'], 'player')

        response = self.client.patch(f'/api/staff/tierlists/{tier_list["id"]}', json={
            'title': 'Moderated List', 'games': ['genshin'],
            'entries': [{'character_id': character_id, 'tier': 'S'}],
            'tier_descriptions': {'S': 'Лучшие'}, 'author_note': 'Проверено staff',
            'version': tier_list['lock_version'],
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['title'], 'Moderated List')
        self.assertEqual(response.json()['owner']['id'], str(user['id']))
        self.assertEqual(response.json()['tierDescriptions']['S'], 'Лучшие')
        audit = queries.db(
            "SELECT * FROM staff_audit_log WHERE entity_type = 'tier_list' AND entity_id = %s",
            (str(tier_list['id']),),
        ).one()
        self.assertEqual(audit['account_id'], self.account['id'])

        stale = self.client.patch(f'/api/staff/tierlists/{tier_list["id"]}', json={
            'title': 'Stale', 'games': ['genshin'], 'entries': [],
            'tier_descriptions': {}, 'version': tier_list['lock_version'],
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(stale.status_code, 409)
        deleted = self.client.delete(
            f'/api/staff/tierlists/{tier_list["id"]}', headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.client.get(f'/tierlists/{tier_list["id"]}').status_code, 404)

    def test_tierlist_mutations_require_csrf(self):
        response = self.client.post('/api/staff/tierlist-catalog', data={
            'character_json': json.dumps(self.character_payload()),
        })
        self.assertEqual(response.status_code, 403)


if __name__ == '__main__':
    unittest.main()
