import logging

from services.wish_banner_sync import sync_wish_banners

logger = logging.getLogger(__name__)


async def synchronize_wish_banners(_context):
    try:
        results = sync_wish_banners()
        for game_code, result in results.items():
            if 'error' in result:
                logger.warning('Синхронизация баннеров %s: %s', game_code, result['error'])
    except Exception:
        logger.exception('Не удалось синхронизировать баннеры молитв')
