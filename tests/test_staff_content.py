import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries

PASSWORD = 'staff-content-password'


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class StaffContentIntegrationTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from database.staff_auth import create_staff_account
        from web.app import create_app

        self.account = create_staff_account('content_staff', 'Staff Content', 'CONTENT', PASSWORD)
        self.client = TestClient(create_app(), base_url='http://localhost')
        self.session = self.login()

    def tearDown(self):
        self.client.close()

    def login(self):
        preauth = self.client.post('/api/staff/auth/preauth')
        response = self.client.post('/api/staff/auth/login', json={
            'preauth_token': preauth.json()['preauthToken'],
            'login': 'content_staff', 'password': PASSWORD,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return self.client.get('/api/staff/auth/session').json()

    def test_content_role_crud_news_with_cover_and_staff_audit(self):
        image = Path('web/static/tierlists/characters/furina.webp').read_bytes()
        response = self.client.post('/api/staff/news', data={
            'title': 'Черновик staff', 'summary': 'Краткое описание',
            'content': '## Новый раздел\nТекст новости', 'tags': 'обновление, staff',
            'cover_alt': 'Обложка', 'is_published': 'false',
        }, files={'photo': ('cover.webp', image, 'image/webp')}, headers={
            'X-CSRF-Token': self.session['csrfToken'],
        })
        self.assertEqual(response.status_code, 201, response.text)
        created = response.json()
        self.assertFalse(created['isPublished'])
        self.assertTrue(created['coverImage'].startswith('http://testserver/media/news/'))
        self.assertNotIn('tg_id', response.text)

        from database.news import get_admin_news
        stored = get_admin_news(created['id'])
        self.assertEqual(stored['staff_account_id'], self.account['id'])
        self.assertIsNone(stored['created_by'])
        audit = queries.db('SELECT * FROM staff_audit_log WHERE entity_id = %s', (str(created['id']),)).one()
        self.assertEqual(audit['account_id'], self.account['id'])
        self.assertEqual(audit['action'], 'create')

        updated = self.client.patch(f'/api/staff/news/{created["id"]}', data={
            'title': 'Опубликовано staff', 'summary': 'Теперь публично',
            'content': '**Опубликовано**', 'tags': 'обновление',
            'is_published': 'true', 'remove_cover': 'true',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertTrue(updated.json()['isPublished'])
        self.assertIsNone(updated.json()['coverImage'])
        self.assertIn('Опубликовано staff', self.client.get('/news').text)
        self.assertIn('Staff Content', self.client.get('/news').text)
        self.assertIn('<b>Опубликовано</b>', self.client.get(f'/news/{created["id"]}').text)

        deleted = self.client.delete(
            f'/api/staff/news/{created["id"]}', headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.client.get(f'/news/{created["id"]}').status_code, 404)

    def test_news_requires_csrf_and_validates_fields(self):
        forbidden = self.client.post('/api/staff/news', data={
            'title': 'Новость', 'summary': 'Описание', 'content': 'Текст',
        })
        self.assertEqual(forbidden.status_code, 403)
        invalid = self.client.post('/api/staff/news', data={
            'title': '', 'summary': 'Описание', 'content': 'Текст',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(invalid.status_code, 400)

    def test_content_role_can_sync_hoyoverse(self):
        with patch(
            'web.routes.staff_news_api.sync_hoyoverse_news',
            new=AsyncMock(return_value={'created': 2, 'updated': 1}),
        ) as sync:
            response = self.client.post(
                '/api/staff/news/sync', headers={'X-CSRF-Token': self.session['csrfToken']},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'created': 2, 'updated': 1})
        sync.assert_awaited_once()

    def test_media_visibility_filters_and_staff_audit(self):
        user = queries.ensure_user(100, 'player')
        tag = queries.create_tag('adventure')
        queries.log_tag_usage(
            tag['id'], 10, user['tg_id'], 'photo', chat_id=200,
            media_file_id='photo-one', media_file_unique_id='unique-one', caption='Первое фото #adventure',
        )
        first = queries.db("SELECT id FROM tag_usage WHERE media_file_id = 'photo-one'").one()
        queries.log_tag_usage(
            tag['id'], 11, user['tg_id'], 'video_link', chat_id=200,
            media_url='https://youtu.be/example', caption='Видео #adventure',
        )
        response = self.client.get('/api/staff/media')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['total'], 2)
        self.assertEqual(response.headers['cache-control'], 'no-store')

        hidden = self.client.patch(f'/api/staff/media/{first["id"]}/visibility', json={
            'is_public': False,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(hidden.status_code, 200, hidden.text)
        self.assertFalse(hidden.json()['isPublic'])
        filtered = self.client.get('/api/staff/media?visibility=hidden&kind=photo')
        self.assertEqual(filtered.json()['total'], 1)
        self.assertEqual(filtered.json()['items'][0]['id'], first['id'])
        self.assertNotIn('Первое фото', self.client.get('/media').text)
        audit = queries.db(
            "SELECT * FROM staff_audit_log WHERE entity_type = 'tag_usage' AND entity_id = %s",
            (str(first['id']),),
        ).one()
        self.assertEqual(audit['account_id'], self.account['id'])
        self.assertEqual(audit['action'], 'hide')

        shown = self.client.patch(f'/api/staff/media/{first["id"]}/visibility', json={
            'is_public': True,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(shown.status_code, 200)
        self.assertIn('Первое фото', self.client.get('/media').text)


if __name__ == '__main__':
    unittest.main()
