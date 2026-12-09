from datetime import date
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile

from config.config import config
from database.queries import get_all_positions, get_user_titles
from services.character_catalog import get_catalog_character, list_catalog_options
from services.validation import MAX_NAME_LENGTH, MAX_TEXT_LENGTH
from web.media import get_media_store
from web.queries import (
    ConcurrentEditError, add_admin_user_title, assign_character, count_characters, create_admin_position,
    create_character, delete_admin_position, delete_admin_user_title, delete_character,
    get_admin_character, get_admin_player, get_public_user_characters, list_admin_players,
    list_admin_users, list_characters, list_games, update_admin_player, update_admin_position,
    update_character_with_assignment,
)
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff')
PANEL_MANAGER = require_staff_permission('panel:manage')


def _absolute_media(path):
    if path and path.startswith('/'):
        return f'{config.web_public_base_url.rstrip("/")}{path}'
    return path


def _player_summary(row):
    return {
        'id': row['id'], 'tag': row['tag'], 'chatPosition': row['chat_position'] or '',
        'bio': row['bio'] or '', 'titles': row['titles'] or '',
        'gameNames': row['game_names'] or '',
        'birthday': f'{row["day"]:02d}.{row["month"]:02d}' if row['day'] else '',
    }


def _player(row):
    return {
        'id': row['id'], 'tag': row['tag'], 'chatPosition': row['chat_position'] or '',
        'bio': row['bio'] or '', 'gameCodes': row['game_codes'], 'version': row['lock_version'],
        'birthday': f'{row["day"]:02d}.{row["month"]:02d}' if row['day'] else '',
    }


def _character_summary(row):
    return {
        'id': row['id'], 'name': row['name'], 'description': row['description'] or '',
        'isPrimary': row['is_primary'], 'catalogId': row['catalog_id'],
        'gameCode': row['game_code'], 'gameName': row['game_name'],
        'birthMonth': row['birth_month'], 'birthDay': row['birth_day'],
        'position': row['position_name'],
        'affiliations': [value.strip() for value in (row['affiliation_name'] or '').split(',') if value.strip()],
        'owner': {'id': row['owner_id'], 'tag': row['owner_tag']},
        'photo': _absolute_media(f'/media/characters/{row["id"]}') if row['photo_file_id'] else _absolute_media(row['catalog_image']),
        'photoPositionX': row['photo_position_x'], 'photoPositionY': row['photo_position_y'],
    }


def _character_detail(row):
    return {
        'id': row['id'], 'ownerUserId': row['owner_user_id'], 'name': row['name'],
        'catalogId': row['catalog_id'], 'description': row['description'] or '',
        'wikiUrl': row['wiki_url'] or '', 'positionId': row['position_id'],
        'isPrimary': row['is_primary'], 'version': row['lock_version'],
        'photo': _absolute_media(f'/media/characters/{row["id"]}') if row['photo_file_id'] else None,
        'photoPositionX': row['photo_position_x'], 'photoPositionY': row['photo_position_y'],
    }


def _catalog_option(row):
    return {
        'id': row['id'], 'name': row['name'], 'gameCode': row['game_code'],
        'gameName': row['game_name'], 'image': _absolute_media(row['image']),
    }


def _catalog_options(search=''):
    return [_catalog_option(row) for row in list_catalog_options(search=search, limit=30)]


def _character_options():
    return {'owners': list_admin_users(), 'catalog': _catalog_options(), 'positions': get_all_positions()}


def _birthday(value):
    value = value.strip()
    if not value:
        return None
    try:
        day_text, month_text = value.split('.')
        parsed = date(2000, int(month_text), int(day_text))
    except (TypeError, ValueError):
        raise ValueError('Укажите день рождения в формате ДД.ММ') from None
    return {'day': parsed.day, 'month': parsed.month, 'year': None}


def _optional_position(value):
    if value in {None, ''}:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError('Выбрана неизвестная должность') from None


def _validate_card(name, description, wiki_url, position_x, position_y):
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        raise ValueError(f'Имя должно содержать от 1 до {MAX_NAME_LENGTH} символов')
    if len(description) > MAX_TEXT_LENGTH:
        raise ValueError(f'Описание не должно превышать {MAX_TEXT_LENGTH} символов')
    if wiki_url and (urlparse(wiki_url).scheme not in {'http', 'https'} or len(wiki_url) > 2048):
        raise ValueError('Укажите корректную ссылку HTTP или HTTPS')
    if not 0 <= position_x <= 100 or not 0 <= position_y <= 100:
        raise ValueError('Положение миниатюры должно быть в диапазоне от 0 до 100')


def _error(exc):
    if isinstance(exc, ConcurrentEditError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=404 if 'не найден' in str(exc) else 400, detail=str(exc))


@router.get('/players')
def staff_players(response: Response, _=Depends(PANEL_MANAGER)):
    response.headers['Cache-Control'] = 'no-store'
    return {'players': [_player_summary(row) for row in list_admin_players()], 'games': list_games()}


@router.get('/players/{user_id}')
def staff_player_detail(user_id: int, _=Depends(PANEL_MANAGER)):
    row = get_admin_player(user_id)
    if not row:
        raise HTTPException(status_code=404, detail='Игрок не найден')
    return {
        'player': _player(row), 'games': list_games(), 'titles': get_user_titles(user_id),
        'characters': [_character_summary(item) for item in get_public_user_characters(user_id)],
    }


@router.patch('/players/{user_id}')
async def staff_player_update(user_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    bio = str(payload.get('bio', '')).strip()
    chat_position = str(payload.get('chatPosition', '')).strip()
    try:
        if len(bio) > MAX_TEXT_LENGTH:
            raise ValueError(f'Информация не должна превышать {MAX_TEXT_LENGTH} символов')
        if len(chat_position) > MAX_NAME_LENGTH:
            raise ValueError(f'Должность не должна превышать {MAX_NAME_LENGTH} символов')
        update_admin_player(
            None, user_id, bio, _birthday(str(payload.get('birthday', ''))),
            payload.get('gameCodes', []), chat_position, int(payload.get('version', 0)),
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return staff_player_detail(user_id, session)


@router.post('/players/{user_id}/titles', status_code=201)
async def staff_player_title_create(user_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    name = str(payload.get('name', '')).strip()
    try:
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise ValueError(f'Титул должен содержать от 1 до {MAX_NAME_LENGTH} символов')
        title_id = add_admin_user_title(
            None, user_id, name, staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': title_id, 'name': name}


@router.delete('/players/{user_id}/titles/{title_id}')
async def staff_player_title_delete(
    user_id: int, title_id: int, request: Request, session=Depends(PANEL_MANAGER),
):
    await staff_csrf_protect(request)
    try:
        delete_admin_user_title(
            None, user_id, title_id, staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'deleted': True}


@router.get('/characters')
def staff_characters(response: Response, q: str = '', page: int = 1, page_size: int = 25, _=Depends(PANEL_MANAGER)):
    if page < 1 or page_size not in {10, 25, 50, 100}:
        raise HTTPException(status_code=400, detail='Некорректные параметры страницы')
    total = count_characters(q)
    pages = max(1, (total + page_size - 1) // page_size)
    if page > pages:
        raise HTTPException(status_code=404, detail='Страница не найдена')
    response.headers['Cache-Control'] = 'no-store'
    return {
        'characters': [
            _character_summary(row)
            for row in list_characters(limit=page_size, offset=(page - 1) * page_size, search=q)
        ],
        'total': total, 'page': page, 'pages': pages, 'pageSize': page_size,
    }


@router.get('/characters/options')
def staff_character_options(_=Depends(PANEL_MANAGER)):
    return _character_options()


@router.get('/characters/catalog-options')
def staff_character_catalog_options(q: str = '', _=Depends(PANEL_MANAGER)):
    return {'options': _catalog_options(q)}


@router.get('/characters/catalog-options/{character_id}')
def staff_character_catalog_option(character_id: str, _=Depends(PANEL_MANAGER)):
    row = get_catalog_character(character_id)
    if not row:
        raise HTTPException(status_code=404, detail='Канонический персонаж не найден')
    return _catalog_option(row)


@router.get('/characters/{character_id}')
def staff_character_detail(character_id: int, _=Depends(PANEL_MANAGER)):
    row = get_admin_character(character_id)
    if not row:
        raise HTTPException(status_code=404, detail='Персонаж не найден')
    return {
        'character': _character_detail(row), 'owners': list_admin_users(),
        'catalog': [_catalog_option(get_catalog_character(row['catalog_id']))] if row['catalog_id'] else [],
        'positions': get_all_positions(),
    }


@router.post('/characters', status_code=201)
async def staff_character_create(
    request: Request, owner_user_id: int = Form(...), name: str = Form(...),
    catalog_id: str = Form(...), description: str = Form(''), position_id: str = Form(''),
    wiki_url: str = Form(''), is_primary: bool = Form(False),
    photo: UploadFile | None = File(None), session=Depends(PANEL_MANAGER),
):
    await staff_csrf_protect(request)
    name = name.strip()
    description = description.strip()
    wiki_url = wiki_url.strip()
    saved_photo = None
    try:
        _validate_card(name, description, wiki_url, 50, 50)
        if not catalog_id:
            raise ValueError('Выберите канонического персонажа')
        if photo and photo.filename:
            saved_photo = await get_media_store().save_upload(photo)
        character_id = create_character(
            None, owner_user_id, name, None, description or None, is_primary,
            _optional_position(position_id), wiki_url or None, saved_photo, catalog_id,
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        if saved_photo:
            get_media_store().delete_local(saved_photo)
        raise _error(exc) from None
    return staff_character_detail(character_id, session)


@router.patch('/characters/{character_id}')
async def staff_character_update(
    character_id: int, request: Request, name: str = Form(...), catalog_id: str = Form(...),
    description: str = Form(''), wiki_url: str = Form(''), position_id: str = Form(''),
    version: int = Form(...), photo_position_x: int = Form(50), photo_position_y: int = Form(50),
    remove_photo: bool = Form(False), photo: UploadFile | None = File(None),
    owner_user_id: int | None = Form(None), is_primary: bool | None = Form(None),
    session=Depends(PANEL_MANAGER),
):
    await staff_csrf_protect(request)
    current = get_admin_character(character_id)
    if not current:
        raise HTTPException(status_code=404, detail='Персонаж не найден')
    name = name.strip()
    description = description.strip()
    wiki_url = wiki_url.strip()
    saved_photo = None
    try:
        _validate_card(name, description, wiki_url, photo_position_x, photo_position_y)
        if not catalog_id:
            raise ValueError('Выберите канонического персонажа')
        new_photo = current['photo_file_id']
        if remove_photo:
            new_photo = None
        elif photo and photo.filename:
            saved_photo = await get_media_store().save_upload(photo)
            new_photo = saved_photo
        update_character_with_assignment(
            None, character_id, name,
            current['owner_user_id'] if owner_user_id is None else owner_user_id,
            current['is_primary'] if is_primary is None else is_primary,
            current['birth_date'], description or None,
            wiki_url or None, _optional_position(position_id), version, new_photo,
            photo_position_x, photo_position_y, catalog_id,
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        if saved_photo:
            get_media_store().delete_local(saved_photo)
        raise _error(exc) from None
    if new_photo != current['photo_file_id']:
        get_media_store().delete_local(current['photo_file_id'])
    return staff_character_detail(character_id, session)


@router.patch('/characters/{character_id}/assign')
async def staff_character_assign(character_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        assign_character(
            None, character_id, int(payload.get('ownerUserId')), bool(payload.get('isPrimary')),
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return staff_character_detail(character_id, session)


@router.delete('/characters/{character_id}')
async def staff_character_delete(character_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    current = get_admin_character(character_id)
    try:
        delete_character(None, character_id, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    if current:
        get_media_store().delete_local(current['photo_file_id'])
    return {'deleted': True}


@router.get('/positions')
def staff_positions(_=Depends(PANEL_MANAGER)):
    return get_all_positions()


@router.post('/positions', status_code=201)
async def staff_position_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    name = str((await request.json()).get('name', '')).strip()
    try:
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise ValueError(f'Название должно содержать от 1 до {MAX_NAME_LENGTH} символов')
        position_id = create_admin_position(None, name, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': position_id, 'name': name}


@router.patch('/positions/{position_id}')
async def staff_position_update(position_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    name = str((await request.json()).get('name', '')).strip()
    try:
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise ValueError(f'Название должно содержать от 1 до {MAX_NAME_LENGTH} символов')
        update_admin_position(None, position_id, name, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': position_id, 'name': name}


@router.delete('/positions/{position_id}')
async def staff_position_delete(position_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        delete_admin_position(None, position_id, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'deleted': True}
