import hashlib
import json

from database.queries import db


def list_catalog_options(game_code='', search='', limit=None):
    where = 'cc.is_active'
    params = []
    if game_code:
        where += ' AND cc.game_code = %s'
        params.append(game_code)
    if search.strip():
        where += " AND (cc.name ILIKE %s OR COALESCE(cc.data->>'name', '') ILIKE %s)"
        params.extend([f'%{search.strip()}%'] * 2)
    limit_sql = ''
    if limit is not None:
        limit_sql = 'LIMIT %s'
        params.append(limit)
    return db(
        f'''
        SELECT cc.id, cc.name, cc.game_code, g.name AS game_name, cc.image,
            cc.birth_month, cc.birth_day, cc.kind
        FROM character_catalog cc
        LEFT JOIN games g ON g.code = cc.game_code
        WHERE {where}
        ORDER BY g.name NULLS LAST, lower(cc.name), cc.id
        {limit_sql}
        ''',
        tuple(params),
    ).all()


def get_catalog_character(character_id):
    return db(
        '''
        SELECT cc.*, g.name AS game_name
        FROM character_catalog cc
        LEFT JOIN games g ON g.code = cc.game_code
        WHERE cc.id = %s AND cc.is_active
        ''',
        (character_id,),
    ).one()


def list_character_birthdays(day=None, month=None):
    where = 'cc.is_active AND cc.birth_month IS NOT NULL'
    params = []
    if day is not None and month is not None:
        where += ' AND cc.birth_day = %s AND cc.birth_month = %s'
        params.extend((day, month))
    return db(
        f'''
        SELECT cc.id, cc.name, cc.birth_month, cc.birth_day, cc.game_code,
            g.name AS game_name, cc.image,
            COALESCE(json_agg(json_build_object(
                'characterId', c.id, 'ownerId', u.id, 'ownerTgId', u.tg_id,
                'ownerTag', u.tag, 'roleName', c.name, 'isPrimary', c.is_primary,
                'photoFileId', c.photo_file_id
            ) ORDER BY c.is_primary DESC, c.id) FILTER (WHERE c.id IS NOT NULL), '[]') AS owners
        FROM character_catalog cc
        LEFT JOIN games g ON g.code = cc.game_code
        LEFT JOIN character c ON c.catalog_id = cc.id
        LEFT JOIN users u ON u.id = c.owner_user_id AND u.left_at IS NULL
        WHERE {where}
        GROUP BY cc.id, g.name
        ORDER BY cc.birth_month, cc.birth_day, lower(cc.name), cc.id
        ''',
        tuple(params),
    ).all()


def list_unlinked_player_characters():
    return db(
        '''
        SELECT c.id, c.name, u.id AS owner_id, u.tag AS owner_tag
        FROM character c JOIN users u ON u.id = c.owner_user_id
        WHERE c.catalog_id IS NULL
        ORDER BY lower(c.name), c.id
        '''
    ).all()


def sync_catalog_birthday(catalog_id, birth_date):
    if not catalog_id or not birth_date:
        return
    db(
        '''
        UPDATE character_catalog SET birth_month = %s, birth_day = %s
        WHERE id = %s AND birth_month IS NULL
        ''',
        (birth_date.month, birth_date.day, catalog_id),
    ).close()


def resolve_catalog_for_character(name):
    from services.tierlist_catalog import _sync_bundled_characters

    _sync_bundled_characters()
    exact = db(
        '''
        SELECT id FROM character_catalog
        WHERE is_active AND kind = 'game' AND lower(name) = lower(%s)
        ''',
        (name,),
    ).all()
    if len(exact) == 1:
        return exact[0]['id']
    community = db(
        "SELECT id FROM character_catalog WHERE is_active AND kind = 'community' AND lower(name) = lower(%s)",
        (name,),
    ).all()
    if community:
        return community[0]['id']

    character_id = 'community-' + hashlib.sha256(name.casefold().encode()).hexdigest()[:12]
    data = {'id': character_id, 'name': name, 'game': 'community'}
    db(
        '''
        INSERT INTO character_catalog (id, game_code, name, image, kind, data, position)
        SELECT %s, NULL, %s, '/static/api-media-link.svg', 'community', %s::jsonb,
            COALESCE(MAX(position), -1) + 1 FROM character_catalog
        ON CONFLICT (id) DO NOTHING
        ''',
        (character_id, name, json.dumps(data, ensure_ascii=False)),
    ).close()
    return character_id


def link_tag_to_catalog_by_name(tag_id, name, relation):
    db(
        '''
        INSERT INTO tag_character (tag_id, character_id, relation)
        SELECT %s, cc.id, %s
        FROM character_catalog cc
        WHERE lower(cc.name) = lower(%s)
            AND (SELECT COUNT(*) FROM character_catalog matches WHERE lower(matches.name) = lower(%s)) = 1
        ON CONFLICT DO NOTHING
        ''',
        (tag_id, relation, name, name),
    ).close()
    if relation == 'alias':
        db(
            '''
            UPDATE tag_alias ta SET catalog_id = cc.id
            FROM character_catalog cc
            WHERE ta.tag_id = %s AND lower(ta.alias) = lower(%s) AND lower(cc.name) = lower(%s)
                AND (SELECT COUNT(*) FROM character_catalog matches WHERE lower(matches.name) = lower(%s)) = 1
            ''',
            (tag_id, name, name, name),
        ).close()
