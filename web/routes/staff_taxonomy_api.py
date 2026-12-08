from fastapi import APIRouter, Depends, HTTPException, Request, Response

from services.validation import MAX_NAME_LENGTH
from web.queries import (
    add_admin_character_affiliation, add_admin_tag_alias, create_admin_affiliation,
    delete_admin_affiliation, delete_admin_tag, delete_admin_tag_alias, get_admin_character,
    get_admin_tag, get_admin_tag_character_links, list_admin_affiliations,
    list_admin_character_affiliations, list_admin_character_tag_links, list_admin_tags,
    remove_admin_character_affiliation, update_admin_affiliation, update_admin_tag_status,
)
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff')
PANEL_MANAGER = require_staff_permission('panel:manage')


def _tag(row):
    return {
        'id': row['id'], 'name': row['name'], 'status': row['status'],
        'aliases': row['aliases'], 'usages': row['usages'], 'subscriptions': row['subscriptions'],
    }


def _affiliation(row):
    return {
        'id': row['id'], 'name': row['name'], 'parentId': row['parent_id'],
        'parentName': row.get('parent_name'), 'characterCount': row.get('character_count', 0),
    }


def _tag_character(row):
    return {
        'id': row['id'], 'name': row['name'], 'ownerTag': row['owner_tag'],
        'tagNames': row.get('tag_names'), 'aliasId': row.get('alias_id'),
        'linkType': row.get('link_type'),
    }


def _affiliation_character(row):
    return {
        'id': row['id'], 'name': row['name'], 'ownerTag': row['owner_tag'],
        'affiliationNames': row['affiliation_names'], 'memberships': row['memberships'],
    }


def _error(exc):
    return HTTPException(status_code=404 if 'не найден' in str(exc) else 400, detail=str(exc))


def _name(value, label='Название'):
    value = str(value).strip()
    if not 1 <= len(value) <= MAX_NAME_LENGTH:
        raise ValueError(f'{label} должно содержать от 1 до {MAX_NAME_LENGTH} символов')
    return value


@router.get('/tags')
def staff_tags(response: Response, q: str = '', status: str = '', character_q: str = '', _=Depends(PANEL_MANAGER)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return {
            'tags': [_tag(row) for row in list_admin_tags(q, status)],
            'tagOptions': [_tag(row) for row in list_admin_tags(status='ACTIVE')],
            'characters': [_tag_character(row) for row in list_admin_character_tag_links(character_q)],
        }
    except ValueError as exc:
        raise _error(exc) from None


@router.get('/tags/{tag_id}')
def staff_tag_detail(tag_id: int, _=Depends(PANEL_MANAGER)):
    row = get_admin_tag(tag_id)
    if not row:
        raise HTTPException(status_code=404, detail='Тег не найден')
    return {'tag': _tag(row), 'characters': [_tag_character(item) for item in get_admin_tag_character_links(tag_id)]}


@router.patch('/tags/{tag_id}/status')
async def staff_tag_status(tag_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        update_admin_tag_status(
            None, tag_id, str((await request.json()).get('status', '')),
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return staff_tag_detail(tag_id, session)


@router.delete('/tags/{tag_id}')
async def staff_tag_delete(tag_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        delete_admin_tag(None, tag_id, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'deleted': True}


@router.post('/tags/aliases', status_code=201)
async def staff_tag_alias_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        alias = _name(payload.get('alias', ''), 'Алиас')
        row = add_admin_tag_alias(
            None, int(payload.get('tagId')), alias, staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': row['id'], 'alias': alias}


@router.delete('/tags/aliases/{alias_id}')
async def staff_tag_alias_delete(alias_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        delete_admin_tag_alias(None, alias_id, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'deleted': True}


@router.post('/tags/characters', status_code=201)
async def staff_tag_character_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        character_id = int(payload.get('characterId'))
        row = add_admin_tag_alias(
            None, int(payload.get('tagId')), '', character_id=character_id,
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': row['id'], 'alias': get_admin_character(character_id)['name']}


@router.get('/affiliations')
def staff_affiliations(response: Response, q: str = '', character_q: str = '', _=Depends(PANEL_MANAGER)):
    response.headers['Cache-Control'] = 'no-store'
    return {
        'affiliations': [_affiliation(row) for row in list_admin_affiliations(q)],
        'options': [_affiliation(row) for row in list_admin_affiliations()],
        'characters': [_affiliation_character(row) for row in list_admin_character_affiliations(character_q)],
    }


@router.post('/affiliations', status_code=201)
async def staff_affiliation_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        name = _name(payload.get('name', ''))
        parent_id = payload.get('parentId') or None
        row = create_admin_affiliation(
            None, name, parent_id, staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': row['id'], 'name': name, 'parentId': parent_id}


@router.patch('/affiliations/{affiliation_id}')
async def staff_affiliation_update(affiliation_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        name = _name(payload.get('name', ''))
        parent_id = payload.get('parentId') or None
        update_admin_affiliation(
            None, affiliation_id, name, parent_id, staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': affiliation_id, 'name': name, 'parentId': parent_id}


@router.delete('/affiliations/{affiliation_id}')
async def staff_affiliation_delete(affiliation_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        delete_admin_affiliation(None, affiliation_id, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'deleted': True}


@router.post('/affiliations/characters', status_code=201)
async def staff_affiliation_assign(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        add_admin_character_affiliation(
            None, int(payload.get('characterId')), int(payload.get('affiliationId')),
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'assigned': True}


@router.delete('/affiliations/characters/{character_id}/{affiliation_id}')
async def staff_affiliation_unassign(
    character_id: int, affiliation_id: int, request: Request, session=Depends(PANEL_MANAGER),
):
    await staff_csrf_protect(request)
    try:
        remove_admin_character_affiliation(
            None, character_id, affiliation_id, staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'deleted': True}
