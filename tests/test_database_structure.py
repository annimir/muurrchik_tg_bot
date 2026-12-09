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
