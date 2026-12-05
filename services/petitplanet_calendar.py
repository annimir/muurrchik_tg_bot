import re
from datetime import datetime, timedelta, timezone

from config.config import config
from database.news import list_external_news
from services.external_api_cache import ExternalSourceUnavailable, get_cached_json

EVENTS_URL = (
    'https://bbs-api-os.hoyolab.com/community/community_contribution/wapi/event/list'
    '?page_size=15&size=15&gids=10&is_all=1'
)
MONTHS = {
    'января': 1, 'февраля': 2, 'марта': 3, 'апреля': 4,
    'мая': 5, 'июня': 6, 'июля': 7, 'августа': 8,
    'сентября': 9, 'октября': 10, 'ноября': 11, 'декабря': 12,
}
DATE_PATTERN = re.compile(
    r'(\d{1,2})\s+(' + '|'.join(MONTHS) + r')\s+(20\d{2})(?:\s*(?:г\.|года))?', re.I,
)
TIME_PATTERN = re.compile(r'\b([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?\b')
UTC_PLUS_8 = timezone(timedelta(hours=8))


def _timestamp(value):
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def parse_event_period(content):
    section_match = re.search(r'Время события\s*⭐*\s*(.+?)(?:⭐\s*(?:Условия участия|Описание события)|$)', content, re.I | re.S)
    if not section_match or not re.search(r'UTC\s*\+\s*8', section_match.group(1), re.I):
        return None
    section = section_match.group(1)
    dates = list(DATE_PATTERN.finditer(section))
    if len(dates) < 2:
        return None
    start_match, end_match = dates[:2]
    between = section[start_match.end():end_match.start()]
    before_end, separator, after_end = between.rpartition('до')
    if not separator:
        return None
    start_time = TIME_PATTERN.search(before_end)
    end_time = TIME_PATTERN.search(after_end)
    if not end_time:
        end_time = TIME_PATTERN.search(section[end_match.end():end_match.end() + 40])
    start_hour, start_minute, start_second = (0, 0, 0)
    if start_time:
        start_hour = int(start_time.group(1))
        start_minute = int(start_time.group(2))
        start_second = int(start_time.group(3) or 0)
    elif re.search(r'релиз|открыти\w*\s+сервер', section[:end_match.start()], re.I):
        start_hour = 9
    end_hour, end_minute, end_second = (23, 59, 59)
    if end_time:
        end_hour = int(end_time.group(1))
        end_minute = int(end_time.group(2))
        end_second = int(end_time.group(3) or 0)
    try:
        start = datetime(
            int(start_match.group(3)), MONTHS[start_match.group(2).lower()],
            int(start_match.group(1)), start_hour, start_minute, start_second, tzinfo=UTC_PLUS_8,
        )
        end = datetime(
            int(end_match.group(3)), MONTHS[end_match.group(2).lower()],
            int(end_match.group(1)), end_hour, end_minute, end_second, tzinfo=UTC_PLUS_8,
        )
    except ValueError:
        return None
    if end < start:
        return None
    return int(start.timestamp()), int(end.timestamp())


def _community_events(payload):
    items = []
    for row in payload.get('data', {}).get('list', []):
        start = _timestamp(row.get('start'))
        end = _timestamp(row.get('end'))
        if not start or not end or end < start or not row.get('id') or not row.get('name'):
            continue
        items.append({
            'id': f'community-{row["id"]}',
            'name': row['name'].strip(),
            'description': row.get('desc') or '',
            'image_url': row.get('banner_url') or None,
            'type_name': 'HoYoLAB',
            'start_time': start,
            'end_time': end,
            'url': f'https://www.hoyolab.com/article/{row["id"]}',
        })
    return items


def _imported_events(rows):
    items = []
    for row in rows:
        period = parse_event_period(row['content'])
        if not period:
            continue
        title = re.sub(r'^Описание события\s*', '', row['title']).strip()
        image = config.web_public_base_url.rstrip('/') + row['cover_image'] if row['cover_image'] else None
        items.append({
            'id': f'in-game-{row["external_id"]}',
            'name': title,
            'description': row['summary'],
            'image_url': image,
            'type_name': 'In-Game',
            'start_time': period[0],
            'end_time': period[1],
            'url': row['external_url'],
        })
    return items


def get_petitplanet_calendar():
    imported = _imported_events(list_external_news('petitplanet'))
    try:
        payload = get_cached_json('hoyolab:calendar:petitplanet', EVENTS_URL)
        community = _community_events(payload)
    except ExternalSourceUnavailable:
        if not imported:
            raise
        community = []
    events = {item['id']: item for item in [*community, *imported]}
    return {
        'events': sorted(events.values(), key=lambda item: (item['start_time'], item['end_time'], item['name'])),
        'banners': [],
        'challenges': [],
    }
