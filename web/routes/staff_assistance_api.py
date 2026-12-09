from fastapi import APIRouter, Depends, HTTPException, Request, Response

from database.assistance import (
    admin_cancel_help_request, admin_reassign_help_request, create_game_mode, list_admin_game_modes,
    list_admin_helpers, list_admin_help_requests, list_help_request_offers,
    set_game_mode_active, set_helper_admin_active,
)
from services.validation import MAX_NAME_LENGTH
from web.queries import list_games
from web.routes.admin import ASSISTANCE_STATUS_LABELS
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff/assistance')
PANEL_MANAGER = require_staff_permission('panel:manage')
ACTIVE_STATUSES = {'OPEN', 'SCHEDULING', 'CONFIRMING', 'ASSIGNED'}


def _mode(row):
    return {
        'id': row['id'], 'name': row['name'], 'isActive': row['is_active'],
        'gameCode': row['game_code'], 'gameName': row['game_name'], 'helperCount': row['helper_count'],
    }


def _helper(row):
    return {
        'id': row['id'], 'tag': row['tag'], 'isActive': row['is_active'],
        'isPaused': row['is_paused'], 'dmAvailable': row['dm_available'],
        'modes': row['modes'] or '', 'completedCount': row['completed_count'],
    }


def _request(row):
    return {
        'id': row['id'], 'requesterId': row['requester_user_id'],
        'requesterTag': row['requester_tag'], 'gameCode': row['game_code'],
        'gameName': row['game_name'], 'modeName': row['mode_name'],
        'helperId': row['assigned_helper_id'], 'helperTag': row['helper_tag'],
        'status': row['status'],
        'scheduledFor': row['scheduled_for'].isoformat() if row['scheduled_for'] else None,
        'createdAt': row['created_at'].isoformat(),
        'canCancel': row['status'] in ACTIVE_STATUSES,
    }


def _error(exc):
    return HTTPException(status_code=404 if 'не найден' in str(exc) else 400, detail=str(exc))


@router.get('')
def staff_assistance(response: Response, status: str = '', game: str = '', _=Depends(PANEL_MANAGER)):
    if status and status not in ASSISTANCE_STATUS_LABELS:
        raise HTTPException(status_code=400, detail='Неизвестный статус заявки')
    response.headers['Cache-Control'] = 'no-store'
    return {
        'games': list_games(), 'modes': [_mode(row) for row in list_admin_game_modes()],
        'helpers': [_helper(row) for row in list_admin_helpers()],
        'requests': [_request(row) for row in list_admin_help_requests(status, game)],
        'statusLabels': ASSISTANCE_STATUS_LABELS,
    }


@router.post('/modes', status_code=201)
async def staff_mode_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    name = str(payload.get('name', '')).strip()
    try:
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise ValueError(f'Название должно содержать от 1 до {MAX_NAME_LENGTH} символов')
        mode_id = create_game_mode(
            None, str(payload.get('gameCode', '')), name,
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': mode_id, 'name': name}


@router.patch('/modes/{mode_id}/active')
async def staff_mode_active(mode_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        active = bool((await request.json()).get('active'))
        set_game_mode_active(None, mode_id, active, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': mode_id, 'isActive': active}


@router.patch('/helpers/{user_id}/active')
async def staff_helper_active(user_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        active = bool((await request.json()).get('active'))
        set_helper_admin_active(None, user_id, active, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': user_id, 'isActive': active}


@router.get('/requests/{request_id}')
def staff_help_request_detail(request_id: int, response: Response, _=Depends(PANEL_MANAGER)):
    from database.assistance import get_help_request

    row = get_help_request(request_id)
    if not row:
        raise HTTPException(status_code=404, detail='Заявка не найдена')
    response.headers['Cache-Control'] = 'no-store'
    return {
        'request': {
            **_request(row),
            'updatedAt': row['updated_at'].isoformat(),
            'expiresAt': row['expires_at'].isoformat() if row['expires_at'] else None,
        },
        'offers': [
            {
                'id': offer['id'], 'helperId': offer['helper_user_id'],
                'helperTag': offer['helper_tag'], 'status': offer['status'],
                'createdAt': offer['created_at'].isoformat(),
                'respondedAt': offer['responded_at'].isoformat() if offer['responded_at'] else None,
            }
            for offer in list_help_request_offers(request_id)
        ],
    }


@router.post('/requests/{request_id}/helper')
async def staff_help_request_reassign(request_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        row = admin_reassign_help_request(
            None, request_id, int(payload.get('helperUserId')),
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': row['id'], 'helperId': row['assigned_helper_id'], 'status': row['status']}


@router.post('/requests/{request_id}/cancel')
async def staff_request_cancel(request_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        admin_cancel_help_request(None, request_id, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': request_id, 'status': 'CANCELLED'}
