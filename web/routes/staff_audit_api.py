from fastapi import APIRouter, Depends, HTTPException, Response

from database.queries import db
from database.staff_audit import list_staff_audit
from database.staff_auth import list_staff_accounts
from web.staff_auth import require_staff_permission

router = APIRouter(prefix='/api/staff/audit')
PANEL_MANAGER = require_staff_permission('panel:manage')


def _item(row):
    return {
        'id': row['id'], 'createdAt': row['created_at'].isoformat(),
        'accountId': row['account_id'],
        'accountName': row['display_name'] or 'Удалённый аккаунт',
        'accountLogin': row['login'], 'action': row['action'],
        'entityType': row['entity_type'], 'entityId': row['entity_id'],
        'details': row['details'],
    }


@router.get('')
def staff_audit(
    response: Response, page: int = 1, page_size: int = 50,
    action: str = '', entity_type: str = '', account_id: int | None = None,
    _=Depends(PANEL_MANAGER),
):
    if page < 1 or page_size not in {10, 25, 50, 100}:
        raise HTTPException(status_code=400, detail='Некорректные параметры страницы')
    rows, total = list_staff_audit(action, entity_type, account_id, page, page_size)
    actions = [row['action'] for row in db('SELECT DISTINCT action FROM staff_audit_log ORDER BY action').all()]
    entity_types = [row['entity_type'] for row in db('SELECT DISTINCT entity_type FROM staff_audit_log ORDER BY entity_type').all()]
    response.headers['Cache-Control'] = 'no-store'
    return {
        'items': [_item(row) for row in rows], 'total': total, 'page': page,
        'pages': max(1, (total + page_size - 1) // page_size), 'pageSize': page_size,
        'filters': {
            'actions': actions, 'entityTypes': entity_types,
            'accounts': [
                {'id': row['id'], 'name': row['display_name'], 'login': row['login']}
                for row in list_staff_accounts()
            ],
        },
    }
