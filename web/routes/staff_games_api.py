from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg2 import IntegrityError

from services.games import AUTOMATIC_CALENDAR_GAME_CODES, slugify_game_name
from services.validation import MAX_NAME_LENGTH
from web.queries import (
    GameDeleteConflictError, create_admin_game, delete_admin_game, list_admin_game_dependencies,
    list_admin_games,
)
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff/games')
PANEL_MANAGER = require_staff_permission('panel:manage')


def _game(row, dependencies):
    values = {
        'players': dependencies['players'], 'calendarEvents': dependencies['calendar_events'],
        'calendarActivities': dependencies['calendar_activities'], 'tierlists': dependencies['tierlists'],
        'assistanceModes': dependencies['assistance_modes'], 'catalogCharacters': dependencies['catalog_characters'],
    }
    used = {key: value for key, value in values.items() if value}
    can_delete = row['code'] not in AUTOMATIC_CALENDAR_GAME_CODES and not used
    return {
        'code': row['code'], 'name': row['name'], 'userCount': row['user_count'],
        'dependencies': used, 'canDelete': can_delete,
        'deleteReason': '' if can_delete else (
            'Игра подключена к автоматическому календарю'
            if row['code'] in AUTOMATIC_CALENDAR_GAME_CODES
            else 'Сначала удалите или перенесите связанные записи'
        ),
    }


@router.get('')
def staff_games(response: Response, _=Depends(PANEL_MANAGER)):
    response.headers['Cache-Control'] = 'no-store'
    dependencies = {
        row['code']: row for row in list_admin_game_dependencies()
    }
    return {
        'games': [_game(row, dependencies[row['code']]) for row in list_admin_games()],
        'automaticCalendarGames': sorted(AUTOMATIC_CALENDAR_GAME_CODES),
    }


@router.post('', status_code=201)
async def staff_game_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    name = str((await request.json()).get('name', '')).strip()
    try:
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise ValueError(f'Название должно содержать от 1 до {MAX_NAME_LENGTH} символов')
        code = create_admin_game(
            None, name, slugify_game_name(name), staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {'code': code, 'name': name}


@router.delete('/{code}')
async def staff_game_delete(code: str, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        delete_admin_game(None, code, staff_account_id=session['account_id'])
    except GameDeleteConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except IntegrityError:
        raise HTTPException(
            status_code=400,
            detail='Игра используется в каталоге или других разделах. Сначала удалите эти связи.',
        ) from None
    return {'deleted': True}
