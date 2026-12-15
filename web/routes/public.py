from math import ceil

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

from database.news import list_home_news
from web.chat_insights import get_chat_insights
from web.commands import get_paimon_command_count, get_paimon_command_groups
from web.lore import get_lore
from web.media import get_media_store
from web.queries import (
    count_characters, count_media, count_users, get_public_character,
    get_public_character_tags, get_public_media, get_public_stats, get_user_avatar_data,
    list_active_tags, list_characters, list_media, list_users, search_active_tags,
    update_user_avatar,
)
from web.rendering import templates
from web.video_embeds import resolve_video_embed

router = APIRouter()
PAGE_SIZE = 24


def _pagination(page, total, page_size=PAGE_SIZE):
    pages = max(ceil(total / page_size), 1)
    return {
        'page': page, 'pages': pages, 'total': total,
        'previous': page - 1 if page > 1 else None,
        'next': page + 1 if page < pages else None,
    }


@router.get('/', name='home')
async def home(request: Request):
    home_news = list_home_news()
    return templates.TemplateResponse(
        request=request,
        name='home.html',
        context={
            'stats': get_public_stats(),
            'latest_news': home_news['admin'],
            'game_news': home_news['games'],
            'latest_media': list_media(limit=6),
            'active_page': 'home',
        },
    )


@router.get('/lore', name='lore')
async def lore(request: Request, game: str = ''):
    lore_page = get_lore(game)
    if lore_page is None:
        raise HTTPException(status_code=404, detail='Категория лора не найдена')
    return templates.TemplateResponse(
        request=request,
        name='lore.html',
        context={**lore_page, 'active_page': 'lore'},
    )


@router.get('/commands', name='paimon_commands')
async def paimon_commands(request: Request):
    return templates.TemplateResponse(
        request=request,
        name='commands.html',
        context={
            'groups': get_paimon_command_groups(),
            'command_count': get_paimon_command_count(),
            'active_page': 'commands',
        },
    )


@router.get('/insights', name='chat_insights')
async def chat_insights(request: Request, period: str = 'all'):
    insights_page = get_chat_insights(period)
    if insights_page is None:
        raise HTTPException(status_code=404, detail='Период не найден')
    return templates.TemplateResponse(
        request=request,
        name='insights.html',
        context={**insights_page, 'active_page': 'insights'},
    )


def _parse_optional_date(value):
    from datetime import date

    return date.fromisoformat(value) if value else None


@router.get('/media', name='media_catalog')
async def media_catalog(
    request: Request,
    tag: list[str] = Query(default=[]),
    kind: list[str] = Query(default=[]),
    sort: list[str] = Query(default=['newest']),
    date_from: str = '',
    date_to: str = '',
    exclusive: bool = False,
    page: int = Query(1, ge=1),
):
    try:
        selected_tag_ids = sorted({int(tag_id) for tag_id in tag if tag_id})
        if any(tag_id < 1 for tag_id in selected_tag_ids):
            raise ValueError('Некорректный тег')
        selected_date_from = _parse_optional_date(date_from)
        selected_date_to = _parse_optional_date(date_to)
        if selected_date_from and selected_date_to and selected_date_from > selected_date_to:
            raise ValueError('Дата начала не может быть позже даты окончания')
        selected_kinds = list(dict.fromkeys(value for value in kind if value))
        selected_sorts = list(dict.fromkeys(value for value in sort if value)) or ['newest']
        items = list_media(
            tag_ids=selected_tag_ids, kinds=selected_kinds, sort=selected_sorts,
            date_from=selected_date_from, date_to=selected_date_to,
            limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE, single_tag_only=exclusive,
        )
        total = count_media(
            tag_ids=selected_tag_ids, kinds=selected_kinds,
            date_from=selected_date_from, date_to=selected_date_to, single_tag_only=exclusive,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    tags = list_active_tags()
    selected_tag_names = [tag['name'] for tag in tags if tag['id'] in selected_tag_ids]
    kind_labels = {'photo': 'Фото', 'video': 'Видео', 'video_link': 'Ссылки на видео'}
    sort_labels = {'newest': 'Сначала новые', 'oldest': 'Сначала старые', 'tag': 'По тегу'}
    return templates.TemplateResponse(
        request=request,
        name='media_list.html',
        context={
            'items': items, 'tags': tags, 'selected_tag_ids': selected_tag_ids,
            'tag_filter_label': ', '.join(selected_tag_names) or 'Все теги',
            'kind_filter_label': ', '.join(kind_labels[kind] for kind in selected_kinds) or 'Все материалы',
            'sort_filter_label': ', '.join(sort_labels[sort] for sort in selected_sorts),
            'selected_kinds': selected_kinds, 'selected_sorts': selected_sorts,
            'date_from': selected_date_from.isoformat() if selected_date_from else '',
            'date_to': selected_date_to.isoformat() if selected_date_to else '',
            'exclusive_tags': exclusive,
            'pagination': _pagination(page, total), 'active_page': 'media',
        },
    )


@router.get('/tags/search', name='tags_search')
async def tags_search(q: str = ''):
    return {'tags': search_active_tags(q.strip())}


USERS_PAGE_SIZE = 12


def _user_page(page, search):
    from urllib.parse import urlencode

    search = search.strip()
    total = count_users(search)
    items = list_users(
        limit=USERS_PAGE_SIZE, offset=(page - 1) * USERS_PAGE_SIZE, search=search,
    )
    next_url = None
    if page * USERS_PAGE_SIZE < total:
        next_url = f'/users/fragment?{urlencode({"q": search, "page": page + 1})}'
    return items, total, next_url


@router.get('/users', name='users')
async def users(request: Request, q: str = '', page: int = Query(1, ge=1)):
    items, total, next_url = _user_page(page, q)
    return templates.TemplateResponse(
        request=request,
        name='users.html',
        context={
            'users': items, 'total': total, 'search': q.strip(),
            'page': page, 'next_url': next_url, 'has_more': next_url is not None,
            'active_page': 'users',
        },
    )


@router.get('/users/fragment', name='users_fragment')
async def users_fragment(q: str = '', page: int = Query(1, ge=1)):
    items, total, next_url = _user_page(page, q)
    return {
        'html': templates.get_template('_user_cards.html').render(users=items),
        'next_url': next_url,
        'total': total,
    }


@router.get('/users/{user_id}', name='user_detail')
async def user_detail(request: Request, user_id: int):
    from web.profile import build_profile_context
    from web.auth import read_admin_session

    context = build_profile_context(user_id, read_admin_session(request))
    if not context:
        raise HTTPException(status_code=404, detail='Игрок не найден')
    return templates.TemplateResponse(
        request=request,
        name='user_detail.html',
        context={**context, 'active_page': 'users'},
    )


@router.get('/characters', name='characters')
async def characters(request: Request, page: int = Query(1, ge=1)):
    total = count_characters()
    return templates.TemplateResponse(
        request=request,
        name='characters.html',
        context={
            'characters': list_characters(limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE),
            'pagination': _pagination(page, total), 'active_page': 'characters',
        },
    )


@router.get('/characters/{character_id}', name='character_detail')
async def character_detail(request: Request, character_id: int):
    character = get_public_character(character_id)
    if not character:
        raise HTTPException(status_code=404, detail='Персонаж не найден')
    tags = get_public_character_tags(character_id)
    tag_ids = [tag['id'] for tag in tags]
    return templates.TemplateResponse(
        request=request,
        name='character_detail.html',
        context={
            'character': character, 'tags': tags,
            'media_items': list_media(tag_ids=tag_ids, limit=4, single_tag_only=True) if tag_ids else [],
            'media_total': count_media(tag_ids=tag_ids, single_tag_only=True) if tag_ids else 0,
            'exclusive_tags': True, 'active_page': 'characters',
        },
    )


@router.get('/media/files/{usage_id}/thumbnail', name='media_thumbnail')
async def media_thumbnail(usage_id: int):
    from fastapi.responses import FileResponse
    from web.thumbnails import get_media_thumbnail

    item = get_public_media(usage_id)
    if not item or not item['media_file_id']:
        raise HTTPException(status_code=404, detail='Превью не найдено')
    try:
        path = await get_media_thumbnail(item['media_file_id'])
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail='Превью недоступно') from None
    return FileResponse(path, media_type='image/webp', headers={'Cache-Control': 'public, max-age=604800'})


@router.get('/media/files/{usage_id}', name='media_file')
async def media_file(usage_id: int):
    item = get_public_media(usage_id)
    if not item or not item['media_file_id']:
        raise HTTPException(status_code=404, detail='Файл не найден')
    return await get_media_store().get_response(item['media_file_id'], f'publication-{usage_id}')


@router.get('/media/embed/{usage_id}', name='media_embed')
async def media_embed(usage_id: int):
    item = get_public_media(usage_id)
    if not item or not item['media_url']:
        raise HTTPException(status_code=404, detail='Видео не найдено')
    try:
        embed = await resolve_video_embed(item['media_url'])
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail='Сервис видео временно недоступен') from exc
    if not embed or embed['resolve'] or not embed['url']:
        raise HTTPException(status_code=404, detail='Встроенный плеер недоступен')
    return {'url': embed['url']}


@router.get('/media/tierlists/{filename}', name='tierlist_character_image')
async def tierlist_character_image(filename: str):
    return get_media_store().get_local_response(f'local:{filename}')


@router.get('/media/characters/{character_id}', name='character_photo')
async def character_photo(character_id: int):
    character = get_public_character(character_id)
    if not character or not character['photo_file_id']:
        raise HTTPException(status_code=404, detail='Фото не найдено')
    if character['photo_file_id'].startswith('local:'):
        return get_media_store().get_local_response(character['photo_file_id'])
    return await get_media_store().get_response(
        character['photo_file_id'], f'character-{character_id}',
    )


@router.get('/media/users/{user_id}/avatar', name='user_avatar')
async def user_avatar(user_id: int):
    from datetime import datetime, timedelta, timezone

    avatar = get_user_avatar_data(user_id)
    if not avatar:
        raise HTTPException(status_code=404, detail='Игрок не найден')
    file_id = avatar['avatar_file_id']
    is_fresh = (
        avatar['avatar_updated_at']
        and datetime.now(timezone.utc) - avatar['avatar_updated_at'] < timedelta(hours=24)
    )
    if not file_id or not is_fresh:
        file_id = await get_media_store().get_profile_photo_file_id(avatar['tg_id'])
        if not file_id:
            raise HTTPException(status_code=404, detail='У игрока нет фото профиля')
        update_user_avatar(user_id, file_id)
    return await get_media_store().get_response(file_id, f'user-{user_id}-avatar')
