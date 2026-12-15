import re
from urllib.parse import urlparse

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from config.config import config
from web.media import get_media_store

MARKDOWN_IMAGE = re.compile(r'!\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+[^)]*)?\)')
NEWS_MEDIA_PREFIX = '/media/news/'


def _local_file_id(value):
    if not value:
        return None
    path = urlparse(value).path
    if not path.startswith(NEWS_MEDIA_PREFIX):
        return None
    filename = path.removeprefix(NEWS_MEDIA_PREFIX)
    if not filename or '/' in filename:
        return None
    return f'local:{filename}'


def news_media_dimensions(content, cover_image=None):
    sources = [cover_image] if cover_image else []
    sources.extend(match.group(1) or match.group(2) for match in MARKDOWN_IMAGE.finditer(content))
    items = []
    seen = set()
    store = get_media_store()
    for source in sources:
        file_id = _local_file_id(source)
        if not file_id or file_id in seen:
            continue
        seen.add(file_id)
        try:
            path = store.get_local_path(file_id)
            with Image.open(path) as image:
                width, height = image.size
        except (HTTPException, OSError, UnidentifiedImageError):
            continue
        filename = file_id.removeprefix('local:')
        items.append({
            'url': config.web_public_base_url.rstrip('/') + NEWS_MEDIA_PREFIX + filename,
            'width': width,
            'height': height,
        })
    return items
