from fastapi import APIRouter, HTTPException

from services.external_api_cache import ExternalSourceUnavailable, get_cached_json
from services.petitplanet_calendar import get_petitplanet_calendar

router = APIRouter(prefix='/api/v1', tags=['public-api'])

FEEDS = {
    'genshin': 'https://api.ennead.cc/mihoyo/genshin/calendar?lang=ru',
    'starrail': 'https://api.ennead.cc/mihoyo/starrail/calendar?lang=ru',
    'zenless': 'https://api.ennead.cc/mihoyo/zenless/calendar?lang=ru',
}
VERSIONS = {
    'ys': 'https://starrailassistant.top/api/v1/activity/ys-en-US.json',
    'sr': 'https://starrailassistant.top/api/v1/activity/sr-en-US.json',
    'zzz': 'https://starrailassistant.top/api/v1/activity/zzz-en-US.json',
}
NEWS_GAMES = {'genshin', 'starrail', 'zenless', 'honkai', 'petitplanet'}
NEWS_CATEGORIES = {'notices', 'info', 'events'}
GENSHIN_CHARACTERS_URL = (
    'https://genshin-db-api.vercel.app/api/v5/characters?query=names'
    '&matchCategories=true&verboseCategories=true&resultLanguage=Russian'
)
ZENLESS_CATALOG = {
    name: f'https://raw.githubusercontent.com/EnkaNetwork/API-docs/master/store/zzz/{name}.json'
    for name in ('avatars', 'weapons', 'locs')
}


def _cached_external_json(key, url, timeout=25):
    try:
        return get_cached_json(key, url, timeout=timeout)
    except ExternalSourceUnavailable as exc:
        raise HTTPException(status_code=502, detail='Внешний источник календаря временно недоступен') from exc


@router.get('/calendar/feeds/{game}', summary='Игровой календарь внешнего источника')
def api_external_calendar_feed(game: str):
    if game == 'petitplanet':
        try:
            return get_petitplanet_calendar()
        except ExternalSourceUnavailable as exc:
            raise HTTPException(status_code=502, detail='Внешний источник календаря временно недоступен') from exc
    if game not in FEEDS:
        raise HTTPException(status_code=404, detail='Источник календаря не найден')
    return _cached_external_json(f'ennead:calendar:{game}', FEEDS[game])


@router.get('/calendar/news/{game}/{category}', summary='Новости игры из внешнего источника')
def api_external_calendar_news(game: str, category: str):
    if game not in NEWS_GAMES or category not in NEWS_CATEGORIES:
        raise HTTPException(status_code=404, detail='Источник новостей не найден')
    url = f'https://api.ennead.cc/mihoyo/{game}/news/{category}?lang=ru'
    return _cached_external_json(f'ennead:news:{game}:{category}', url)


@router.get('/calendar/versions/{code}', summary='Даты игровой версии из внешнего источника')
def api_external_calendar_version(code: str):
    if code not in VERSIONS:
        raise HTTPException(status_code=404, detail='Источник версии не найден')
    return _cached_external_json(f'version:{code}', VERSIONS[code], timeout=4.5)


@router.get('/calendar/genshin-characters', summary='Каталог персонажей Genshin из внешнего источника')
def api_external_genshin_characters():
    return _cached_external_json('genshin-db:characters', GENSHIN_CHARACTERS_URL, timeout=4.5)


@router.get('/calendar/zenless-catalog/{name}', summary='Каталог ресурсов Zenless Zone Zero')
def api_external_zenless_catalog(name: str):
    if name not in ZENLESS_CATALOG:
        raise HTTPException(status_code=404, detail='Каталог Zenless Zone Zero не найден')
    return _cached_external_json(f'enka:zzz:{name}', ZENLESS_CATALOG[name], timeout=4.5)
