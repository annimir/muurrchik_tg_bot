import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from tests.postgres_support import TEST_POSTGRES_DSN
from config.config import config
from web.news_media import news_media_dimensions


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class NewsMediaTests(unittest.TestCase):
    def test_reads_unique_local_image_dimensions(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cover_name = 'a' * 32 + '.webp'
            inline_name = 'b' * 32 + '.webp'
            broken_name = 'c' * 32 + '.webp'
            Image.new('RGB', (1200, 600), 'white').save(root / cover_name)
            Image.new('RGB', (640, 960), 'white').save(root / inline_name)
            (root / broken_name).write_bytes(b'broken')
            store = SimpleNamespace(get_local_path=lambda file_id: root / file_id.removeprefix('local:'))
            content = f'''![Cover](/media/news/{cover_name})

![Inline](</media/news/{inline_name}> "Подпись")

![External](https://example.com/image.png)
![Repeated](http://testserver/media/news/{cover_name})
![Broken](/media/news/{broken_name})'''
            with patch('web.news_media.get_media_store', return_value=store):
                items = news_media_dimensions(content, f'/media/news/{cover_name}')
            base_url = config.web_public_base_url.rstrip('/')
            self.assertEqual(items, [
                {'url': f'{base_url}/media/news/{cover_name}', 'width': 1200, 'height': 600},
                {'url': f'{base_url}/media/news/{inline_name}', 'width': 640, 'height': 960},
            ])


if __name__ == '__main__':
    unittest.main()
