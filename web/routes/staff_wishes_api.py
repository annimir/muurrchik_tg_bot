from fastapi import APIRouter, Depends, HTTPException, Request, Response

from database.queries import db
from database.staff_audit import record_staff_audit
from database.wish_rewards import list_wish_reward_grants, list_wish_reward_rules, update_wish_reward_rule
from database.wishes import (
    add_wish_item, calculate_wish_winners, create_wish_banner, delete_wish_item,
    WISH_GAME_CODES, get_or_create_current_wish_event, get_wish_participant_stats, list_wish_banners,
    list_wish_events, list_wish_items, list_wish_winners, restart_wish_event,
    set_wish_allowance, set_wish_banner_active,
)
from services.validation import MAX_NAME_LENGTH
from services.wish_banner_sync import sync_wish_banners
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff/wishes')
PANEL_MANAGER = require_staff_permission('panel:manage')


def _event(row):
    return {
        'id': row['id'], 'period': row['period'], 'pullAllowance': row['pull_allowance'],
        'gameCode': row['game_code'], 'status': row['status'], 'createdAt': row['created_at'].isoformat(),
    }


def _banner(row):
    return {'id': row['id'], 'name': row['name'], 'isActive': row['is_active'], 'sortOrder': row['sort_order']}


def _item(row):
    return {
        'id': row['id'], 'name': row['name'], 'displayName': row['display_name'] or '',
        'rarity': row['rarity'], 'itemType': row['item_type'], 'featured': row['featured'],
        'imageUrl': row['image_url'] or '', 'sortOrder': row['sort_order'],
    }


def _winner(row):
    return {'kind': row['kind'], 'userId': row['user_id'], 'tag': row['tag']}


def _rule(row):
    return {
        'code': row['code'], 'title': row['title'], 'description': row['description'],
        'reward': row['reward'], 'threshold': row['threshold'],
        'dailyLimit': row['daily_limit'], 'monthlyLimit': row['monthly_limit'],
        'isActive': row['is_active'],
        'levels': [
            {'level': level['level'], 'threshold': level['threshold'], 'reward': level['reward']}
            for level in row['levels']
        ],
    }


def _grant(row):
    return {
        'amount': row['amount'], 'level': row['level'], 'createdAt': row['created_at'].isoformat(),
        'ruleCode': row['rule_code'], 'title': row['title'], 'tag': row['tag'], 'userId': row['user_id'],
    }


def _stat(row):
    return {
        'id': row['id'], 'tag': row['tag'], 'remaining': row['remaining'],
        'pullAllowance': row['pull_allowance'], 'bonusEarned': row['bonus_earned'],
        'totalAllowance': row['total_allowance'], 'used': row['used'],
        'pity5': row['pity5'], 'pity4': row['pity4'],
        'fiveStarCount': row['five_star_count'], 'fourStarCount': row['four_star_count'],
        'threeStarCount': row['three_star_count'], 'featuredFiveCount': row['featured_five_count'],
        'averageFivePity': float(row['average_five_pity']) if row['average_five_pity'] is not None else None,
    }


def _error(exc):
    return HTTPException(status_code=404 if 'не найден' in str(exc) else 400, detail=str(exc))


def _game_code(payload):
    game_code = str(payload.get('gameCode') or 'genshin')
    if game_code not in WISH_GAME_CODES:
        raise HTTPException(status_code=400, detail='Эта игра не поддерживает молитвы')
    return game_code


def _overview(banner_id=None, game_code='genshin'):
    from web.queries import list_games

    event = get_or_create_current_wish_event(game_code)
    banners = list_wish_banners(event['id'])
    selected = next((row for row in banners if row['id'] == banner_id), banners[0] if banners else None)
    return {
        'event': _event(event), 'banners': [_banner(row) for row in banners], 'games': list_games(),
        'selectedBannerId': selected['id'] if selected else None,
        'items': [_item(row) for row in list_wish_items(selected['id'])] if selected else [],
        'stats': [_stat(row) for row in get_wish_participant_stats(event['id'])],
        'winners': [_winner(row) for row in list_wish_winners(event['id'])],
        'events': [_event(row) for row in list_wish_events()],
        'rewardRules': [_rule(row) for row in list_wish_reward_rules()],
        'rewardGrants': [_grant(row) for row in list_wish_reward_grants(event['id'])],
    }


@router.get('')
def staff_wishes(response: Response, banner: int | None = None, game: str = 'genshin', _=Depends(PANEL_MANAGER)):
    if game not in WISH_GAME_CODES:
        raise HTTPException(status_code=400, detail='Эта игра не поддерживает молитвы')
    response.headers['Cache-Control'] = 'no-store'
    return _overview(banner, game)


@router.post('/sync')
async def staff_wish_sync(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    game = str(payload.get('gameCode') or '')
    if game and game not in WISH_GAME_CODES:
        raise HTTPException(status_code=400, detail='Эта игра не поддерживает молитвы')
    results = sync_wish_banners(game_codes=(game,) if game else WISH_GAME_CODES)
    with db.transaction() as tx:
        for game_code, stats in results.items():
            if 'error' not in stats:
                record_staff_audit(tx, session['account_id'], 'sync', 'wish_event', game_code, stats)
    return results


@router.patch('/event/allowance')
async def staff_wish_allowance(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    event = get_or_create_current_wish_event(_game_code(payload))
    allowance = int(payload.get('allowance', 0))
    try:
        if allowance < 10 or allowance % 10:
            raise ValueError('Лимит должен быть положительным и кратным 10')
        set_wish_allowance(
            None, event['id'], allowance, staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return _overview(game_code=event['game_code'])


@router.post('/event/restart')
async def staff_wish_restart(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    event = get_or_create_current_wish_event(_game_code(await request.json()))
    try:
        restarted = restart_wish_event(
            None, event['id'], staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return _event(restarted)


@router.post('/event/winners')
async def staff_wish_winners(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    event = get_or_create_current_wish_event(_game_code(await request.json()))
    winners = calculate_wish_winners(event['id'])
    if not winners:
        raise HTTPException(status_code=400, detail='Нет участников, использовавших все молитвы')
    with db.transaction() as tx:
        record_staff_audit(
            tx, session['account_id'], 'calculate', 'wish_event', event['id'],
            {'winners': [row['kind'] for row in winners]},
        )
    return [_winner(row) for row in winners]


@router.patch('/rewards/{code}')
async def staff_wish_reward(code: str, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    levels = payload.get('levels', [])
    first = levels[0] if levels else {'reward': 0, 'threshold': 0}
    try:
        update_wish_reward_rule(
            None, code, int(first.get('reward', 0)), int(first.get('threshold', 0)),
            int(payload['dailyLimit']) if payload.get('dailyLimit') is not None else None,
            int(payload['monthlyLimit']) if payload.get('monthlyLimit') is not None else None,
            bool(payload.get('isActive')), levels=levels,
            staff_account_id=session['account_id'],
        )
    except (ValueError, KeyError) as exc:
        if isinstance(exc, KeyError):
            exc = ValueError('Некорректные лимиты правила')
        raise _error(exc) from None
    return _rule(next(row for row in list_wish_reward_rules() if row['code'] == code))


@router.post('/banners', status_code=201)
async def staff_wish_banner_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    event = get_or_create_current_wish_event(_game_code(payload))
    name = str(payload.get('name', '')).strip()
    try:
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise ValueError(f'Название должно содержать от 1 до {MAX_NAME_LENGTH} символов')
        banner_id = create_wish_banner(
            None, event['id'], name, staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': banner_id, 'name': name}


@router.patch('/banners/{banner_id}/active')
async def staff_wish_banner_active(banner_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        active = bool((await request.json()).get('active'))
        set_wish_banner_active(None, banner_id, active, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': banner_id, 'isActive': active}


@router.post('/items', status_code=201)
async def staff_wish_item_create(request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    payload = await request.json()
    name = str(payload.get('name', '')).strip()
    display_name = str(payload.get('displayName', '')).strip()
    image_url = str(payload.get('imageUrl', '')).strip()
    try:
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise ValueError(f'Название должно содержать от 1 до {MAX_NAME_LENGTH} символов')
        rarity = int(payload.get('rarity', 0))
        item_type = str(payload.get('itemType', ''))
        if rarity not in {3, 4, 5} or item_type not in {'character', 'weapon'}:
            raise ValueError('Неизвестный тип предмета')
        if image_url and not image_url.startswith('/static/'):
            raise ValueError('Изображение должно находиться в /static/')
        item_id = add_wish_item(
            None, int(payload.get('bannerId')), name, rarity, item_type,
            bool(payload.get('featured')), image_url or None, display_name or None,
            staff_account_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return {'id': item_id}


@router.delete('/items/{item_id}')
async def staff_wish_item_delete(item_id: int, request: Request, session=Depends(PANEL_MANAGER)):
    await staff_csrf_protect(request)
    try:
        delete_wish_item(None, item_id, staff_account_id=session['account_id'])
    except ValueError as exc:
        raise _error(exc) from None
    return {'deleted': True}
