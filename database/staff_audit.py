import json

from database.queries import db


def record_staff_audit(tx, account_id, action, entity_type, entity_id, details=None):
    account = None
    if account_id is not None:
        account = tx(
            'SELECT login, display_name FROM staff_accounts WHERE id = %s', (account_id,),
        ).one()
    tx(
        '''
        INSERT INTO staff_audit_log (
            account_id, actor_id, account_login, account_display_name,
            action, entity_type, entity_id, details
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        ''',
        (
            account_id, account_id,
            account['login'] if account else None,
            account['display_name'] if account else None,
            action, entity_type, str(entity_id),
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
        where.append('a.actor_id = %s')
        params.append(account_id)
    suffix = f"WHERE {' AND '.join(where)}" if where else ''
    total = db(f'SELECT COUNT(*) AS count FROM staff_audit_log a {suffix}', tuple(params)).one()['count']
    offset = (page - 1) * page_size
    rows = db(
        f'''
        SELECT a.*,
            COALESCE(a.account_display_name, account.display_name) AS actor_display_name,
            COALESCE(a.account_login, account.login) AS actor_login
        FROM staff_audit_log a
        LEFT JOIN staff_accounts account ON account.id = a.account_id
        {suffix}
        ORDER BY a.created_at DESC, a.id DESC
        LIMIT %s OFFSET %s
        ''',
        (*params, page_size, offset),
    ).all()
    return rows, total


def list_staff_audit_accounts():
    accounts = {
        row['id']: {'id': row['id'], 'name': row['display_name'], 'login': row['login']}
        for row in db('SELECT id, display_name, login FROM staff_accounts').all()
    }
    rows = db(
        '''
        SELECT DISTINCT actor_id, account_login, account_display_name
        FROM staff_audit_log WHERE actor_id IS NOT NULL
        '''
    ).all()
    for row in rows:
        accounts.setdefault(row['actor_id'], {
            'id': row['actor_id'],
            'name': row['account_display_name'] or 'Удалённый аккаунт',
            'login': row['account_login'],
        })
    return sorted(accounts.values(), key=lambda row: ((row['name'] or '').casefold(), row['id']))


def get_recent_staff_audit(limit=10):
    return db(
        '''
        SELECT a.*,
            COALESCE(a.account_display_name, account.display_name) AS actor_display_name,
            COALESCE(a.account_login, account.login) AS actor_login
        FROM staff_audit_log a
        LEFT JOIN staff_accounts account ON account.id = a.account_id
        ORDER BY a.created_at DESC, a.id DESC LIMIT %s
        ''',
        (limit,),
    ).all()
