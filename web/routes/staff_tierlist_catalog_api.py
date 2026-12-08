import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile

from config.config import config
from database.staff_tierlists import (
    delete_staff_tierlist_character, save_staff_tierlist_catalog, save_staff_tierlist_character,
)
from services import tierlist_catalog as catalog
from web.media import get_media_store
from web.queries import list_games
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff/tierlist-catalog')
TIERLIST_MODERATOR = require_staff_permission('tierlists:moderate')


def _absolute_image(path):
    if path and path.startswith('/'):
        return f'{config.web_public_base_url.rstrip("/")}{path}'
    return path


def _character(character):
    return {**character, 'image': _absolute_image(character['image'])}


def _local_file_id(image):
    if image.startswith('/media/tierlists/'):
        return f'local:{image.removeprefix("/media/tierlists/")}'
    return None


def _cleanup_images(images, remaining_images):
    for image in set(images) - set(remaining_images):
        file_id = _local_file_id(image)
        if file_id:
            get_media_store().delete_local(file_id)


async def _apply_upload(payload, photo):
    if not photo or not photo.filename:
        return None
    saved = await get_media_store().save_upload(photo)
    payload['image'] = f'/media/tierlists/{saved.removeprefix("local:")}'
    return saved


def _json_error(exc):
    return f'Ошибка JSON: строка {exc.lineno}, колонка {exc.colno}: {exc.msg}'


@router.get('')
def staff_catalog_list(response: Response, _=Depends(TIERLIST_MODERATOR)):
    characters = catalog.list_tierlist_characters()
    response.headers['Cache-Control'] = 'no-store'
    return {
        'characters': [_character(character) for character in characters],
        'version': catalog.tierlist_catalog_version(characters),
        'games': list_games(),
    }


@router.get('/json')
def staff_catalog_json(response: Response, _=Depends(TIERLIST_MODERATOR)):
    characters = catalog.list_tierlist_characters()
    response.headers['Cache-Control'] = 'no-store'
    return {
        'json': catalog.tierlist_catalog_json(characters),
        'version': catalog.tierlist_catalog_version(characters),
    }


@router.put('/json')
async def staff_catalog_json_save(request: Request, session=Depends(TIERLIST_MODERATOR)):
    await staff_csrf_protect(request)
    payload = await request.json()
    previous = catalog.list_tierlist_characters()
    try:
        characters_payload = json.loads(str(payload.get('characters_json', '')))
        characters = save_staff_tierlist_catalog(
            session['account_id'], characters_payload, str(payload.get('version', '')),
        )
        _cleanup_images(
            [character['image'] for character in previous],
            [character['image'] for character in characters],
        )
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=_json_error(exc)) from exc
    except catalog.TierListCatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {'characters': [_character(character) for character in characters]}


@router.get('/{character_id}')
def staff_catalog_detail(character_id: str, _=Depends(TIERLIST_MODERATOR)):
    record = catalog.get_tierlist_character_record(character_id)
    if not record:
        raise HTTPException(status_code=404, detail='Персонаж не найден')
    character = catalog._with_birthday(record)
    return {'character': _character(character), 'version': record['lock_version']}


@router.post('', status_code=201)
async def staff_catalog_create(
    request: Request, character_json: str = Form(...), photo: UploadFile | None = File(None),
    session=Depends(TIERLIST_MODERATOR),
):
    await staff_csrf_protect(request)
    saved_photo = None
    try:
        payload = json.loads(character_json)
        if not isinstance(payload, dict):
            raise ValueError('Персонаж должен быть JSON-объектом')
        saved_photo = await _apply_upload(payload, photo)
        character = save_staff_tierlist_character(session['account_id'], '', payload)
    except json.JSONDecodeError as exc:
        error = _json_error(exc)
    except ValueError as exc:
        error = str(exc)
    else:
        return _character(character)
    if saved_photo:
        get_media_store().delete_local(saved_photo)
    raise HTTPException(status_code=400, detail=error)


@router.patch('/{character_id}')
async def staff_catalog_update(
    character_id: str, request: Request, character_json: str = Form(...),
    version: int = Form(...), photo: UploadFile | None = File(None),
    session=Depends(TIERLIST_MODERATOR),
):
    await staff_csrf_protect(request)
    current = catalog.get_tierlist_character_record(character_id)
    if not current:
        raise HTTPException(status_code=404, detail='Персонаж не найден')
    saved_photo = None
    try:
        payload = json.loads(character_json)
        if not isinstance(payload, dict):
            raise ValueError('Персонаж должен быть JSON-объектом')
        saved_photo = await _apply_upload(payload, photo)
        character = save_staff_tierlist_character(
            session['account_id'], character_id, payload, version,
        )
    except json.JSONDecodeError as exc:
        error = _json_error(exc)
        status = 400
    except catalog.TierListCatalogConflictError as exc:
        error = str(exc)
        status = 409
    except ValueError as exc:
        error = str(exc)
        status = 400
    else:
        _cleanup_images(
            [current['data']['image']],
            [item['image'] for item in catalog.list_tierlist_characters()],
        )
        return _character(character)
    if saved_photo:
        get_media_store().delete_local(saved_photo)
    raise HTTPException(status_code=status, detail=error)


@router.delete('/{character_id}')
async def staff_catalog_delete(character_id: str, request: Request, session=Depends(TIERLIST_MODERATOR)):
    await staff_csrf_protect(request)
    try:
        character = delete_staff_tierlist_character(session['account_id'], character_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    _cleanup_images(
        [character['image']], [item['image'] for item in catalog.list_tierlist_characters()],
    )
    return {'deleted': True}
