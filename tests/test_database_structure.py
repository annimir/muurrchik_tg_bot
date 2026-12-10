import unittest
from pathlib import Path

import psycopg2
from psycopg2.extensions import make_dsn

from tests.postgres_support import TEST_POSTGRES_DSN


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class DatabaseStructureTests(unittest.TestCase):
    def setUp(self):
        self.connection = self.admin_connection()
        with self.connection.cursor() as cursor:
            cursor.execute('DROP DATABASE IF EXISTS test_empty_structure')
            cursor.execute('CREATE DATABASE test_empty_structure')
        self.connection.close()
        self.connection = psycopg2.connect(make_dsn(TEST_POSTGRES_DSN, dbname='test_empty_structure'))
        self.connection.autocommit = True

    def admin_connection(self):
        connection = psycopg2.connect(TEST_POSTGRES_DSN)
        connection.autocommit = True
        return connection

    def tearDown(self):
        self.connection.close()
        connection = self.admin_connection()
        with connection.cursor() as cursor:
            cursor.execute('DROP DATABASE IF EXISTS test_empty_structure WITH (FORCE)')
        connection.close()

    def test_structure_applies_to_empty_database(self):
        with self.connection.cursor() as cursor:
            cursor.execute(Path('database/database_structure.sql').read_text(encoding='utf-8'))
            cursor.execute(
                '''
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = 'public'
                AND table_name IN ('character_catalog', 'wish_items')
                '''
            )
            self.assertEqual({row[0] for row in cursor.fetchall()}, {'character_catalog', 'wish_items'})

    def test_structure_upgrades_legacy_character_model(self):
        structure = Path('database/database_structure.sql').read_text(encoding='utf-8')
        with self.connection.cursor() as cursor:
            cursor.execute(structure)
            cursor.execute('ALTER TABLE character ADD COLUMN birth_date DATE')
            cursor.execute('ALTER TABLE character ALTER COLUMN catalog_id DROP NOT NULL')
            cursor.execute('ALTER TABLE character_requests ALTER COLUMN catalog_id DROP NOT NULL')
            cursor.execute('ALTER TABLE character_requests DROP CONSTRAINT character_requests_catalog_required_pending')
            cursor.execute('ALTER TABLE tier_list_entry DROP CONSTRAINT fk_tier_list_entry_catalog')
            cursor.execute(
                '''
                ALTER TABLE tier_list_entry ADD CONSTRAINT fk_tier_list_entry_catalog
                FOREIGN KEY (character_id) REFERENCES character_catalog(id) ON DELETE RESTRICT NOT VALID
                '''
            )
            cursor.execute("INSERT INTO games (code, name) VALUES ('genshin', 'Genshin Impact') ON CONFLICT DO NOTHING")
            cursor.execute("INSERT INTO users (tg_id, tag) VALUES (100, 'player') RETURNING id")
            user_id = cursor.fetchone()[0]
            cursor.execute(
                '''
                INSERT INTO character_catalog (id, game_code, name, image, data, position)
                VALUES ('legacy-role', 'genshin', 'Legacy Role', '/static/api-media-link.svg', '{}', 0)
                '''
            )
            cursor.execute(
                '''
                INSERT INTO character (owner_user_id, name, birth_date, catalog_id)
                VALUES (%s, 'Legacy Role', '2000-02-03', 'legacy-role')
                ''',
                (user_id,),
            )
            cursor.execute(
                '''
                INSERT INTO character_requests (request_type, user_id, chat_id, name, birth_date)
                VALUES ('create', %s, 200, 'Legacy Role', '2000-02-03')
                ''',
                (user_id,),
            )
            cursor.execute(
                '''
                INSERT INTO character_requests (request_type, user_id, chat_id, name, status)
                VALUES ('create', %s, 200, 'Deleted Historical Role', 'approved')
                ''',
                (user_id,),
            )
            cursor.execute('INSERT INTO tier_list (user_id, title) VALUES (%s, %s) RETURNING id', (user_id, 'Legacy'))
            tier_list_id = cursor.fetchone()[0]
            cursor.execute(
                '''
                INSERT INTO tier_list_entry (tier_list_id, character_id, tier, position)
                VALUES (%s, 'legacy-role', 'S', 0)
                ''',
                (tier_list_id,),
            )
            cursor.execute('CREATE SCHEMA frontend_public')
            cursor.execute(
                '''
                CREATE VIEW frontend_public.characters AS
                SELECT c.id, c.owner_user_id, c.name, c.birth_date, c.photo_file_id,
                    c.description, c.is_primary, c.position_id, c.wiki_url,
                    c.photo_position_x, c.photo_position_y
                FROM character c JOIN users u ON u.id = c.owner_user_id WHERE u.left_at IS NULL
                '''
            )

            cursor.execute(structure)

            cursor.execute("SELECT birth_month, birth_day FROM character_catalog WHERE id = 'legacy-role'")
            self.assertEqual(cursor.fetchone(), (2, 3))
            cursor.execute("SELECT catalog_id FROM character_requests WHERE name = 'Legacy Role'")
            self.assertEqual(cursor.fetchone()[0], 'legacy-role')
            cursor.execute('SELECT birth_date FROM frontend_public.characters')
            self.assertEqual(cursor.fetchone()[0].isoformat(), '2000-02-03')
            cursor.execute(
                '''
                SELECT table_name, is_nullable FROM information_schema.columns
                WHERE table_schema = 'public' AND column_name = 'catalog_id'
                AND table_name IN ('character', 'character_requests') ORDER BY table_name
                '''
            )
            self.assertEqual(cursor.fetchall(), [('character', 'NO'), ('character_requests', 'YES')])
            cursor.execute("SELECT catalog_id FROM character_requests WHERE name = 'Deleted Historical Role'")
            self.assertIsNone(cursor.fetchone()[0])
            with self.assertRaises(psycopg2.errors.CheckViolation):
                cursor.execute(
                    '''
                    INSERT INTO character_requests (request_type, user_id, chat_id, name)
                    VALUES ('create', %s, 200, 'Unlinked Pending Role')
                    ''',
                    (user_id,),
                )
            cursor.execute(
                '''
                SELECT count(*) FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'character' AND column_name = 'birth_date'
                '''
            )
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute("SELECT convalidated FROM pg_constraint WHERE conname = 'fk_tier_list_entry_catalog'")
            self.assertTrue(cursor.fetchone()[0])
