from math import ceil

from fastapi import APIRouter, HTTPException, Query

from config.config import config
from database.news import list_public_news
from database.queries import db
from database.tierlists import list_user_tier_lists
from web.api_models import MediaItem, MediaPage, NewsItem, PlayerProfile, PlayerSummary
from web.queries import (
    count_media, get_public_user, list_media,
)
from web.rendering import media_caption

router = APIRouter(prefix='/api/v1', tags=['public-api'])
PAGE_SIZE = 24
EXTERNAL_GAME_NAMES = {
    'genshin': 'Genshin Impact', 'hsr': 'Honkai: Star Rail',
    'hi3': 'Honkai Impact 3rd', 'zzz': 'Zenless Zone Zero', 'petitplanet': 'Petit Planet',
}
MONTHS_RU = (
    'января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
    'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря',
)


def _site_url(path):
    return config.web_public_base_url.rstrip('/') + path


def _media_item(row):
    kind = {'video_link': 'link'}.get(row['media_type'], row['media_type'])
    file_url = _site_url(f'/media/files/{row["id"]}') if row['media_file_id'] else None
    author = None
    if row['author_id']:
        author = {
            'name': row['author_tag'] or f'Игрок #{row["author_id"]}',
            'href': f'/users/{row["author_id"]}',
            'avatar': _site_url(f'/media/users/{row["author_id"]}/avatar'),
        }
    return {
        'id': str(row['id']),
        'kind': kind,
        'image': file_url or _site_url('/static/api-media-link.svg'),
        'thumbnailUrl': _site_url(f'/media/files/{row["id"]}/thumbnail') if row['media_file_id'] else None,
        'alt': media_caption(row['caption']) or f'Материал: {row["tag_name"]}',
        'width': row['media_width'],
        'height': row['media_height'],
        'author': author,
        'tags': [tag['name'] for tag in row['tag_items']],
        'publishedAt': row['used_at'].date().isoformat(),
        'sourceUrl': row['media_url'] if kind == 'link' else file_url if kind == 'video' else None,
        'gameCodes': row.get('game_codes', []),
    }


def _news_item(row):
    return {
        'id': str(row['id']),
        'title': row['title'],
        'description': row['summary'],
        'publishedAt': row['published_at'].date().isoformat(),
        'href': _site_url(f'/news/{row["id"]}'),
        'authorSlug': str(row['author_id']) if row['author_id'] else None,
        'source': 'hoyolab' if row.get('external_id') else 'community',
        'gameCode': row.get('external_game'),
        'gameName': EXTERNAL_GAME_NAMES.get(row.get('external_game')),
    }


def _player_rows(user_id=None):
    where = 'u.left_at IS NULL'
    params = []
    if user_id is not None:
        where += ' AND u.id = %s'
        params.append(user_id)
    return db(
        f'''
        SELECT u.id, u.tag, u.chat_position,
            COALESCE((
                SELECT array_agg(ut.name ORDER BY lower(ut.name), ut.id)
                FROM user_titles ut WHERE ut.user_id = u.id
            ), ARRAY[]::text[]) AS titles,
            COALESCE((
                SELECT array_agg(g.name ORDER BY g.name)
                FROM user_games ug JOIN games g ON g.code = ug.game_code
                WHERE ug.user_id = u.id
            ), ARRAY[]::text[]) AS games,
            COALESCE((
                SELECT json_agg(character_item ORDER BY character_item.is_primary DESC, character_item.name)
                FROM (
                    SELECT c.id, c.name, c.description, c.is_primary, p.name AS position_name,
                        cc.id AS "catalogId", cc.game_code AS "gameCode", g.name AS "gameName",
                        cc.image AS "catalogImage", cc.birth_month AS "birthMonth", cc.birth_day AS "birthDay",
                        (SELECT STRING_AGG(DISTINCT aff.name, ', ' ORDER BY aff.name)
                         FROM affiliations aff
                         WHERE aff.id = c.affiliation_id OR EXISTS (
                             SELECT 1 FROM character_affiliation ca
                             WHERE ca.character_id = c.id AND ca.affiliation_id = aff.id
                         )) AS affiliation_name
                    FROM character c
                    LEFT JOIN positions p ON p.id = c.position_id
                    LEFT JOIN character_catalog cc ON cc.id = c.catalog_id
                    LEFT JOIN games g ON g.code = cc.game_code
                    WHERE c.owner_user_id = u.id
                ) character_item
            ), '[]'::json) AS characters
        FROM users u
        WHERE {where}
        ORDER BY u.tag NULLS LAST, u.id
        ''',
        tuple(params),
    ).all()


def _player_summary(row):
    characters = [{
        'name': character['name'],
        'href': f'/character-cards/{character["id"]}',
        'portrait': _site_url(f'/media/characters/{character["id"]}'),
        'description': (
            character['position_name'] or character['affiliation_name'] or character['description']
        ),
        'primary': character['is_primary'],
        'catalogId': character.get('catalogId'),
        'gameCode': character.get('gameCode'),
        'gameName': character.get('gameName'),
        'birthMonth': character.get('birthMonth'),
        'birthDay': character.get('birthDay'),
    } for character in row['characters']]
    return {
        'slug': str(row['id']),
        'name': row['tag'] or f'Игрок #{row["id"]}',
        'avatar': _site_url(f'/media/users/{row["id"]}/avatar'),
        'role': row['titles'][0] if row['titles'] else row['chat_position'],
        'games': row['games'],
        'characters': [{
            **character,
            'portrait': _site_url(character['catalogImage']) if character.get('catalogImage') else character['portrait'],
        } for character in characters],
    }


def _birthday(user):
    if not user['birth_day'] or not user['birth_month']:
        return None
    value = f'{user["birth_day"]} {MONTHS_RU[user["birth_month"] - 1]}'
    if user['birth_year']:
        value += f' {user["birth_year"]}'
    return value


def _optional_date(value):
    if not value:
        return None
    from datetime import date

    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail='Некорректная дата') from exc


def _tag_id(name):
    if not name.strip():
        return None
    row = db(
        "SELECT id FROM tag WHERE status = 'ACTIVE' AND lower(name) = lower(%s)",
        (name.strip(),),
    ).one()
    return row['id'] if row else False


def _page(items, total, page):
    return {'items': items, 'page': page, 'pages': max(ceil(total / PAGE_SIZE), 1), 'total': total}


@router.get('/media', response_model=MediaPage, response_model_exclude_none=True, summary='Материалы галереи')
def api_media(
    kind: str = '', tag: list[str] = Query(default=[]), sort: str = 'newest',
    game: list[str] = Query(default=[]), date_from: str = '', date_to: str = '', page: int = Query(1, ge=1),
):
    if kind and kind not in {'photo', 'video', 'link'}:
        raise HTTPException(status_code=400, detail='Неизвестный тип медиа')
    if sort not in {'newest', 'oldest'}:
        raise HTTPException(status_code=400, detail='Неизвестная сортировка')
    games = list(dict.fromkeys(name.strip() for name in game if name.strip()))
    if games:
        known_games = {row['code'] for row in db('SELECT code FROM games').all()}
        if not set(games) <= known_games:
            raise HTTPException(status_code=400, detail='Игра не найдена')
    tag_names = [name for name in tag if name.strip()]
    selected_tag_ids = []
    for name in tag_names:
        selected_tag_id = _tag_id(name)
        if selected_tag_id is False:
            continue
        if selected_tag_id is not None:
            selected_tag_ids.append(selected_tag_id)
    if tag_names and not selected_tag_ids:
        return _page([], 0, page)
    kinds = ['video_link' if kind == 'link' else kind] if kind else None
    tag_ids = list(dict.fromkeys(selected_tag_ids)) or None
    try:
        rows = list_media(
            tag_ids=tag_ids, kinds=kinds, sort=sort, limit=PAGE_SIZE,
            offset=(page - 1) * PAGE_SIZE,
            date_from=_optional_date(date_from), date_to=_optional_date(date_to), game_codes=games,
        )
        total = count_media(
            tag_ids=tag_ids, kinds=kinds,
            date_from=_optional_date(date_from), date_to=_optional_date(date_to), game_codes=games,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _page([_media_item(row) for row in rows], total, page)


@router.get('/media/{usage_id}', response_model=MediaItem, response_model_exclude_none=True, summary='Материал галереи')
def api_media_detail(usage_id: int):
    rows = list_media(usage_id=usage_id, limit=1)
    if not rows:
        raise HTTPException(status_code=404, detail='Материал не найден')
    return _media_item(rows[0])


@router.get('/news', response_model=list[NewsItem], response_model_exclude_none=True, summary='Опубликованные новости')
def api_news():
    return [_news_item(row) for row in list_public_news()]


@router.get('/players', response_model=list[PlayerSummary], response_model_exclude_none=True, summary='Игроки сообщества')
def api_players():
    return [_player_summary(row) for row in _player_rows()]


@router.get('/players/{slug}', response_model=PlayerProfile, response_model_exclude_none=True, summary='Профиль игрока')
def api_player(slug: str):
    try:
        user_id = int(slug)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail='Игрок не найден') from exc
    rows = _player_rows(user_id)
    if not rows:
        raise HTTPException(status_code=404, detail='Игрок не найден')
    user = get_public_user(user_id)
    profile = _player_summary(rows[0])
    profile.update({
        'bio': user['bio'],
        'birthday': _birthday(user),
        'tierlists': [{
            'title': tier_list['title'],
            'game': ', '.join(tier_list['game_names']),
            'href': f'/tierlists/{tier_list["id"]}',
        } for tier_list in list_user_tier_lists(user_id)],
        'media': [
            _media_item(row) for row in list_media(author_tg_id=user['tg_id'], limit=12)
        ],
        'news': [
            _news_item(row) for row in list_public_news() if row['author_id'] == user_id
        ],
    })
    return profile
