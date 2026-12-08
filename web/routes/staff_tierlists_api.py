from fastapi import APIRouter, Depends, HTTPException, Request, Response

from config.config import config
from database.staff_tierlists import (
    delete_staff_tier_list, get_staff_tier_list, list_staff_tier_lists, update_staff_tier_list,
)
from database.tierlists import TierListConflictError
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff/tierlists')
TIERLIST_MODERATOR = require_staff_permission('tierlists:moderate')


def _image(path):
    return f'{config.web_public_base_url.rstrip("/")}{path}' if path and path.startswith('/') else path


def _preview_rows(rows):
    return [
        {
            'code': row['code'],
            'characters': [{**character, 'image': _image(character['image'])} for character in row['characters']],
        }
        for row in rows
    ]


def _summary(tier_list):
    return {
        'id': tier_list['id'], 'title': tier_list['title'], 'authorNote': tier_list['author_note'] or '',
        'version': tier_list['lock_version'], 'updatedAt': tier_list['updated_at'].isoformat(),
        'createdAt': tier_list['created_at'].isoformat(),
        'owner': {'id': str(tier_list['owner_id']), 'tag': tier_list['owner_tag']},
        'gameNames': tier_list['game_names'], 'gameCodes': tier_list['game_codes'],
        'rankedCount': tier_list['ranked_count'], 'totalCount': tier_list['total_count'],
        'previewRows': _preview_rows(tier_list['preview_rows']),
    }


def _detail(tier_list):
    return {
        'id': tier_list['id'], 'title': tier_list['title'], 'authorNote': tier_list['author_note'] or '',
        'version': tier_list['lock_version'], 'owner': {
            'id': str(tier_list['user_id']), 'tag': tier_list['owner_tag'],
        },
        'gameCodes': tier_list['game_codes'], 'gameNames': tier_list['game_names'],
        'entries': tier_list['entries'], 'tierDescriptions': tier_list['tier_descriptions'],
    }


@router.get('')
def staff_tierlists_list(response: Response, _=Depends(TIERLIST_MODERATOR)):
    response.headers['Cache-Control'] = 'no-store'
    return [_summary(tier_list) for tier_list in list_staff_tier_lists()]


@router.get('/{tier_list_id}')
def staff_tierlist_detail(tier_list_id: int, _=Depends(TIERLIST_MODERATOR)):
    tier_list = get_staff_tier_list(tier_list_id)
    if not tier_list:
        raise HTTPException(status_code=404, detail='Тирлист не найден')
    return _detail(tier_list)


@router.patch('/{tier_list_id}')
async def staff_tierlist_update(tier_list_id: int, request: Request, session=Depends(TIERLIST_MODERATOR)):
    await staff_csrf_protect(request)
    payload = await request.json()
    entries = payload.get('entries')
    descriptions = payload.get('tier_descriptions')
    if not isinstance(entries, list):
        raise HTTPException(status_code=400, detail='Некорректная раскладка')
    try:
        tier_list = update_staff_tier_list(
            session['account_id'], tier_list_id, str(payload.get('title', '')),
            payload.get('games', []), entries, int(payload.get('version', 0)),
            descriptions, str(payload.get('author_note', '')),
        )
    except TierListConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _detail(tier_list)


@router.delete('/{tier_list_id}')
async def staff_tierlist_delete(tier_list_id: int, request: Request, session=Depends(TIERLIST_MODERATOR)):
    await staff_csrf_protect(request)
    try:
        delete_staff_tier_list(session['account_id'], tier_list_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {'deleted': True}
