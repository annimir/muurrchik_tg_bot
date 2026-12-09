from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from database.staff_auth import (
    create_staff_account, delete_staff_account, list_staff_accounts, update_staff_account,
)
from web.staff_auth import (
    require_staff_permission, staff_account_payload, staff_csrf_protect,
)

router = APIRouter(
    prefix='/api/staff/accounts',
    dependencies=[Depends(require_staff_permission('accounts:manage'))],
)


def _error(exc):
    status = 404 if 'не найден' in str(exc) else 400
    return HTTPException(status_code=status, detail=str(exc))


@router.get('')
def staff_accounts_list(response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return [staff_account_payload(account) for account in list_staff_accounts()]


@router.post('', status_code=201)
async def staff_account_create(request: Request, session=Depends(require_staff_permission('accounts:manage'))):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        account = create_staff_account(
            str(payload.get('login', '')), str(payload.get('display_name', '')),
            str(payload.get('role', '')), str(payload.get('password', '')),
            actor_id=session['account_id'],
        )
    except ValueError as exc:
        raise _error(exc) from None
    return staff_account_payload(account)


@router.patch('/{account_id}')
async def staff_account_update(account_id: int, request: Request, session=Depends(require_staff_permission('accounts:manage'))):
    await staff_csrf_protect(request)
    payload = await request.json()
    try:
        account = update_staff_account(
            session['account_id'], account_id,
            str(payload.get('login', '')), str(payload.get('display_name', '')),
            str(payload.get('role', '')), payload.get('is_active') is True,
            str(payload.get('password', '')) or None,
        )
    except ValueError as exc:
        raise _error(exc) from None
    return staff_account_payload(account)


@router.delete('/{account_id}')
async def staff_account_delete(account_id: int, request: Request, session=Depends(require_staff_permission('accounts:manage'))):
    await staff_csrf_protect(request)
    try:
        delete_staff_account(session['account_id'], account_id)
    except ValueError as exc:
        raise _error(exc) from None
    return JSONResponse({'deleted': True})
