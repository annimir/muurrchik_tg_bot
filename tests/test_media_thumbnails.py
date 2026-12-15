import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import av
from fastapi.testclient import TestClient
from PIL import Image

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries
from web.thumbnails import THUMBNAIL_MAX_SIZE, _write_thumbnail, get_media_thumbnail


class MediaThumbnailTests(unittest.IsolatedAsyncioTestCase):
    def test_writes_scaled_photo_and_video_webp(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'photo.png'
            destination = Path(directory) / 'photo.tmp'
            Image.new('RGB', (1600, 800), 'white').save(source)
            _write_thumbnail(source, destination)
            with Image.open(destination) as thumbnail:
                self.assertEqual(thumbnail.format, 'WEBP')
                self.assertEqual(thumbnail.size, (THUMBNAIL_MAX_SIZE, THUMBNAIL_MAX_SIZE // 2))

            video = Path(directory) / 'video.mp4'
            video_destination = Path(directory) / 'video.tmp'
            with av.open(str(video), 'w') as container:
                stream = container.add_stream('libx264', rate=1, width=64, height=48)
                container.mux(stream.encode(av.VideoFrame(64, 48, 'yuv420p')))
                container.mux(stream.encode())
            _write_thumbnail(video, video_destination)
            with Image.open(video_destination) as thumbnail:
                self.assertEqual(thumbnail.format, 'WEBP')
                self.assertEqual(thumbnail.size, (64, 48))

    async def test_reuses_cached_thumbnail(self):
        with TemporaryDirectory() as directory:
            photo = Path(directory) / 'photo.png'
            Image.new('RGB', (320, 200), 'white').save(photo)
            store = SimpleNamespace(
                cache_dir=Path(directory),
                get_response=AsyncMock(return_value=SimpleNamespace(path=photo)),
            )
            first = await get_media_thumbnail('photo-file', store=store)
            second = await get_media_thumbnail('photo-file', store=store)
            self.assertEqual(first, second)
            self.assertTrue(first.is_file())
            self.assertEqual(store.get_response.await_count, 1)

    def test_rejects_unreadable_media(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'broken.bin'
            source.write_bytes(b'not an image or video')
            with self.assertRaises(ValueError):
                _write_thumbnail(source, Path(directory) / 'thumbnail.tmp')


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class MediaThumbnailRouteTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from web.app import create_app

        self.client = TestClient(create_app())
        self.directory = TemporaryDirectory()
        self.photo = Path(self.directory.name) / 'photo.png'
        Image.new('RGB', (1600, 800), 'white').save(self.photo)
        self.store = SimpleNamespace(
            cache_dir=Path(self.directory.name),
            get_response=AsyncMock(return_value=SimpleNamespace(path=self.photo)),
        )
        user = queries.ensure_user(100, 'player')
        tag = queries.create_tag('photo')
        queries.log_tag_usage(
            tag['id'], 10, user['tg_id'], 'photo', chat_id=200,
            media_file_id='photo-file', media_file_unique_id='photo-unique',
        )
        self.usage_id = queries.db('SELECT id FROM tag_usage').one()['id']
        queries.log_tag_usage(
            tag['id'], 11, user['tg_id'], 'photo', chat_id=200,
            media_file_id='photo-file', media_file_unique_id='photo-unique',
        )
        hidden_id = queries.db('SELECT id FROM tag_usage ORDER BY id DESC LIMIT 1').one()['id']
        queries.db('UPDATE tag_usage SET is_public = FALSE WHERE id = %s', (hidden_id,)).close()
        self.hidden_id = hidden_id

    def tearDown(self):
        self.client.close()
        self.directory.cleanup()

    def test_public_route_generates_and_caches_thumbnail(self):
        with patch('web.thumbnails.get_media_store', return_value=self.store):
            response = self.client.get(
                f'/media/files/{self.usage_id}/thumbnail', headers={'Origin': 'https://next.murrlestia.ru'},
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers['content-type'], 'image/webp')
            self.assertEqual(response.headers['access-control-allow-origin'], 'https://next.murrlestia.ru')
            self.assertEqual(response.headers['cache-control'], 'public, max-age=604800')
            cached = self.client.get(f'/media/files/{self.usage_id}/thumbnail')
            self.assertEqual(cached.content, response.content)
        self.assertEqual(self.store.get_response.await_count, 1)
        self.assertEqual(self.client.get(f'/media/files/{self.hidden_id}/thumbnail').status_code, 404)
        self.assertEqual(self.client.get('/media/files/999999/thumbnail').status_code, 404)


if __name__ == '__main__':
    unittest.main()
