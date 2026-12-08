import json

from database.queries import db


def record_staff_audit(tx, account_id, action, entity_type, entity_id, details=None):
    tx(
        '''
        INSERT INTO staff_audit_log (account_id, action, entity_type, entity_id, details)
        VALUES (%s, %s, %s, %s, %s::jsonb)
        ''',
        (
            account_id, action, entity_type, str(entity_id),
            json.dumps(details or {}, ensure_ascii=False),
        ),
    ).close()


def list_staff_audit(action='', entity_type='', account_id=None, page=1, page_size=50):
    where = []
    params = []
    if action:
        where.append('a.action = %s')
        params.append(action)
    if entity_type:
        where.append('a.entity_type = %s')
        params.append(entity_type)
    if account_id is not None:
        where.append('a.account_id = %s')
        params.append(account_id)
    suffix = f"WHERE {' AND '.join(where)}" if where else ''
    total = db(f'SELECT COUNT(*) AS count FROM staff_audit_log a {suffix}', tuple(params)).one()['count']
    offset = (page - 1) * page_size
    rows = db(
        f'''
        SELECT a.*, account.display_name, account.login
        FROM staff_audit_log a
        LEFT JOIN staff_accounts account ON account.id = a.account_id
        {suffix}
        ORDER BY a.created_at DESC, a.id DESC
        LIMIT %s OFFSET %s
        ''',
        (*params, page_size, offset),
    ).all()
    return rows, total
