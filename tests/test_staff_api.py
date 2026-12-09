import unittest

from fastapi.testclient import TestClient

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries

PASSWORD = 'staff-test-password'


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class StaffApiIntegrationTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from database.staff_auth import create_staff_account
        from web.app import create_app

        self.owner = create_staff_account('owner_local', 'Owner', 'OWNER', PASSWORD)
        self.admin = create_staff_account('admin_local', 'Admin', 'ADMIN', PASSWORD)
        self.content = create_staff_account('content_local', 'Content', 'CONTENT', PASSWORD)
        self.client = TestClient(create_app(), base_url='http://localhost')

    def tearDown(self):
        self.client.close()

    def login(self, login='owner_local', password=PASSWORD, client=None):
        client = client or self.client
        client.cookies.clear()
        preauth = client.post('/api/staff/auth/preauth')
        response = client.post('/api/staff/auth/login', json={
            'preauth_token': preauth.json()['preauthToken'],
            'next': '/accounts?filter=active', 'login': login, 'password': password,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['redirect'], '/accounts?filter=active')
        session = client.get('/api/staff/auth/session')
        self.assertEqual(session.headers['cache-control'], 'no-store')
        return session.json()

    def test_dashboard_uses_real_metrics_and_allows_every_staff_role(self):
        tag = queries.create_tag('adventure')
        queries.log_tag_usage(
            tag['id'], 10, 100, 'photo', chat_id=200,
            media_file_id='photo-file', media_file_unique_id='photo-unique', caption='#adventure',
        )
        session = self.login('content_local')
        self.assertEqual(session['account']['role'], 'CONTENT')
        self.assertNotIn('accounts:manage', session['permissions'])
        response = self.client.get('/api/staff/dashboard')
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload['overview']['tags'], 1)
        self.assertEqual(payload['overview']['media'], 1)
        self.assertEqual(payload['popularTags'], [{'id': tag['id'], 'name': 'adventure', 'count': 1}])
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertNotIn('tg_id', response.text)

        self.client.cookies.clear()
        self.assertEqual(self.client.get('/api/staff/dashboard').status_code, 401)
        self.assertEqual(
            self.client.get('/api/staff/dashboard', headers={'Host': 'murrlestia.ru'}).status_code,
            404,
        )

    def test_legacy_user_session_does_not_authenticate_staff(self):
        from web.auth import SESSION_COOKIE, create_admin_session

        queries.ensure_user(100, 'legacy_admin')
        queries.add_admin(100)
        token, _ = create_admin_session(100, auth_method='password')
        self.client.cookies.clear()
        self.client.cookies.set(SESSION_COOKIE, token)
        self.assertEqual(self.client.get('/api/staff/dashboard').status_code, 401)
        self.assertEqual(self.client.get('/api/auth/telegram?staff=1').status_code, 404)

    def test_owner_can_create_update_and_delete_work_account(self):
        session = self.login()
        csrf = session['csrfToken']
        created = self.client.post('/api/staff/accounts', json={
            'login': 'editor_local', 'display_name': 'Editor', 'role': 'CONTENT',
            'password': 'editor-test-password',
        }, headers={'X-CSRF-Token': csrf})
        self.assertEqual(created.status_code, 201, created.text)
        account = created.json()
        self.assertNotIn('password_hash', account)
        self.assertNotIn('tg_id', account)

        updated = self.client.patch(f'/api/staff/accounts/{account["id"]}', json={
            'login': 'editor_local', 'display_name': 'Editor Admin', 'role': 'ADMIN',
            'is_active': True, 'password': '',
        }, headers={'X-CSRF-Token': csrf})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()['role'], 'ADMIN')
        self.assertEqual(updated.json()['displayName'], 'Editor Admin')

        target_client = TestClient(self.client.app, base_url='http://localhost')
        self.addCleanup(target_client.close)
        target_session = self.login('editor_local', password='editor-test-password', client=target_client)
        game = target_client.post('/api/staff/games', json={'name': 'Audit Target Game'}, headers={
            'X-CSRF-Token': target_session['csrfToken'],
        })
        self.assertEqual(game.status_code, 201, game.text)

        deleted = self.client.delete(
            f'/api/staff/accounts/{account["id"]}', headers={'X-CSRF-Token': csrf},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        preauth = self.client.post('/api/staff/auth/preauth')
        rejected = self.client.post('/api/staff/auth/login', json={
            'preauth_token': preauth.json()['preauthToken'],
            'login': 'editor_local', 'password': 'editor-test-password',
        })
        self.assertEqual(rejected.status_code, 401)

        audit = self.client.get('/api/staff/audit?entity_type=staff_account')
        self.assertEqual(audit.status_code, 200, audit.text)
        self.assertEqual([item['action'] for item in audit.json()['items']], ['delete', 'update', 'create'])
        self.assertNotIn('editor-test-password', audit.text)
        self.assertNotIn('password_hash', audit.text)
        deleted_author = self.client.get(f'/api/staff/audit?account_id={account["id"]}')
        self.assertEqual(deleted_author.status_code, 200, deleted_author.text)
        self.assertEqual(deleted_author.json()['total'], 1)
        entry = deleted_author.json()['items'][0]
        self.assertEqual(entry['entityType'], 'game')
        self.assertEqual(entry['accountName'], 'Editor Admin')
        self.assertEqual(entry['accountLogin'], 'editor_local')
        self.assertTrue(any(
            str(option['id']) == account['id'] for option in deleted_author.json()['filters']['accounts']
        ))
        dashboard = self.client.get('/api/staff/dashboard')
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        latest = dashboard.json()['audit'][0]
        self.assertEqual(latest['entityType'], 'staff_account')
        self.assertEqual(latest['action'], 'delete')
        self.assertEqual(latest['admin'], 'Owner')

    def test_admin_and_content_cannot_manage_accounts(self):
        for login in ('admin_local', 'content_local'):
            with self.subTest(login=login):
                self.login(login)
                self.assertEqual(self.client.get('/api/staff/accounts').status_code, 403)
        self.login()
        response = self.client.get('/api/staff/accounts')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(len(response.json()), 3)

    def test_owner_cannot_delete_self_or_last_owner(self):
        session = self.login()
        response = self.client.delete(
            f'/api/staff/accounts/{self.owner["id"]}',
            headers={'X-CSRF-Token': session['csrfToken']},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('Нельзя удалить свой аккаунт', response.json()['detail'])

    def test_role_change_revokes_target_sessions(self):
        target_client = TestClient(self.client.app, base_url='http://localhost')
        self.addCleanup(target_client.close)
        self.login('content_local', client=target_client)
        owner_session = self.login()
        response = self.client.patch(f'/api/staff/accounts/{self.content["id"]}', json={
            'login': 'content_local', 'display_name': 'Content Admin', 'role': 'ADMIN',
            'is_active': True, 'password': '',
        }, headers={'X-CSRF-Token': owner_session['csrfToken']})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(target_client.get('/api/staff/auth/session').json()['authenticated'], False)
        session = self.login('content_local', client=target_client)
        self.assertEqual(session['account']['role'], 'ADMIN')
        self.assertIn('panel:manage', session['permissions'])
        self.assertNotIn('accounts:manage', session['permissions'])

    def test_inactive_account_cannot_login(self):
        session = self.login()
        response = self.client.patch(f'/api/staff/accounts/{self.content["id"]}', json={
            'login': 'content_local', 'display_name': 'Content', 'role': 'CONTENT',
            'is_active': False, 'password': '',
        }, headers={'X-CSRF-Token': session['csrfToken']})
        self.assertEqual(response.status_code, 200)
        preauth = self.client.post('/api/staff/auth/preauth')
        rejected = self.client.post('/api/staff/auth/login', json={
            'preauth_token': preauth.json()['preauthToken'],
            'login': 'content_local', 'password': PASSWORD,
        })
        self.assertEqual(rejected.status_code, 401)

    def test_password_change_requires_csrf_and_current_password(self):
        session = self.login('content_local')
        csrf = session['csrfToken']
        forbidden = self.client.post('/api/staff/auth/password', json={
            'current_password': PASSWORD, 'new_password': 'new-staff-password',
            'confirm_password': 'new-staff-password',
        })
        self.assertEqual(forbidden.status_code, 403)
        changed = self.client.post('/api/staff/auth/password', json={
            'current_password': PASSWORD, 'new_password': 'new-staff-password',
            'confirm_password': 'new-staff-password',
        }, headers={'X-CSRF-Token': csrf})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.login('content_local', 'new-staff-password')

    def test_public_openapi_excludes_staff(self):
        self.login()
        schema = self.client.get('/api/v1/openapi.json').json()
        self.assertFalse(any(path.startswith('/api/staff') for path in schema['paths']))


if __name__ == '__main__':
    unittest.main()
