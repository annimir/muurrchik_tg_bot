from datetime import date, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException

from database.calendar import (
    list_calendar_events, list_character_birthdays, list_player_birthdays,
)
from database.calendar_activity import list_activity_cycles
from database.news import get_public_news, list_public_news
from database.tierlists import attach_tier_list_previews, get_tier_list, list_public_tier_lists
from services.character_catalog import get_catalog_character
from services.tierlist_catalog import get_tierlist_character, list_tierlist_characters
from web.api_models import (
    CalendarEvent, CanonicalCharacter, Character, CommandGroup, Game, InsightsPage, LorePage,
    NewsDetails, PublicStats, SearchResponse, Tag, TierList,
    TierListCatalogCharacter, TierListSummary,
)
from web.calendar_activity import cycle_summary
from web.chat_insights import get_chat_insights
from web.commands import get_paimon_command_groups
from web.lore import get_lore
from web.queries import (
    get_public_character, get_public_character_tags, get_public_stats, list_active_tags,
    list_characters, list_games, list_media,
)
from web.routes.api_v1 import _media_item, _optional_date, _player_rows, _site_url

router = APIRouter(prefix='/api/v1', tags=['public-api'])
CALENDAR_TYPES = {'event', 'banner', 'stream', 'activity', 'player_birthday', 'character_birthday'}


def _tag(row):
    return {
        'id': row['id'], 'name': row['name'], 'aliases': row.get('aliases', []),
        'characterIds': row.get('character_ids', []),
    }


def _character(row, include_media=False):
    tags = get_public_character_tags(row['id']) if include_media else []
    item = {
        'id': row['id'],
        'name': row['name'],
        'catalogId': row['catalog_id'],
        'gameCode': row['game_code'],
        'gameName': row['game_name'],
        'birthMonth': row['birth_month'],
        'birthDay': row['birth_day'],
        'birthDate': row['birth_date'].isoformat() if row['birth_date'] else None,
        'photo': (
            _site_url(f'/media/characters/{row["id"]}') if row['photo_file_id']
            else _site_url(row['catalog_image']) if row['catalog_image'] else None
        ),
        'description': row['description'],
        'isPrimary': row['is_primary'],
        'position': row['position_name'],
        'affiliations': row['affiliation_name'].split(', ') if row['affiliation_name'] else [],
        'owner': {
            'id': row['owner_id'],
            'name': row['owner_tag'] or f'Игрок #{row["owner_id"]}',
            'href': f'/users/{row["owner_id"]}',
        },
        'wikiUrl': row['wiki_url'],
        'tags': [_tag(tag) for tag in tags],
    }
    if include_media:
        tag_ids = [tag['id'] for tag in tags]
        item['media'] = [
            _media_item(media) for media in list_media(
                tag_ids=tag_ids, limit=4, single_tag_only=True,
            )
        ] if tag_ids else []
    return item


def _tierlist_summary(row):
    owner_id = row['owner_id'] if 'owner_id' in row else row['user_id']
    return {
        'id': row['id'],
        'title': row['title'],
        'authorNote': row.get('author_note'),
        'owner': {
            'id': owner_id,
            'name': row['owner_tag'] or f'Игрок #{owner_id}',
            'href': f'/users/{owner_id}',
        },
        'games': row['game_names'],
        'rankedCount': (
            row['ranked_count'] if 'ranked_count' in row
            else sum(entry['tier'] != 'UNRANKED' for entry in row['entries'])
        ),
        'totalCount': row['total_count'] if 'total_count' in row else len(row['entries']),
        'updatedAt': row['updated_at'].isoformat(),
        'href': f'/tierlists/{row["id"]}',
        'previewRows': [{
            'tier': preview['code'],
            'characters': [_catalog_character(character) for character in preview['characters']],
        } for preview in row.get('preview_rows', [])],
    }


def _catalog_character(character):
    return {**character, 'image': _site_url(character['image'])}


def _calendar_event(row):
    return {
        'id': f'game-{row["id"]}', 'kind': row['event_type'], 'title': row['title'],
        'start': row['start_date'].isoformat(), 'end': row['end_date'].isoformat(),
        'gameCode': row['game_code'], 'gameName': row['game_name'],
        'description': row['description'], 'href': row['url'],
    }


def _activity_event(row):
    return {
        'id': f'cycle-{row["id"]}', 'kind': 'activity', 'title': row['activity_name'],
        'start': row['start_date'].isoformat(), 'end': row['end_date'].isoformat(),
        'gameCode': row['game_code'], 'gameName': row['game_name'],
        'description': row['activity_description'], 'cycleSummary': cycle_summary(row),
        'details': row['details'],
    }


def _birthday_occurrence(row, year):
    from calendar import monthrange

    day = row['day'] if 'day' in row else row['birth_day']
    month = row['month'] if 'month' in row else row['birth_month']
    return date(year, month, min(day, monthrange(year, month)[1]))


def _birthday_event(row, occurrence, kind):
    player = kind == 'player_birthday'
    owners = [] if player else row['owners']
    owner = owners[0] if owners else None
    image = (
        _site_url(f'/media/users/{row["id"]}/avatar') if player
        else _site_url(f'/media/characters/{owner["characterId"]}') if owner and owner.get('photoFileId')
        else _site_url(row['image'])
    )
    return {
        'id': f'{kind}-{row["id"]}-{occurrence.year}', 'kind': kind,
        'title': row['tag'] if player else row['name'],
        'start': occurrence.isoformat(), 'end': occurrence.isoformat(),
        'gameCode': None if player else row['game_code'],
        'gameName': None if player else row['game_name'],
        'href': (
            f'/users/{row["id"]}' if player
            else f'/characters/{row["id"]}' if row['game_code']
            else f'/character-cards/{owner["characterId"]}' if owner else '/characters'
        ),
        'playerSlug': str(row['id']) if player else None,
        'characterSlug': None if player else str(row['id']),
        'image': image,
    }


def _search_result(kind, item_id, title, subtitle, href):
    return {'kind': kind, 'id': str(item_id), 'title': title, 'subtitle': subtitle, 'href': href}


@router.get('/character-catalog', response_model=list[TierListCatalogCharacter], response_model_exclude_none=True, summary='Общий каталог игровых персонажей')
def api_character_catalog(game: str = ''):
    return [_catalog_character(character) for character in list_tierlist_characters([game] if game else [])]


@router.get('/character-catalog/{character_id}', response_model=CanonicalCharacter, response_model_exclude_none=True, summary='Канонический персонаж, владельцы и теги')
def api_canonical_character(character_id: str):
    row = get_catalog_character(character_id)
    if not row or row['kind'] != 'game':
        raise HTTPException(status_code=404, detail='Персонаж не найден')
    character = get_tierlist_character(character_id)
    owners = [{
        'id': player['owner_id'],
        'name': player['owner_tag'] or f'Игрок #{player["owner_id"]}',
        'href': f'/users/{player["owner_id"]}',
        'characterId': player['id'],
        'characterHref': f'/character-cards/{player["id"]}',
        'roleName': player['name'],
        'isPrimary': player['is_primary'],
    } for player in list_characters(limit=10000) if player['catalog_id'] == character_id]
    from database.queries import db

    tags = db(
        '''
        SELECT t.id, t.name, COALESCE(array_agg(DISTINCT ta.alias) FILTER (WHERE ta.id IS NOT NULL), ARRAY[]::text[]) AS aliases
        FROM tag_character tc
        JOIN tag t ON t.id = tc.tag_id AND t.status = 'ACTIVE'
        LEFT JOIN tag_alias ta ON ta.tag_id = t.id
        WHERE tc.character_id = %s
        GROUP BY t.id ORDER BY lower(t.name)
        ''',
        (character_id,),
    ).all()
    tag_items = [_tag(tag) for tag in tags]
    media = [
        _media_item(item) for item in list_media(
            tag_ids=[tag['id'] for tag in tag_items], limit=8, single_tag_only=True,
        )
    ] if tag_items else []
    return {
        **_catalog_character(character), 'owners': owners, 'tags': tag_items, 'media': media,
    }


@router.get('/characters', response_model=list[Character], response_model_exclude_none=True, summary='Персонажи игроков')
def api_characters():
    return [_character(row) for row in list_characters(limit=10000)]


@router.get('/characters/{character_id}', response_model=Character, response_model_exclude_none=True, summary='Персонаж и связанные материалы')
def api_character(character_id: int):
    row = get_public_character(character_id)
    if not row:
        raise HTTPException(status_code=404, detail='Персонаж не найден')
    return _character(row, include_media=True)


@router.get('/tierlists', response_model=list[TierListSummary], response_model_exclude_none=True, summary='Публичные тирлисты')
def api_tierlists():
    return [_tierlist_summary(row) for row in attach_tier_list_previews(list_public_tier_lists())]


@router.get('/tierlists/catalog', response_model=list[TierListCatalogCharacter], response_model_exclude_none=True, summary='Каталог персонажей для тирлистов')
def api_tierlist_catalog(game: str = ''):
    characters = list_tierlist_characters([game] if game else [])
    return [_catalog_character(character) for character in characters]


@router.get('/tierlists/{tier_list_id}', response_model=TierList, response_model_exclude_none=True, summary='Тирлист с раскладкой')
def api_tierlist(tier_list_id: int):
    row = get_tier_list(tier_list_id)
    if not row:
        raise HTTPException(status_code=404, detail='Тирлист не найден')
    entries = [{
        'characterId': entry['character_id'], 'tier': entry['tier'], 'position': entry['position'],
        'character': _catalog_character(character) if (character := get_tierlist_character(entry['character_id'])) else None,
    } for entry in row['entries']]
    return {
        **_tierlist_summary(row), 'entries': entries,
        'tierDescriptions': row['tier_descriptions'],
    }


@router.get('/calendar/events', response_model=list[CalendarEvent], response_model_exclude_none=True, summary='События и дни рождения календаря')
def api_calendar_events(date_from: str = '', date_to: str = '', game: str = '', type: str = ''):
    today = date.today()
    default_start = date(today.year, today.month, 1)
    start = _optional_date(date_from) or default_start
    default_end = date(start.year + (start.month == 12), start.month % 12 + 1, 1) - timedelta(days=1)
    end = _optional_date(date_to) or default_end
    if end < start:
        raise HTTPException(status_code=400, detail='Дата окончания не может быть раньше даты начала')
    if type and type not in CALENDAR_TYPES:
        raise HTTPException(status_code=400, detail='Неизвестный тип события')
    games = list_games()
    if game and game not in {row['code'] for row in games}:
        raise HTTPException(status_code=400, detail='Игра не найдена')
    exclusive_end = end + timedelta(days=1)
    items = []
    if type in {'', 'event', 'banner', 'stream'}:
        items.extend(_calendar_event(row) for row in list_calendar_events(
            start, exclusive_end, game, type,
        ))
    if type in {'', 'event', 'banner', 'activity'}:
        items.extend(_activity_event(row) for row in list_activity_cycles(
            start, exclusive_end, game,
        ))
    for kind, rows in (
        ('player_birthday', list_player_birthdays() if type in {'', 'player_birthday'} else []),
        ('character_birthday', list_character_birthdays() if type in {'', 'character_birthday'} else []),
    ):
        for row in rows:
            if kind == 'character_birthday' and game and row['game_code'] != game:
                continue
            for year in range(start.year, end.year + 1):
                occurrence = _birthday_occurrence(row, year)
                if start <= occurrence <= end:
                    items.append(_birthday_event(row, occurrence, kind))
    items.sort(key=lambda item: (item['start'], item['kind'], item['title'].casefold()))
    return items


@router.get('/news/{news_id}', response_model=NewsDetails, response_model_exclude_none=True, summary='Полная новость')
def api_news_detail(news_id: int):
    row = get_public_news(news_id)
    if not row:
        raise HTTPException(status_code=404, detail='Новость не найдена')
    return {
        'id': str(row['id']), 'title': row['title'], 'description': row['summary'],
        'publishedAt': row['published_at'].date().isoformat(),
        'href': _site_url(f'/news/{row["id"]}'),
        'authorSlug': str(row['author_id']) if row['author_id'] else None,
        'content': row['content'], 'coverImage': _site_url(row['cover_image']) if row['cover_image'] else None,
        'coverAlt': row['cover_alt'], 'tags': row['tags'],
    }


@router.get('/tags', response_model=list[Tag], response_model_exclude_none=True, summary='Активные теги')
def api_tags():
    return [_tag(row) for row in list_active_tags()]


@router.get('/games', response_model=list[Game], response_model_exclude_none=True, summary='Игры сообщества')
def api_games():
    return list_games()


@router.get('/lore', response_model=LorePage, response_model_exclude_none=True, summary='Летопись сообщества')
def api_lore(game: str = ''):
    page = get_lore(game)
    if page is None:
        raise HTTPException(status_code=404, detail='Категория лора не найдена')
    return {
        'games': [{
            'key': game['key'], 'name': game['name'], 'title': game['title'],
            'description': game['description'], 'entryCount': game['entry_count'],
        } for game in page['games']],
        'selectedGame': page['selected_game'], 'selectedGameName': page['selected_game_name'],
        'entries': [{
            **entry, 'date': entry['date'].isoformat(), 'sourceUrl': entry['source_url'],
        } for entry in page['entries']],
    }


@router.get('/insights', response_model=InsightsPage, response_model_exclude_none=True, summary='Облако слов и карта чата')
def api_insights(period: str = 'all'):
    page = get_chat_insights(period)
    if page is None:
        raise HTTPException(status_code=404, detail='Период не найден')
    return page


@router.get('/commands', response_model=list[CommandGroup], response_model_exclude_none=True, summary='Команды Telegram-бота')
def api_commands():
    return get_paimon_command_groups()


@router.get('/stats', response_model=PublicStats, response_model_exclude_none=True, summary='Публичная статистика')
def api_stats():
    return get_public_stats()


@router.get('/search', response_model=SearchResponse, response_model_exclude_none=True, summary='Поиск по публичным данным')
def api_search(q: str = ''):
    query = q.strip()
    groups = {'media': [], 'players': [], 'characters': [], 'tags': [], 'news': [], 'tierlists': []}
    if len(query) < 2:
        return {'query': query, 'groups': groups}
    needle = query.casefold()

    def matches(*values):
        return any(needle in str(value or '').casefold() for value in values)

    for row in list_media(limit=10000):
        if matches(row['caption'], row['tag_name'], row['author_tag'], *[tag['name'] for tag in row['tag_items']]):
            groups['media'].append(_search_result(
                'media', row['id'], row['caption'] or f'Материал: {row["tag_name"]}',
                row['author_tag'], f'/media/{row["id"]}',
            ))
    for row in _player_rows():
        if matches(row['tag'], row['chat_position'], *row['titles'], *row['games'], *[c['name'] for c in row['characters']]):
            groups['players'].append(_search_result(
                'player', row['id'], row['tag'] or f'Игрок #{row["id"]}',
                row['titles'][0] if row['titles'] else row['chat_position'], f'/users/{row["id"]}',
            ))
    for row in list_characters(limit=10000):
        if matches(row['name'], row['owner_tag'], row['description'], row['position_name'], row['affiliation_name']):
            groups['characters'].append(_search_result(
                'character', row['id'], row['name'], row['owner_tag'], f'/character-cards/{row["id"]}',
            ))
    for row in list_active_tags():
        if matches(row['name']):
            groups['tags'].append(_search_result(
                'tag', row['id'], f'#{row["name"]}', None, '/media?' + urlencode({'tag': row['name']}),
            ))
    for row in list_public_news():
        if matches(row['title'], row['summary'], row['content'], *row['tags']):
            groups['news'].append(_search_result(
                'news', row['id'], row['title'], row['summary'], _site_url(f'/news/{row["id"]}'),
            ))
    for row in list_public_tier_lists():
        if matches(row['title'], row['owner_tag'], *row['game_names']):
            groups['tierlists'].append(_search_result(
                'tierlist', row['id'], row['title'], row['owner_tag'], f'/tierlists/{row["id"]}',
            ))
    for kind, results in groups.items():
        groups[kind] = results[:8]
    return {'query': query, 'groups': groups}
