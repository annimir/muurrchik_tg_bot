from fastapi import APIRouter, Depends, HTTPException, Request, Response

from database.calendar import (
    create_calendar_event, delete_calendar_event, get_calendar_event,
    list_admin_calendar_events, update_calendar_event,
)
from web.queries import list_games
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff/calendar')
PANEL_MANAGER = require_staff_permission('panel:manage')


def _stream(row):
    return {
        'id': row['id'], 'title': row['title'], 'description': row['description'],
        'gameCode': row['game_code'], 'gameName': row.get('game_name'),
        'startDate': row['start_date'].isoformat(), 'endDate': row['end_date'].isoformat(),
        'url': row['url'] or '',
    }


def _get_stream(event_id):
    row = get_calendar_event(event_id)
    if not row or row['event_type'] != 'stream':
        raise HTTPException(status_code=404, detail='Стрим не найден')
    return row


async def _payload(request):
    payload = await request.json()
    return (
        str(payload.get('gameCode', '')), str(payload.get('title', '')),
        str(payload.get('description', '')), str(payload.get('startDate', '')),
        str(payload.get('endDate', '')), str(payload.get('url', '')),
    )


@router.get('/streams')
def staff_stream_list(response: Response, _=Depends(PANEL_MANAGER)):
    response.headers['Cache-Control'] = 'no-store'
    return {
        'streams': [
            _stream(row) for row in list_admin_calendar_events()
            if row['event_type'] == 'stream'
        ],
        'games': list_games(),
    }


@router.post('/streams', status_code=201)
async def staff_stream_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    game_code, title, description, start_date, end_date, url = await _payload(request)
    try:
        row = create_calendar_event(
            None, game_code, title, description, 'stream', start_date, end_date, url,
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _stream(row)


@router.patch('/streams/{event_id}')
async def staff_stream_update(event_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    _get_stream(event_id)
    game_code, title, description, start_date, end_date, url = await _payload(request)
    try:
        row = update_calendar_event(
            None, event_id, game_code, title, description, 'stream', start_date, end_date, url,
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _stream(row)


@router.delete('/streams/{event_id}')
async def staff_stream_delete(event_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    _get_stream(event_id)
    try:
        delete_calendar_event(None, event_id, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return {'deleted': True}
