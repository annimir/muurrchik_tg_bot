import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries

PASSWORD = 'staff-operations-password'


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class StaffOperationsIntegrationTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from database.staff_auth import create_staff_account
        from web.app import create_app

        self.account = create_staff_account('operations_admin', 'Operations Admin', 'ADMIN', PASSWORD)
        self.content = create_staff_account('operations_content', 'Operations Content', 'CONTENT', PASSWORD)
        queries.db("INSERT INTO games (code, name) VALUES ('genshin', 'Genshin Impact')").close()
        self.client = TestClient(create_app(), base_url='http://localhost')
        self.session = self.login(self.client, 'operations_admin')

    def tearDown(self):
        self.client.close()

    def login(self, client, login):
        preauth = client.post('/api/staff/auth/preauth')
        response = client.post('/api/staff/auth/login', json={
            'preauth_token': preauth.json()['preauthToken'],
            'login': login, 'password': PASSWORD,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return client.get('/api/staff/auth/session').json()

    def payload(self, **changes):
        payload = {
            'title': 'Стрим версии', 'description': 'Новости разработчиков',
            'gameCode': 'genshin', 'startDate': '2026-12-18', 'endDate': '2026-12-18',
            'url': 'https://example.com/stream',
        }
        payload.update(changes)
        return payload

    def test_stream_crud_public_calendar_and_independent_audit(self):
        created = self.client.post(
            '/api/staff/calendar/streams', json=self.payload(),
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(created.status_code, 201, created.text)
        stream_id = created.json()['id']
        stored = queries.db('SELECT * FROM calendar_event WHERE id = %s', (stream_id,)).one()
        self.assertIsNone(stored['created_by'])
        self.assertEqual(stored['staff_account_id'], self.account['id'])

        updated = self.client.patch(
            f'/api/staff/calendar/streams/{stream_id}', json=self.payload(title='Обновлённый стрим'),
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        public = self.client.get(
            '/api/v1/calendar/events?type=stream&date_from=2026-12-01&date_to=2026-12-31'
        )
        self.assertEqual(public.status_code, 200, public.text)
        self.assertEqual(public.json()[0]['title'], 'Обновлённый стрим')
        audit = queries.db(
            "SELECT COUNT(*) AS count FROM staff_audit_log WHERE account_id = %s AND entity_type = 'calendar_event'",
            (self.account['id'],),
        ).one()
        self.assertEqual(audit['count'], 2)
        self.assertEqual(queries.db('SELECT COUNT(*) AS count FROM admin_audit_log').one()['count'], 0)

        deleted = self.client.delete(
            f'/api/staff/calendar/streams/{stream_id}',
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.client.get('/api/staff/calendar/streams').json()['streams'], [])

    def test_players_characters_positions_and_photos(self):
        user = queries.ensure_user(101, 'player_one')
        other = queries.ensure_user(102, 'player_two')
        queries.db(
            '''
            INSERT INTO character_catalog (id, game_code, name, image, data, position)
            VALUES ('test-role', 'genshin', 'Тестовый канон', '/static/api-media-link.svg', '{}', 0)
            '''
        ).close()
        listed = self.client.get('/api/staff/players')
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(len(listed.json()['players']), 2)
        detail = self.client.get(f'/api/staff/players/{user["id"]}')
        version = detail.json()['player']['version']
        updated = self.client.patch(f'/api/staff/players/{user["id"]}', json={
            'bio': 'Публичная биография', 'birthday': '24.05', 'chatPosition': 'Хранитель',
            'gameCodes': ['genshin'], 'version': version,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()['player']['birthday'], '24.05')
        stale = self.client.patch(f'/api/staff/players/{user["id"]}', json={
            'bio': '', 'birthday': '', 'chatPosition': '', 'gameCodes': [], 'version': version,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(stale.status_code, 409)
        title = self.client.post(
            f'/api/staff/players/{user["id"]}/titles', json={'name': 'Архивариус'},
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(title.status_code, 201, title.text)

        position = self.client.post(
            '/api/staff/positions', json={'name': 'Хранитель роли'},
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(position.status_code, 201, position.text)
        position_id = position.json()['id']
        renamed = self.client.patch(
            f'/api/staff/positions/{position_id}', json={'name': 'Куратор роли'},
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(renamed.status_code, 200, renamed.text)
        options = self.client.get('/api/staff/characters')
        self.assertEqual(options.status_code, 200, options.text)
        catalog_id = options.json()['catalog'][0]['id']
        image = Path('web/static/tierlists/characters/furina.webp').read_bytes()
        created = self.client.post('/api/staff/characters', data={
            'owner_user_id': str(user['id']), 'name': 'Тестовая роль', 'catalog_id': catalog_id,
            'description': 'История роли', 'position_id': str(position_id),
            'wiki_url': 'https://example.com/wiki', 'is_primary': 'true',
        }, files={'photo': ('role.webp', image, 'image/webp')}, headers={
            'X-CSRF-Token': self.session['csrfToken'],
        })
        self.assertEqual(created.status_code, 201, created.text)
        character = created.json()['character']
        self.assertTrue(character['photo'])
        self.assertEqual(character['positionId'], position_id)
        player_with_card = self.client.get(f'/api/staff/players/{user["id"]}')
        self.assertEqual(player_with_card.status_code, 200, player_with_card.text)
        self.assertEqual(player_with_card.json()['characters'][0]['owner']['id'], user['id'])
        self.assertEqual(player_with_card.json()['characters'][0]['owner']['tag'], user['tag'])
        changed = self.client.patch(f'/api/staff/characters/{character["id"]}', data={
            'name': 'Обновлённая роль', 'catalog_id': catalog_id, 'description': 'Новая история',
            'wiki_url': '', 'position_id': '', 'version': str(character['version']),
            'photo_position_x': '35', 'photo_position_y': '65', 'remove_photo': 'false',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(changed.status_code, 200, changed.text)
        assigned = self.client.patch(f'/api/staff/characters/{character["id"]}/assign', json={
            'ownerUserId': other['id'], 'isPrimary': True,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(assigned.status_code, 200, assigned.text)
        self.assertEqual(assigned.json()['character']['ownerUserId'], other['id'])

        deleted_title = self.client.delete(
            f'/api/staff/players/{user["id"]}/titles/{title.json()["id"]}',
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted_title.status_code, 200, deleted_title.text)
        deleted = self.client.delete(
            f'/api/staff/characters/{character["id"]}',
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        deleted_position = self.client.delete(
            f'/api/staff/positions/{position_id}', headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted_position.status_code, 200, deleted_position.text)
        entities = queries.db(
            'SELECT DISTINCT entity_type FROM staff_audit_log WHERE account_id = %s',
            (self.account['id'],),
        ).all()
        self.assertTrue({'user', 'user_title', 'position', 'character'} <= {row['entity_type'] for row in entities})
        self.assertEqual(queries.db('SELECT COUNT(*) AS count FROM admin_audit_log').one()['count'], 0)

    def test_tags_aliases_and_affiliations(self):
        user = queries.ensure_user(103, 'tag_player')
        queries.db(
            '''
            INSERT INTO character_catalog (id, game_code, name, image, data, position)
            VALUES ('tag-role', 'genshin', 'Тестовый канон', '/static/api-media-link.svg', '{}', 0)
            '''
        ).close()
        character = queries.db(
            '''
            INSERT INTO character (owner_user_id, name, catalog_id)
            VALUES (%s, 'тестроль', 'tag-role') RETURNING id
            ''', (user['id'],),
        ).one()
        tag = queries.db(
            "INSERT INTO tag (name, created_by, status) VALUES ('основной', 103, 'ACTIVE') RETURNING id"
        ).one()
        listed = self.client.get('/api/staff/tags')
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()['tags'][0]['name'], 'основной')
        alias = self.client.post('/api/staff/tags/aliases', json={
            'tagId': tag['id'], 'alias': 'архонт',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(alias.status_code, 201, alias.text)
        linked = self.client.post('/api/staff/tags/characters', json={
            'tagId': tag['id'], 'characterId': character['id'],
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(linked.status_code, 201, linked.text)
        status = self.client.patch(f'/api/staff/tags/{tag["id"]}/status', json={
            'status': 'BLOCKED',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(status.status_code, 200, status.text)
        self.assertEqual(status.json()['tag']['status'], 'BLOCKED')

        parent = self.client.post('/api/staff/affiliations', json={
            'name': 'Фатуи', 'parentId': None,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(parent.status_code, 201, parent.text)
        child = self.client.post('/api/staff/affiliations', json={
            'name': 'Дом очага', 'parentId': parent.json()['id'],
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(child.status_code, 201, child.text)
        renamed = self.client.patch(f'/api/staff/affiliations/{child.json()["id"]}', json={
            'name': 'Дом очага обновлённый', 'parentId': parent.json()['id'],
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        assigned = self.client.post('/api/staff/affiliations/characters', json={
            'characterId': character['id'], 'affiliationId': child.json()['id'],
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(assigned.status_code, 201, assigned.text)
        affiliations = self.client.get('/api/staff/affiliations')
        self.assertEqual(affiliations.status_code, 200, affiliations.text)
        self.assertEqual(len(affiliations.json()['characters'][0]['memberships']), 1)
        unassigned = self.client.delete(
            f'/api/staff/affiliations/characters/{character["id"]}/{child.json()["id"]}',
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(unassigned.status_code, 200, unassigned.text)
        self.assertEqual(self.client.delete(
            f'/api/staff/tags/aliases/{alias.json()["id"]}',
            headers={'X-CSRF-Token': self.session['csrfToken']},
        ).status_code, 200)
        self.assertEqual(self.client.delete(
            f'/api/staff/affiliations/{child.json()["id"]}',
            headers={'X-CSRF-Token': self.session['csrfToken']},
        ).status_code, 200)
        self.assertEqual(self.client.delete(
            f'/api/staff/tags/{tag["id"]}', headers={'X-CSRF-Token': self.session['csrfToken']},
        ).status_code, 200)
        entities = queries.db(
            'SELECT DISTINCT entity_type FROM staff_audit_log WHERE account_id = %s',
            (self.account['id'],),
        ).all()
        self.assertTrue(
            {'tag', 'tag_alias', 'affiliation', 'character_affiliation'}
            <= {row['entity_type'] for row in entities}
        )
        self.assertEqual(queries.db('SELECT COUNT(*) AS count FROM admin_audit_log').one()['count'], 0)

    def test_assistance_modes_helpers_and_requests(self):
        requester = queries.ensure_user(104, 'requester')
        helper = queries.ensure_user(105, 'helper')
        created = self.client.post('/api/staff/assistance/modes', json={
            'gameCode': 'genshin', 'name': 'Боссы',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(created.status_code, 201, created.text)
        mode_id = created.json()['id']
        queries.db('INSERT INTO helper_profiles (user_id, dm_available) VALUES (%s, TRUE)', (helper['id'],)).close()
        help_request = queries.db(
            '''
            INSERT INTO help_requests (requester_user_id, mode_id, chat_id)
            VALUES (%s, %s, 100500) RETURNING id
            ''', (requester['id'], mode_id),
        ).one()
        listed = self.client.get('/api/staff/assistance')
        self.assertEqual(listed.status_code, 200, listed.text)
        payload = listed.json()
        self.assertEqual(payload['requests'][0]['id'], help_request['id'])
        self.assertNotIn('requester_tg_id', payload['requests'][0])
        self.assertNotIn('tg_id', payload['helpers'][0])
        hidden = self.client.patch(f'/api/staff/assistance/modes/{mode_id}/active', json={
            'active': False,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(hidden.status_code, 200, hidden.text)
        disabled = self.client.patch(f'/api/staff/assistance/helpers/{helper["id"]}/active', json={
            'active': False,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(disabled.status_code, 200, disabled.text)
        cancelled = self.client.post(
            f'/api/staff/assistance/requests/{help_request["id"]}/cancel', json={},
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        stored = queries.db('SELECT status FROM help_requests WHERE id = %s', (help_request['id'],)).one()
        self.assertEqual(stored['status'], 'CANCELLED')
        entities = queries.db(
            'SELECT DISTINCT entity_type FROM staff_audit_log WHERE account_id = %s',
            (self.account['id'],),
        ).all()
        self.assertEqual({'game_mode', 'helper', 'help_request'}, {row['entity_type'] for row in entities})
        self.assertEqual(queries.db('SELECT COUNT(*) AS count FROM admin_audit_log').one()['count'], 0)

    def test_wishes_management_rewards_winners_and_restart(self):
        overview = self.client.get('/api/staff/wishes')
        self.assertEqual(overview.status_code, 200, overview.text)
        event_id = overview.json()['event']['id']
        changed = self.client.patch('/api/staff/wishes/event/allowance', json={
            'allowance': 320,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()['event']['pullAllowance'], 320)
        rule = overview.json()['rewardRules'][0]
        levels = [
            {'level': 1, 'threshold': 1, 'reward': 10},
            {'level': 2, 'threshold': 2, 'reward': 20},
            {'level': 3, 'threshold': 3, 'reward': 30},
        ]
        reward = self.client.patch(f'/api/staff/wishes/rewards/{rule["code"]}', json={
            'dailyLimit': None, 'monthlyLimit': None, 'isActive': True, 'levels': levels,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(reward.status_code, 200, reward.text)
        self.assertEqual(reward.json()['levels'][2]['reward'], 30)
        banner = self.client.post('/api/staff/wishes/banners', json={
            'name': 'Staff Banner',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(banner.status_code, 201, banner.text)
        toggled = self.client.patch(f'/api/staff/wishes/banners/{banner.json()["id"]}/active', json={
            'active': False,
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(toggled.status_code, 200, toggled.text)
        item = self.client.post('/api/staff/wishes/items', json={
            'bannerId': banner.json()['id'], 'name': 'Staff Test Item', 'displayName': 'Предмет',
            'rarity': 5, 'itemType': 'character', 'featured': True, 'imageUrl': '',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(item.status_code, 201, item.text)
        selected = self.client.get(f'/api/staff/wishes?banner={banner.json()["id"]}')
        self.assertEqual(selected.json()['items'][0]['name'], 'Staff Test Item')
        user = queries.ensure_user(106, 'wish_player')
        queries.db(
            'INSERT INTO wish_participants (event_id, user_id, remaining) VALUES (%s, %s, 0)',
            (event_id, user['id']),
        ).close()
        winners = self.client.post(
            '/api/staff/wishes/event/winners', json={}, headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(winners.status_code, 200, winners.text)
        self.assertEqual(len(winners.json()), 2)
        deleted = self.client.delete(
            f'/api/staff/wishes/items/{item.json()["id"]}',
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        restarted = self.client.post(
            '/api/staff/wishes/event/restart', json={}, headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(restarted.status_code, 200, restarted.text)
        new_id = restarted.json()['id']
        self.assertNotEqual(new_id, event_id)
        stored = queries.db('SELECT * FROM wish_events WHERE id = %s', (new_id,)).one()
        self.assertIsNone(stored['created_by'])
        self.assertEqual(stored['staff_account_id'], self.account['id'])
        entities = queries.db(
            'SELECT DISTINCT entity_type FROM staff_audit_log WHERE account_id = %s',
            (self.account['id'],),
        ).all()
        self.assertTrue(
            {'wish_event', 'wish_reward_rule', 'wish_banner', 'wish_item'}
            <= {row['entity_type'] for row in entities}
        )
        self.assertEqual(queries.db('SELECT COUNT(*) AS count FROM admin_audit_log').one()['count'], 0)

    def test_compact_game_settings(self):
        created = self.client.post('/api/staff/games', json={
            'name': 'Another Game',
        }, headers={'X-CSRF-Token': self.session['csrfToken']})
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()['code'], 'another_game')
        listed = self.client.get('/api/staff/games')
        self.assertEqual(listed.status_code, 200, listed.text)
        game = next(row for row in listed.json()['games'] if row['code'] == 'another_game')
        self.assertEqual(game['userCount'], 0)
        self.assertFalse(listed.json()['automaticCalendarGames'].count('another_game'))
        deleted = self.client.delete(
            '/api/staff/games/another_game', headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        audit = queries.db(
            "SELECT COUNT(*) AS count FROM staff_audit_log WHERE entity_type = 'game' AND account_id = %s",
            (self.account['id'],),
        ).one()
        self.assertEqual(audit['count'], 2)
        self.assertEqual(queries.db('SELECT COUNT(*) AS count FROM admin_audit_log').one()['count'], 0)

    def test_audit_filters_pagination_and_content_access(self):
        created = self.client.post(
            '/api/staff/games', json={'name': 'Audit Game'},
            headers={'X-CSRF-Token': self.session['csrfToken']},
        )
        self.assertEqual(created.status_code, 201, created.text)
        listed = self.client.get('/api/staff/audit?entity_type=game&page_size=10')
        self.assertEqual(listed.status_code, 200, listed.text)
        payload = listed.json()
        self.assertEqual(payload['total'], 1)
        self.assertEqual(payload['pageSize'], 10)
        self.assertEqual(payload['items'][0]['entityType'], 'game')
        self.assertEqual(payload['items'][0]['accountId'], self.account['id'])
        self.assertIn('create', payload['filters']['actions'])
        self.assertIn('game', payload['filters']['entityTypes'])
        self.assertIn('Cache-Control', listed.headers)
        self.assertEqual(listed.headers['Cache-Control'], 'no-store')
        filtered = self.client.get(
            f'/api/staff/audit?action=create&account_id={self.account["id"]}'
        )
        self.assertEqual(filtered.status_code, 200, filtered.text)
        self.assertEqual(filtered.json()['items'][0]['details']['name'], 'Audit Game')
        self.assertEqual(self.client.get('/api/staff/audit?page=0').status_code, 400)
        content_client = TestClient(self.client.app, base_url='http://localhost')
        try:
            self.login(content_client, 'operations_content')
            self.assertEqual(content_client.get('/api/staff/audit').status_code, 403)
        finally:
            content_client.close()

    def test_stream_management_requires_admin_and_csrf(self):
        content_client = TestClient(self.client.app, base_url='http://localhost')
        try:
            self.login(content_client, 'operations_content')
            self.assertEqual(content_client.get('/api/staff/calendar/streams').status_code, 403)
        finally:
            content_client.close()
        response = self.client.post('/api/staff/calendar/streams', json=self.payload())
        self.assertEqual(response.status_code, 403)


if __name__ == '__main__':
    unittest.main()
