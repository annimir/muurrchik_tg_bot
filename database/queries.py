from database.database import Database
from config.config import config

tables_path = 'database/database_structure.sql'

db = Database(config.pg_dsn)
db.execute_file(tables_path)


# ==================== USERS / AUTH ====================

def get_user_by_tg_id(tg_id):
    return db('SELECT * FROM users WHERE tg_id = %s', (tg_id,)).one()


def get_user_by_id(user_id):
    return db('SELECT * FROM users WHERE id = %s', (user_id,)).one()


def create_user(tg_id, tag):
    db('INSERT INTO users (tg_id, tag) VALUES (%s, %s)', (tg_id, tag)).close()


def ensure_user(tg_id, tag):
    query = '''
        INSERT INTO users (tg_id, tag)
        VALUES (%s, %s)
        ON CONFLICT (tg_id) DO UPDATE SET tag = EXCLUDED.tag
        RETURNING *
    '''
    return db(query, (tg_id, tag)).one()


def update_user_tag(tg_id, new_tag):
    db('UPDATE users SET tag = %s WHERE tg_id = %s', (new_tag, tg_id)).close()


def get_user_by_username(username):
    return db('SELECT id, tg_id FROM users WHERE lower(tag) = lower(%s)', (username,)).one()

def get_all_users():
    return db('SELECT * FROM users').all()


# ==================== ADMINS ====================

def get_all_admin_ids() -> set[int]:
    rows = db('SELECT tg_id FROM admins').all()
    return {row['tg_id'] for row in rows}


def add_admin(tg_id):
    db('INSERT INTO admins (tg_id) VALUES (%s) ON CONFLICT DO NOTHING', (tg_id,)).close()


def remove_admin(tg_id):
    db('DELETE FROM admins WHERE tg_id = %s', (tg_id,)).close()


def count_admins() -> int:
    return db('SELECT COUNT(*) AS cnt FROM admins').one()['cnt']


def bootstrap_admin_if_empty(tg_id):
    if count_admins() == 0:
        add_admin(tg_id)


# ==================== LANGUAGE ====================

def get_user_language(tg_id) -> str:
    row = db('SELECT language FROM users WHERE tg_id = %s', (tg_id,)).one()
    return row['language'] if row else 'RU'


def set_user_language(tg_id, language: str):
    db('UPDATE users SET language = %s WHERE tg_id = %s', (language, tg_id)).close()


# ==================== BIRTHDAYS — пользователи ===================

def set_birthday(tg_id, tag, day, month, year=None):
    user = get_user_by_tg_id(tg_id)
    if not user:
        create_user(tg_id, tag)

    query = '''
        INSERT INTO birthdays (user_id, day, month, year)
        VALUES ((SELECT id FROM users WHERE tg_id = %s), %s, %s, %s)
        ON CONFLICT (user_id)
        DO UPDATE SET day = EXCLUDED.day, month = EXCLUDED.month, year = EXCLUDED.year
    '''
    db(query, (tg_id, day, month, year)).close()


def get_birthday(tg_id):
    query = '''
        SELECT b.day, b.month, b.year
        FROM birthdays b
        JOIN users u ON u.id = b.user_id
        WHERE u.tg_id = %s
    '''
    return db(query, (tg_id,)).one()


def delete_birthday(tg_id):
    query = 'DELETE FROM birthdays WHERE user_id = (SELECT id FROM users WHERE tg_id = %s)'
    db(query, (tg_id,)).close()


def get_todays_birthdays(day, month):
    query = '''
        SELECT u.tg_id, u.tag
        FROM birthdays b
        JOIN users u ON u.id = b.user_id
        WHERE b.day = %s AND b.month = %s
    '''
    return db(query, (day, month)).all()


def get_all_birthdays():
    query = '''
        SELECT u.tg_id, u.tag, b.day, b.month, b.year
        FROM birthdays b
        JOIN users u ON u.id = b.user_id
        ORDER BY b.month, b.day
    '''
    return db(query).all()


# ==================== BIRTHDAYS — персонажи
# ====================

def get_todays_character_birthdays(day, month):
    from services.character_catalog import list_character_birthdays

    return list_character_birthdays(day, month)


# ==================== CHATS / ЧЛЕНСТВО ====================

def upsert_chat(chat_id, title):
    query = '''
        INSERT INTO chats (chat_id, title, is_active)
        VALUES (%s, %s, TRUE)
        ON CONFLICT (chat_id) DO UPDATE SET title = EXCLUDED.title, is_active = TRUE
    '''
    db(query, (chat_id, title)).close()


def deactivate_chat(chat_id):
    db('UPDATE chats SET is_active = FALSE WHERE chat_id = %s', (chat_id,)).close()


def get_active_chats():
    return db('SELECT chat_id, title FROM chats WHERE is_active = TRUE').all()


def upsert_membership(user_id, chat_id, is_member: bool):
    query = '''
        INSERT INTO user_chat_memberships (user_id, chat_id, is_member, updated_at)
        VALUES (%s, %s, %s, now())
        ON CONFLICT (user_id, chat_id) DO UPDATE SET is_member = EXCLUDED.is_member, updated_at = now()
    '''
    db(query, (user_id, chat_id, is_member)).close()


def has_any_active_membership(user_id) -> bool:
    row = db(
        'SELECT 1 FROM user_chat_memberships WHERE user_id = %s AND is_member = TRUE LIMIT 1',
        (user_id,),
    ).one()
    return row is not None


def mark_user_left_all(user_id):
    db(
        'UPDATE users SET left_at = now(), deletion_warned_at = NULL WHERE id = %s AND left_at IS NULL',
        (user_id,),
    ).close()


def mark_user_returned(user_id):
    db('UPDATE users SET left_at = NULL, deletion_warned_at = NULL WHERE id = %s', (user_id,)).close()


# ==================== АВТООЧИСТКА НЕАКТИВНЫХ ====================

def get_users_pending_warning():
    query = '''
        SELECT id, tg_id, language
        FROM users
        WHERE left_at IS NOT NULL AND deletion_warned_at IS NULL
          AND left_at <= now() - interval '6 months'
    '''
    return db(query).all()


def mark_user_warned(user_id):
    db('UPDATE users SET deletion_warned_at = now() WHERE id = %s', (user_id,)).close()


def get_users_pending_deletion():
    query = '''
        SELECT id, tg_id
        FROM users
        WHERE deletion_warned_at IS NOT NULL AND deletion_warned_at <= now() - interval '7 days'
    '''
    return db(query).all()


def delete_user_completely(user_id):
    db('DELETE FROM users WHERE id = %s', (user_id,)).close()


# ==================== GAMES ====================

def get_user_games(user_id) -> set[str]:
    rows = db('SELECT game_code FROM user_games WHERE user_id = %s', (user_id,)).all()
    return {row['game_code'] for row in rows}


def toggle_user_game(user_id, game_code):
    existing = db(
        'SELECT 1 FROM user_games WHERE user_id = %s AND game_code = %s', (user_id, game_code)
    ).one()
    if existing:
        db('DELETE FROM user_games WHERE user_id = %s AND game_code = %s', (user_id, game_code)).close()
    else:
        db('INSERT INTO user_games (user_id, game_code) VALUES (%s, %s)', (user_id, game_code)).close()


# ==================== TAG ====================

def get_tag_by_name(name):
    return db('SELECT * FROM tag WHERE lower(name) = lower(%s)', (name,)).one()


def get_tag_by_id(tag_id):
    return db('SELECT * FROM tag WHERE id = %s', (tag_id,)).one()


def create_tag(name, created_by_tg_id=None):
    query = '''
        INSERT INTO tag (name, status, created_by)
        VALUES (%s, 'ACTIVE', %s)
        RETURNING *
    '''
    row = db(query, (name, created_by_tg_id)).one()
    from services.character_catalog import link_tag_to_catalog_by_name

    link_tag_to_catalog_by_name(row['id'], name, 'main')
    return row


def get_all_tags():
    return db('SELECT * FROM tag').all()


def get_active_tags():
    return db("SELECT * FROM tag WHERE status = 'ACTIVE'").all()


def search_tags(search_line: str):
    if not search_line:
        return db("SELECT name, id FROM tag WHERE status = 'ACTIVE'").all()
    query = "SELECT name, id FROM tag WHERE status = 'ACTIVE' AND name LIKE %s"
    return db(query, (f"{search_line}%",)).all()


def touch_tag_last_used(tag_id):
    db('UPDATE tag SET last_used_at = now() WHERE id = %s', (tag_id,)).close()


def rename_tag(tag_id, new_name):
    db('UPDATE tag SET name = %s WHERE id = %s', (new_name, tag_id)).close()


def add_tag_alias(tag_id, alias):
    db('INSERT INTO tag_alias (tag_id, alias) VALUES (%s, %s)', (tag_id, alias)).close()
    from services.character_catalog import link_tag_to_catalog_by_name

    link_tag_to_catalog_by_name(tag_id, alias, 'alias')


def get_all_tag_aliases():
    query = '''
        SELECT ta.alias, t.name
        FROM tag_alias ta
        JOIN tag t ON t.id = ta.tag_id
        WHERE t.status = 'ACTIVE'
    '''
    return db(query).all()


def set_tag_status(tag_id, status):
    valid = {'ACTIVE', 'DELETED', 'BLOCKED'}
    if status not in valid:
        raise ValueError(f'Недопустимый статус: {status}')
    db('UPDATE tag SET status = %s WHERE id = %s', (status, tag_id)).close()


def find_any_tag_or_alias_owner(name):
    query = '''
        SELECT name, status FROM tag WHERE lower(name) = lower(%s)
        UNION
        SELECT t.name, t.status
        FROM tag_alias ta
        JOIN tag t ON t.id = ta.tag_id
        WHERE lower(ta.alias) = lower(%s)
    '''
    return db(query, (name, name)).one()


# ==================== SUBSCRIPTION ====================

def subscribe_tag(tg_id, tag_id):
    query = '''
        INSERT INTO subscription (user_id, tag_id, active)
        VALUES ((SELECT id FROM users WHERE tg_id = %s), %s, TRUE)
        ON CONFLICT (user_id, tag_id) DO UPDATE SET active = TRUE
    '''
    db(query, (tg_id, tag_id)).close()


def unsubscribe_tag(tg_id, tag_id):
    query = '''
        UPDATE subscription SET active = FALSE
        WHERE user_id = (SELECT id FROM users WHERE tg_id = %s) AND tag_id = %s
    '''
    db(query, (tg_id, tag_id)).close()


def unsubscribe_all_tags(tg_id):
    query = '''
        UPDATE subscription SET active = FALSE
        WHERE user_id = (SELECT id FROM users WHERE tg_id = %s)
    '''
    db(query, (tg_id,)).close()


def count_active_subscriptions(tg_id) -> int:
    query = '''
        SELECT COUNT(*) AS cnt
        FROM subscription s
        JOIN users u ON u.id = s.user_id
        WHERE u.tg_id = %s AND s.active = TRUE
    '''
    return db(query, (tg_id,)).one()['cnt']


def get_user_subscriptions(tg_id):
    query = '''
        SELECT t.id, t.name
        FROM subscription s
        JOIN tag t ON t.id = s.tag_id
        JOIN users u ON u.id = s.user_id
        WHERE u.tg_id = %s AND s.active = TRUE AND t.status = 'ACTIVE'
    '''
    return db(query, (tg_id,)).all()


def get_tag_subscribers(tag_id):
    query = '''
        SELECT u.tg_id, u.tag AS username
        FROM subscription s
        JOIN users u ON u.id = s.user_id
        WHERE s.tag_id = %s AND s.active = TRUE
    '''
    return db(query, (tag_id,)).all()


# ==================== TAG_USAGE / СТАТИСТИКА ====================

def log_tag_usage(
    tag_id, telegram_message_id, author_tg_id, media_type,
    chat_id=None, message_thread_id=None, media_file_id=None,
    media_file_unique_id=None, media_url=None, caption=None,
    media_width=None, media_height=None,
):
    query = '''
        INSERT INTO tag_usage (
            tag_id, telegram_message_id, author_tg_id, media_type,
            chat_id, message_thread_id, media_file_id, media_file_unique_id,
            media_url, caption, media_width, media_height
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    '''
    db(query, (
        tag_id, telegram_message_id, author_tg_id, media_type,
        chat_id, message_thread_id, media_file_id, media_file_unique_id,
        media_url, caption, media_width, media_height,
    )).close()


def get_tag_subscriber_count(tag_id) -> int:
    row = db("SELECT COUNT(*) AS cnt FROM subscription WHERE tag_id = %s AND active = TRUE", (tag_id,)).one()
    return row['cnt']


def get_tag_usage_count(tag_id, days=30) -> int:
    query = '''
        SELECT COUNT(*) AS cnt FROM tag_usage
        WHERE tag_id = %s AND used_at >= now() - (%s * INTERVAL '1 day')
    '''
    return db(query, (tag_id, days)).one()['cnt']


def get_top_tags_by_subscribers(limit: int | None = None):
    query = '''
        SELECT t.name, COUNT(s.id) AS cnt
        FROM tag t
        LEFT JOIN subscription s ON s.tag_id = t.id AND s.active = TRUE
        WHERE t.status = 'ACTIVE'
        GROUP BY t.name
        ORDER BY cnt DESC
    '''
    if limit:
        return db(query + ' LIMIT %s', (limit,)).all()
    return db(query).all()


def get_top_tags_by_usage(days: int = 30, limit: int | None = None):
    query = '''
        SELECT t.name, COUNT(tu.id) AS cnt
        FROM tag t
        LEFT JOIN tag_usage tu ON tu.tag_id = t.id AND tu.used_at >= now() - (%s * INTERVAL '1 day')
        WHERE t.status = 'ACTIVE'
        GROUP BY t.name
        ORDER BY cnt DESC
    '''
    if limit:
        return db(query + ' LIMIT %s', (days, limit)).all()
    return db(query, (days,)).all()


def get_top_users_by_subscriptions(limit: int | None = None):
    query = '''
        SELECT u.tag AS username, COUNT(s.id) AS cnt
        FROM users u
        LEFT JOIN subscription s ON s.user_id = u.id AND s.active = TRUE
        GROUP BY u.tag
        ORDER BY cnt DESC
    '''
    if limit:
        return db(query + ' LIMIT %s', (limit,)).all()
    return db(query).all()


# ==================== CHARACTER ====================

def is_character_name_taken(name) -> bool:
    row = db('SELECT 1 FROM character WHERE lower(name) = lower(%s)', (name,)).one()
    return row is not None


def get_user_character_count(user_id) -> int:
    row = db('SELECT COUNT(*) AS cnt FROM character WHERE owner_user_id = %s', (user_id,)).one()
    return row['cnt']


def get_user_characters(user_id):
    query = '''
        SELECT c.*, make_date(2000, cc.birth_month::integer, cc.birth_day::integer) AS birth_date,
            cc.birth_month, cc.birth_day, cc.image AS catalog_image,
            cc.game_code, g.name AS game_name
        FROM character c
        LEFT JOIN character_catalog cc ON cc.id = c.catalog_id
        LEFT JOIN games g ON g.code = cc.game_code
        WHERE c.owner_user_id = %s
        ORDER BY c.is_primary DESC, c.created_at
    '''
    return db(query, (user_id,)).all()


def get_character_by_id(character_id):
    return db(
        '''
        SELECT c.*, make_date(2000, cc.birth_month::integer, cc.birth_day::integer) AS birth_date,
            cc.birth_month, cc.birth_day, cc.image AS catalog_image,
            cc.game_code, g.name AS game_name
        FROM character c
        LEFT JOIN character_catalog cc ON cc.id = c.catalog_id
        LEFT JOIN games g ON g.code = cc.game_code
        WHERE c.id = %s
        ''',
        (character_id,),
    ).one()


def get_character_tags(character_id):
    return db(
        '''
        SELECT t.id, t.name,
            COALESCE(array_agg(ta.alias ORDER BY lower(ta.alias))
                FILTER (WHERE ta.id IS NOT NULL), ARRAY[]::text[]) AS aliases
        FROM character c
        JOIN tag t ON EXISTS (
            SELECT 1 FROM tag_character tc WHERE tc.character_id = c.catalog_id AND tc.tag_id = t.id
        ) OR lower(t.name) = lower(c.name) OR EXISTS (
            SELECT 1 FROM tag_alias linked_alias
            WHERE linked_alias.tag_id = t.id AND lower(linked_alias.alias) = lower(c.name)
        )
        LEFT JOIN tag_alias ta ON ta.tag_id = t.id
        WHERE c.id = %s AND t.status = 'ACTIVE'
        GROUP BY t.id
        ORDER BY lower(t.name), t.id
        ''',
        (character_id,),
    ).all()


def create_character_row(owner_user_id, name, birth_date, photo_file_id, description, is_primary):
    from services.character_catalog import resolve_catalog_for_character, sync_catalog_birthday

    catalog_id = resolve_catalog_for_character(name)
    sync_catalog_birthday(catalog_id, birth_date)
    query = '''
        INSERT INTO character (owner_user_id, name, photo_file_id, description, is_primary, catalog_id)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING *
    '''
    return db(query, (owner_user_id, name, photo_file_id, description, is_primary, catalog_id)).one()


def apply_character_edit(character_id, description=None, photo_file_id=None):
    fields = []
    params = []

    if description is not None:
        fields.append('description = %s')
        params.append(description)
    if photo_file_id is not None:
        fields.append('photo_file_id = %s')
        params.append(photo_file_id)

    if not fields:
        return

    params.append(character_id)
    db(f'UPDATE character SET {", ".join(fields)} WHERE id = %s', tuple(params)).close()


def set_character_primary(user_id, character_id):
    with db.transaction() as tx:
        tx('UPDATE character SET is_primary = FALSE WHERE owner_user_id = %s', (user_id,)).close()
        tx(
            'UPDATE character SET is_primary = TRUE WHERE id = %s AND owner_user_id = %s',
            (character_id, user_id),
        ).close()


def get_primary_character(user_id):
    return db(
        '''
        SELECT c.*, make_date(2000, cc.birth_month::integer, cc.birth_day::integer) AS birth_date,
            cc.birth_month, cc.birth_day, cc.image AS catalog_image,
            cc.game_code, g.name AS game_name
        FROM character c
        LEFT JOIN character_catalog cc ON cc.id = c.catalog_id
        LEFT JOIN games g ON g.code = cc.game_code
        WHERE c.owner_user_id = %s AND c.is_primary = TRUE
        ''',
        (user_id,),
    ).one()


# ==================== CHARACTER REQUESTS ====================

def create_character_request(
    request_type, user_id, chat_id, character_id=None,
    name=None, birth_date=None, description=None, photo_file_id=None,
    requester_display_name=None, requester_username=None, catalog_id=None,
):
    if catalog_id is None and request_type == 'create':
        from services.character_catalog import resolve_catalog_for_character

        catalog_id = resolve_catalog_for_character(name)
    elif catalog_id is None and character_id is not None:
        catalog_id = db('SELECT catalog_id FROM character WHERE id = %s', (character_id,)).one()['catalog_id']
    if not catalog_id:
        raise ValueError('Канонический персонаж не выбран')
    query = '''
        INSERT INTO character_requests
            (request_type, user_id, character_id, chat_id, name, catalog_id, birth_date, description,
             photo_file_id, requester_display_name, requester_username)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
    '''
    row = db(query, (
        request_type, user_id, character_id, chat_id, name, catalog_id, birth_date, description,
        photo_file_id, requester_display_name, requester_username,
    )).one()
    return row['id']


def get_character_request_by_id(request_id):
    return db('SELECT * FROM character_requests WHERE id = %s', (request_id,)).one()


def update_character_request_status(request_id, status):
    db(
        'UPDATE character_requests SET status = %s, resolved_at = now() WHERE id = %s',
        (status, request_id),
    ).close()


def update_character_request_field(request_id, field, value):
    allowed = {'name', 'birth_date', 'description', 'photo_file_id'}
    if field not in allowed:
        raise ValueError(f'Недопустимое поле: {field}')
    if field == 'name':
        from services.character_catalog import resolve_catalog_for_character

        catalog_id = resolve_catalog_for_character(value)
        db(
            'UPDATE character_requests SET name = %s, catalog_id = %s WHERE id = %s',
            (value, catalog_id, request_id),
        ).close()
        return
    db(f'UPDATE character_requests SET {field} = %s WHERE id = %s', (value, request_id)).close()


class CharacterApprovalError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def approve_character_create_request(request_id):
    with db.transaction() as tx:
        req = tx(
            "SELECT * FROM character_requests WHERE id = %s AND status = 'pending' FOR UPDATE",
            (request_id,),
        ).one()
        if not req or req['request_type'] != 'create':
            return None

        tx('SELECT id FROM users WHERE id = %s FOR UPDATE', (req['user_id'],)).one()
        count = tx(
            'SELECT COUNT(*) AS cnt FROM character WHERE owner_user_id = %s',
            (req['user_id'],),
        ).one()['cnt']
        if count >= 3:
            raise CharacterApprovalError('character_limit')

        name_taken = tx(
            'SELECT 1 FROM character WHERE lower(name) = lower(%s)',
            (req['name'],),
        ).one()
        if name_taken:
            raise CharacterApprovalError('character_name_taken')

        is_primary = count == 0
        from services.character_catalog import sync_catalog_birthday

        sync_catalog_birthday(req['catalog_id'], req['birth_date'])
        character = tx(
            '''
            INSERT INTO character (
                owner_user_id, name, photo_file_id, description, is_primary, catalog_id
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING *
            ''',
            (
                req['user_id'], req['name'], req['photo_file_id'],
                req['description'], is_primary, req['catalog_id'],
            ),
        ).one()

        owner = tx('SELECT tg_id FROM users WHERE id = %s', (req['user_id'],)).one()
        existing_tag = tx('SELECT id FROM tag WHERE lower(name) = lower(%s)', (req['name'],)).one()
        created_tag = None
        if not existing_tag:
            created_tag = tx(
                "INSERT INTO tag (name, status, created_by) VALUES (%s, 'ACTIVE', %s) RETURNING *",
                (req['name'], owner['tg_id'] if owner else None),
            ).one()

        if created_tag:
            tx(
                '''
                INSERT INTO tag_character (tag_id, character_id, relation)
                SELECT %s, cc.id, 'main' FROM character_catalog cc
                WHERE lower(cc.name) = lower(%s)
                    AND (SELECT COUNT(*) FROM character_catalog matches WHERE lower(matches.name) = lower(%s)) = 1
                ON CONFLICT DO NOTHING
                ''',
                (created_tag['id'], created_tag['name'], created_tag['name']),
            ).close()
        tx(
            "UPDATE character_requests SET status = 'approved', resolved_at = now() WHERE id = %s",
            (request_id,),
        ).close()
        return {'request': req, 'character': character, 'created_tag': created_tag}


def approve_character_edit_request(request_id):
    with db.transaction() as tx:
        req = tx(
            "SELECT * FROM character_requests WHERE id = %s AND status = 'pending' FOR UPDATE",
            (request_id,),
        ).one()
        if not req or req['request_type'] != 'edit':
            return None

        from services.character_catalog import sync_catalog_birthday

        sync_catalog_birthday(req['catalog_id'], req['birth_date'])
        fields = []
        params = []
        for field in ('description', 'photo_file_id'):
            if req[field] is not None:
                fields.append(f'{field} = %s')
                params.append(req[field])
        if fields:
            params.append(req['character_id'])
            tx(
                f'UPDATE character SET {", ".join(fields)} WHERE id = %s',
                tuple(params),
            ).close()

        tx(
            "UPDATE character_requests SET status = 'approved', resolved_at = now() WHERE id = %s",
            (request_id,),
        ).close()
        return req


def get_user_character_requests(user_id):
    query = 'SELECT * FROM character_requests WHERE user_id = %s ORDER BY created_at DESC'
    return db(query, (user_id,)).all()


# ==================== USER TITLES / CARD ====================

def get_user_titles(user_id):
    return db(
        'SELECT id, name FROM user_titles WHERE user_id = %s ORDER BY lower(name), id',
        (user_id,),
    ).all()


def get_user_card(user_id):
    return db('SELECT * FROM user_card WHERE user_id = %s', (user_id,)).one()


def upsert_user_card_bio(user_id, bio):
    query = '''
        INSERT INTO user_card (user_id, bio)
        VALUES (%s, %s)
        ON CONFLICT (user_id) DO UPDATE SET bio = EXCLUDED.bio
    '''
    db(query, (user_id, bio)).close()


# ==================== CARD REQUESTS ====================

def create_card_request(user_id, chat_id, bio, requester_display_name=None, requester_username=None):
    query = '''
        INSERT INTO card_requests (user_id, chat_id, bio, requester_display_name, requester_username)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
    '''
    row = db(query, (user_id, chat_id, bio, requester_display_name, requester_username)).one()
    return row['id']


def get_card_request_by_id(request_id):
    return db('SELECT * FROM card_requests WHERE id = %s', (request_id,)).one()


def update_card_request_status(request_id, status):
    db(
        'UPDATE card_requests SET status = %s, resolved_at = now() WHERE id = %s',
        (status, request_id),
    ).close()


def update_card_request_bio(request_id, bio):
    db('UPDATE card_requests SET bio = %s WHERE id = %s', (bio, request_id)).close()


def approve_card_request(request_id):
    with db.transaction() as tx:
        req = tx(
            "SELECT * FROM card_requests WHERE id = %s AND status = 'pending' FOR UPDATE",
            (request_id,),
        ).one()
        if not req:
            return None

        tx(
            '''
            INSERT INTO user_card (user_id, bio)
            VALUES (%s, %s)
            ON CONFLICT (user_id) DO UPDATE SET bio = EXCLUDED.bio
            ''',
            (req['user_id'], req['bio']),
        ).close()
        tx(
            "UPDATE card_requests SET status = 'approved', resolved_at = now() WHERE id = %s",
            (request_id,),
        ).close()
        return req


def get_user_card_requests(user_id):
    query = 'SELECT * FROM card_requests WHERE user_id = %s ORDER BY created_at DESC'
    return db(query, (user_id,)).all()


# ==================== ЗАЯВКИ — ВЗЯТИЕ В РАБОТУ / ОЧЕРЕДЬ ====================

_REQUEST_TABLES = {'character': 'character_requests', 'card': 'card_requests'}


def claim_request(request_type, request_id, admin_tg_id):
    table = _REQUEST_TABLES[request_type]
    query = f'''
        UPDATE {table}
        SET claimed_by = %s, claimed_at = now()
        WHERE id = %s AND status = 'pending' AND claimed_by IS NULL
        RETURNING id
    '''
    return db(query, (admin_tg_id, request_id)).one() is not None


def release_request(request_type, request_id):
    table = _REQUEST_TABLES[request_type]
    db(f'UPDATE {table} SET claimed_by = NULL, claimed_at = NULL WHERE id = %s', (request_id,)).close()


def save_request_notification(request_type, request_id, admin_tg_id, message_id):
    query = '''
        INSERT INTO request_notifications (request_type, request_id, admin_tg_id, message_id)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (request_type, request_id, admin_tg_id) DO UPDATE SET message_id = EXCLUDED.message_id
    '''
    db(query, (request_type, request_id, admin_tg_id, message_id)).close()


def get_request_notifications(request_type, request_id):
    query = 'SELECT admin_tg_id, message_id FROM request_notifications WHERE request_type = %s AND request_id = %s'
    return db(query, (request_type, request_id)).all()


def get_pending_unclaimed_requests():
    query = '''
        SELECT 'character' AS request_type, id, name AS label, created_at
        FROM character_requests
        WHERE status = 'pending' AND claimed_by IS NULL
        UNION ALL
        SELECT 'card' AS request_type, id, LEFT(bio, 40) AS label, created_at
        FROM card_requests
        WHERE status = 'pending' AND claimed_by IS NULL
        ORDER BY created_at
    '''
    return db(query).all()


def get_my_claimed_requests(admin_tg_id):
    query = '''
        SELECT 'character' AS request_type, id, name AS label, claimed_at
        FROM character_requests
        WHERE status = 'pending' AND claimed_by = %s
        UNION ALL
        SELECT 'card' AS request_type, id, LEFT(bio, 40) AS label, claimed_at
        FROM card_requests
        WHERE status = 'pending' AND claimed_by = %s
        ORDER BY claimed_at
    '''
    return db(query, (admin_tg_id, admin_tg_id)).all()

def get_all_games():
    return db('SELECT code, name FROM games ORDER BY name').all()


def get_games_dict() -> dict[str, str]:
    return {row['code']: row['name'] for row in get_all_games()}


def get_game_by_name(name):
    return db('SELECT code, name FROM games WHERE lower(name) = lower(%s)', (name,)).one()


def game_code_exists(code) -> bool:
    return db('SELECT 1 FROM games WHERE code = %s', (code,)).one() is not None


def add_game(code, name):
    db('INSERT INTO games (code, name) VALUES (%s, %s)', (code, name)).close()


def remove_game(code):
    db('DELETE FROM games WHERE code = %s', (code,)).close()


def count_users_with_game(code) -> int:
    return db('SELECT COUNT(*) AS cnt FROM user_games WHERE game_code = %s', (code,)).one()['cnt']

def get_all_positions():
    return db('SELECT id, name FROM positions ORDER BY name').all()


def get_all_positions_with_holders():
    query = '''
        SELECT p.id, p.name, c.id AS character_id, c.name AS character_name, u.tag AS owner_tag
        FROM positions p
        LEFT JOIN character c ON c.position_id = p.id
        LEFT JOIN users u ON u.id = c.owner_user_id
        ORDER BY p.name
    '''
    return db(query).all()


def get_position_by_name(name):
    return db('SELECT id, name FROM positions WHERE lower(name) = lower(%s)', (name,)).one()


def add_position(name):
    query = '''
        INSERT INTO positions (name) VALUES (%s)
        ON CONFLICT (name) DO NOTHING
        RETURNING id
    '''
    row = db(query, (name,)).one()
    return row['id'] if row else None


def remove_position(position_id):
    db('DELETE FROM positions WHERE id = %s', (position_id,)).close()


def get_position_holder_character(position_id):
    query = '''
        SELECT c.*, u.tg_id AS owner_tg_id, u.tag AS owner_tag
        FROM character c
        JOIN users u ON u.id = c.owner_user_id
        WHERE c.position_id = %s
    '''
    return db(query, (position_id,)).one()


def assign_position_to_character(character_id, position_id):
    db(
        'UPDATE character SET position_id = %s WHERE id = %s',
        (position_id, character_id),
    ).close()


def revoke_position_from_character(character_id):
    db('UPDATE character SET position_id = NULL WHERE id = %s', (character_id,)).close()


def revoke_position_by_id(position_id):
    db('UPDATE character SET position_id = NULL WHERE position_id = %s', (position_id,)).close()


def get_character_position(character_id):
    query = '''
        SELECT p.id, p.name
        FROM character c
        JOIN positions p ON p.id = c.position_id
        WHERE c.id = %s
    '''
    return db(query, (character_id,)).one()

def get_all_affiliations_flat():
    return db('SELECT id, parent_id, name FROM affiliations').all()


def get_affiliation_by_name_and_parent(name, parent_id):
    if parent_id is None:
        return db('SELECT id FROM affiliations WHERE parent_id IS NULL AND lower(name) = lower(%s)', (name,)).one()
    return db('SELECT id FROM affiliations WHERE parent_id = %s AND lower(name) = lower(%s)', (parent_id, name)).one()


def add_affiliation(name, parent_id=None):
    query = 'INSERT INTO affiliations (parent_id, name) VALUES (%s, %s) RETURNING id'
    row = db(query, (parent_id, name)).one()
    return row['id']


def remove_affiliation(affiliation_id):
    db('DELETE FROM affiliations WHERE id = %s', (affiliation_id,)).close()


def assign_affiliation_to_character(character_id, affiliation_id):
    db('UPDATE character SET affiliation_id = %s WHERE id = %s', (affiliation_id, character_id)).close()


def get_character_affiliation_path(character_id):
    """Хлебные крошки 'Родитель / Ребёнок' — обход вверх по parent_id. Для G4."""
    row = db('SELECT affiliation_id FROM character WHERE id = %s', (character_id,)).one()
    if not row or not row['affiliation_id']:
        return None

    path = []
    current_id = row['affiliation_id']
    while current_id:
        node = db('SELECT id, parent_id, name FROM affiliations WHERE id = %s', (current_id,)).one()
        if not node:
            break
        path.append(node['name'])
        current_id = node['parent_id']

    return ' / '.join(reversed(path))


def get_character_affiliation_names(character_id):
    return db(
        '''
        SELECT STRING_AGG(DISTINCT aff.name, ', ' ORDER BY aff.name) AS names
        FROM affiliations aff
        JOIN character c ON c.id = %s
        WHERE aff.id = c.affiliation_id OR EXISTS (
            SELECT 1 FROM character_affiliation ca
            WHERE ca.character_id = c.id AND ca.affiliation_id = aff.id
        )
        ''',
        (character_id,),
    ).one()['names']


# ==================== YOUTUBE ====================

def get_existing_youtube_video_ids(video_ids):
    if not video_ids:
        return set()
    rows = db(
        'SELECT video_id FROM youtube_publications WHERE video_id = ANY(%s)',
        (list(video_ids),),
    ).all()
    return {row['video_id'] for row in rows}


def record_youtube_publication(video_id, kind, title, url, published_at, chat_id, message_id):
    query = '''
        INSERT INTO youtube_publications
            (video_id, kind, title, url, published_at, chat_id, telegram_message_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (video_id) DO NOTHING
        RETURNING id
    '''
    row = db(
        query,
        (video_id, kind, title, url, published_at, chat_id, message_id),
    ).one()
    return row is not None


def log_youtube_api_request(operation):
    db('INSERT INTO youtube_api_usage (operation) VALUES (%s)', (operation,)).close()


def count_youtube_api_requests_since(since):
    row = db(
        'SELECT COUNT(*) AS cnt FROM youtube_api_usage WHERE created_at >= %s',
        (since,),
    ).one()
    return row['cnt']