import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import av
from PIL import Image

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries
from web.media_dimensions import backfill_media_dimensions, main, read_media_dimensions


class MediaDimensionsTests(unittest.IsolatedAsyncioTestCase):
    def test_reads_photo_and_video_dimensions(self):
        with TemporaryDirectory() as directory:
            photo = Path(directory) / 'photo.png'
            Image.new('RGB', (320, 200), 'white').save(photo)
            self.assertEqual(read_media_dimensions(photo), (320, 200))

            video = Path(directory) / 'video.mp4'
            with av.open(str(video), 'w') as container:
                stream = container.add_stream('libx264', rate=1, width=64, height=48)
                container.mux(stream.encode(av.VideoFrame(64, 48, 'yuv420p')))
                container.mux(stream.encode())
            self.assertEqual(read_media_dimensions(video), (64, 48))

    async def test_main_stops_after_failed_batch(self):
        with (
            patch('web.media_dimensions.backfill_media_dimensions', new=AsyncMock(
                return_value={'processed': 1, 'updated': 0, 'failed': 1},
            )) as backfill,
            patch.object(sys, 'argv', ['media_dimensions', '--batch-size', '1']),
        ):
            await main()
        self.assertEqual(backfill.await_count, 1)


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class MediaDimensionsBackfillTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        self.user = queries.ensure_user(100, 'player')
        self.tag = queries.create_tag('photo')
        self.directory = TemporaryDirectory()
        self.photo = Path(self.directory.name) / 'photo.png'
        Image.new('RGB', (640, 480), 'white').save(self.photo)
        self.store = SimpleNamespace(
            get_response=lambda file_id, cache_key: self._response(file_id, cache_key),
        )

    def tearDown(self):
        self.directory.cleanup()

    async def _response(self, file_id, cache_key):
        return SimpleNamespace(path=self.photo)

    async def test_backfill_is_resumable(self):
        usage_id = queries.db(
            '''
            INSERT INTO tag_usage (tag_id, author_tg_id, media_type, media_file_id)
            VALUES (%s, %s, 'photo', 'photo-file') RETURNING id
            ''',
            (self.tag['id'], self.user['tg_id']),
        ).one()['id']
        result = await backfill_media_dimensions(store=self.store)
        self.assertEqual(result, {'processed': 1, 'updated': 1, 'failed': 0})
        row = queries.db('SELECT media_width, media_height FROM tag_usage WHERE id = %s', (usage_id,)).one()
        self.assertEqual((row['media_width'], row['media_height']), (640, 480))
        self.assertEqual(
            await backfill_media_dimensions(store=self.store),
            {'processed': 0, 'updated': 0, 'failed': 0},
        )

    async def test_telegram_metadata_is_saved(self):
        from handlers.tags.tagging import _log_tag_message_usage

        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=200),
            effective_user=SimpleNamespace(id=100, username='player', full_name='Player'),
            effective_message=SimpleNamespace(
                message_id=10, message_thread_id=None, caption=None,
                photo=[SimpleNamespace(file_id='photo-id', file_unique_id='photo-unique', width=640, height=480)],
            ),
        )
        _log_tag_message_usage(update, self.tag['id'], 100, 'photo')
        row = queries.db('SELECT media_width, media_height FROM tag_usage').one()
        self.assertEqual((row['media_width'], row['media_height']), (640, 480))


if __name__ == '__main__':
    unittest.main()
