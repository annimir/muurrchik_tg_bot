import asyncio
import hashlib
import os
from pathlib import Path

import av
from PIL import Image, ImageOps

from web.media import get_media_store

THUMBNAIL_MAX_SIZE = 960
_generation_lock = asyncio.Lock()


def _write_thumbnail(source: Path, destination: Path):
    try:
        with Image.open(source) as image:
            image.seek(0)
            image = ImageOps.exif_transpose(image)
            image.thumbnail((THUMBNAIL_MAX_SIZE, THUMBNAIL_MAX_SIZE), Image.Resampling.LANCZOS)
            image.save(destination, format='WEBP', quality=80, method=6)
            return
    except Exception:
        pass

    try:
        with av.open(str(source)) as container:
            for frame in container.decode(video=0):
                image = frame.to_image()
                image.thumbnail((THUMBNAIL_MAX_SIZE, THUMBNAIL_MAX_SIZE), Image.Resampling.LANCZOS)
                image.save(destination, format='WEBP', quality=80, method=6)
                return
    except Exception as exc:
        raise ValueError('Media thumbnail cannot be generated') from exc
    raise ValueError('Media has no video frames')


async def get_media_thumbnail(file_id: str, store=None):
    store = store or get_media_store()
    digest = hashlib.sha256(file_id.encode()).hexdigest()
    thumbnails_dir = store.cache_dir / 'thumbnails'
    destination = thumbnails_dir / f'{digest}.webp'
    if destination.is_file():
        return destination

    async with _generation_lock:
        if destination.is_file():
            return destination
        response = await store.get_response(file_id, f'thumbnail-source-{digest}')
        thumbnails_dir.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix('.tmp')
        try:
            await asyncio.to_thread(_write_thumbnail, Path(response.path), temporary)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    return destination
