import argparse
import asyncio
import logging
from pathlib import Path

import av
from PIL import Image, UnidentifiedImageError

from database.queries import db
from web.media import get_media_store

logger = logging.getLogger(__name__)


def read_media_dimensions(path):
    try:
        with Image.open(path) as image:
            return image.width, image.height
    except (UnidentifiedImageError, OSError):
        with av.open(str(path)) as container:
            stream = container.streams.video[0]
            return stream.width, stream.height


async def backfill_media_dimensions(batch_size=50, store=None):
    store = store or get_media_store()
    rows = db(
        '''
        SELECT id, media_file_id FROM tag_usage
        WHERE media_width IS NULL AND media_file_id IS NOT NULL
        ORDER BY id LIMIT %s
        ''',
        (batch_size,),
    ).all()
    dimensions_by_file = {}
    updated = 0
    failed = 0
    for row in rows:
        file_id = row['media_file_id']
        if file_id not in dimensions_by_file:
            try:
                response = await store.get_response(file_id, f'dimensions-{row["id"]}')
                dimensions_by_file[file_id] = read_media_dimensions(Path(response.path))
            except Exception as exc:
                logger.warning('Не удалось определить размеры медиа %s: %s', row['id'], type(exc).__name__)
                dimensions_by_file[file_id] = None
        dimensions = dimensions_by_file[file_id]
        if dimensions is None:
            failed += 1
            continue
        width, height = dimensions
        db(
            'UPDATE tag_usage SET media_width = %s, media_height = %s WHERE id = %s',
            (width, height, row['id']),
        ).close()
        updated += 1
    return {'processed': len(rows), 'updated': updated, 'failed': failed}


async def main():
    parser = argparse.ArgumentParser(description='Заполнить размеры существующих медиа')
    parser.add_argument('--batch-size', type=int, default=50)
    args = parser.parse_args()
    while True:
        result = await backfill_media_dimensions(args.batch_size)
        logger.info('Размеры медиа: %(processed)s обработано, %(updated)s обновлено, %(failed)s ошибок', result)
        if not result['processed'] or result['failed']:
            break


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    asyncio.run(main())
