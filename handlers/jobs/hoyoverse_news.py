import logging

from services.hoyoverse_news import sync_hoyoverse_news

logger = logging.getLogger(__name__)


async def check_hoyoverse_news(_):
    try:
        await sync_hoyoverse_news()
    except Exception:
        logger.exception('Не удалось синхронизировать новости HoYoverse')
