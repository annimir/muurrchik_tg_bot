from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from config.config import config
from database.queries import get_user_by_tg_id
from database.wish_rewards import get_wish_reward_summary
from database.wishes import (
    WISH_GAME_CODES, get_or_create_current_wish_event, get_participant, get_recent_drops,
    get_wish_participant_stats, list_wish_banners, list_wish_items, list_wish_winners, perform_wishes,
)
from web.auth import csrf_protect_json, read_admin_session

router = APIRouter(prefix='/api/auth/wishes')


def _session(request):
    session = read_admin_session(request)
    if not session:
        raise HTTPException(status_code=401, detail='Требуется вход')
    return session


def _game_code(value):
    game_code = str(value or 'genshin')
    if game_code not in WISH_GAME_CODES:
        raise HTTPException(status_code=400, detail='Эта игра не поддерживает молитвы')
    return game_code


def _media(path):
    if path and path.startswith('/'):
        return f'{config.web_public_base_url.rstrip("/")}{path}'
    return path


def _item(row):
    return {
        'id': row['id'], 'catalogId': row['catalog_id'], 'name': row['name'],
        'displayName': row['display_name'] or row['name'], 'rarity': row['rarity'],
        'itemType': row['item_type'], 'featured': row['featured'],
        'imageUrl': _media(row['image_url']), 'sortOrder': row['sort_order'],
    }


def _overview(user, game_code):
    event = get_or_create_current_wish_event(game_code)
    participant = get_participant(event['id'], user['id'])
    balance = participant or {
        'remaining': event['pull_allowance'], 'bonus_earned': 0,
        'pity5': 0, 'pity4': 0, 'featured5_guaranteed': False,
        'featured4_guaranteed': False, 'radiance_streak': 0,
    }
    banners = []
    for banner in list_wish_banners(event['id'], active_only=True):
        source = None
        if banner['source_provider'] and banner['source_event_id']:
            source = {
                'provider': banner['source_provider'], 'eventId': banner['source_event_id'],
                'snapshot': banner['source_data'],
            }
        banners.append({
            'id': banner['id'], 'eventId': event['id'], 'name': banner['name'],
            'isActive': banner['is_active'], 'sortOrder': banner['sort_order'],
            'mode': banner['mode'], 'startsAt': banner['starts_at'].isoformat() if banner['starts_at'] else None,
            'endsAt': banner['ends_at'].isoformat() if banner['ends_at'] else None,
            'source': source, 'items': [_item(row) for row in list_wish_items(banner['id'])],
        })
    return {
        'event': {
            'id': event['id'], 'gameCode': game_code, 'period': event['period'],
            'status': event['status'], 'pullAllowance': event['pull_allowance'],
        },
        'balance': {
            'gameCode': game_code, 'remaining': balance['remaining'],
            'bonusEarned': balance['bonus_earned'], 'pity5': balance['pity5'], 'pity4': balance['pity4'],
            'featured5Guaranteed': balance['featured5_guaranteed'],
            'featured4Guaranteed': balance['featured4_guaranteed'],
            'radianceStreak': balance['radiance_streak'],
        },
        'banners': banners,
        'recentDrops': [
            {
                'id': row['id'], 'itemName': row['item_name'], 'rarity': row['rarity'],
                'itemType': row['item_type'], 'featured': row['featured'], 'radiant': row['radiant'],
                'pullNumber': row['pull_number'], 'createdAt': row['created_at'].isoformat(),
            }
            for row in get_recent_drops(event['id'], user['id'])
        ],
        'rewardSummary': get_wish_reward_summary(event['id'], user['id']),
        'winners': [
            {'kind': row['kind'], 'userId': row['user_id'], 'tag': row['tag']}
            for row in list_wish_winners(event['id'])
        ],
    }


@router.get('')
def account_wishes(request: Request, game: str = 'genshin'):
    session = _session(request)
    game_code = _game_code(game)
    user = get_user_by_tg_id(session['tg_id'])
    if not user:
        raise HTTPException(status_code=404, detail='Игрок не найден')
    return JSONResponse(_overview(user, game_code), headers={'Cache-Control': 'no-store'})


@router.post('/pull')
async def account_wishes_pull(request: Request):
    session = _session(request)
    await csrf_protect_json(request)
    payload = await request.json()
    game_code = _game_code(payload.get('gameCode'))
    user = get_user_by_tg_id(session['tg_id'])
    if not user:
        raise HTTPException(status_code=404, detail='Игрок не найден')
    event = get_or_create_current_wish_event(game_code)
    try:
        result = perform_wishes(
            event['id'], user['id'], int(payload.get('bannerId', 0)), int(payload.get('count', 10)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    overview = _overview(user, game_code)
    overview['drops'] = result['drops']
    overview['stats'] = get_wish_participant_stats(event['id'])
    return JSONResponse(overview, headers={'Cache-Control': 'no-store'})
