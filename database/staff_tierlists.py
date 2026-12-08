import json

from database.queries import db
from database.staff_audit import record_staff_audit as _audit
from services import tierlist_catalog as catalog


def save_staff_tierlist_character(account_id, character_id, payload, version=None):
    character = catalog.validate_tierlist_catalog([payload])[0]
    if version is not None and character['id'] != character_id:
        raise ValueError('ID существующего персонажа нельзя изменить')
    with db.transaction() as tx:
        tx('SELECT pg_advisory_xact_lock(%s)', (catalog.CATALOG_LOCK_ID,)).close()
        if version is None:
            if tx('SELECT 1 FROM character_catalog WHERE id = %s', (character['id'],)).one():
                raise ValueError('Персонаж с таким ID уже существует')
            row = tx('SELECT COALESCE(MAX(position), -1) + 1 AS position FROM character_catalog').one()
            tx(
                '''
                INSERT INTO character_catalog (
                    id, game_code, name, image, birth_month, birth_day, data, position,
                    updated_by, staff_account_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, NULL, %s)
                ''',
                (
                    character['id'], character['game'], character['name'], character['image'],
                    character.get('birthMonth'), character.get('birthDay'),
                    json.dumps(character, ensure_ascii=False), row['position'], account_id,
                ),
            ).close()
            _audit(tx, account_id, 'create', 'tierlist_catalog', character['id'], {'game': character['game']})
            return character
        current = tx(
            'SELECT lock_version FROM character_catalog WHERE id = %s AND is_active FOR UPDATE',
            (character_id,),
        ).one()
        if not current:
            raise ValueError('Персонаж не найден')
        if current['lock_version'] != version:
            raise catalog.TierListCatalogConflictError('Персонаж уже изменён в другой вкладке')
        tx(
            '''
            UPDATE character_catalog
            SET game_code = %s, name = %s, image = %s, birth_month = %s, birth_day = %s,
                data = %s::jsonb, lock_version = lock_version + 1,
                updated_at = now(), updated_by = NULL, staff_account_id = %s
            WHERE id = %s
            ''',
            (
                character['game'], character['name'], character['image'],
                character.get('birthMonth'), character.get('birthDay'),
                json.dumps(character, ensure_ascii=False), account_id, character_id,
            ),
        ).close()
        _audit(tx, account_id, 'update', 'tierlist_catalog', character_id, {'game': character['game']})
        return character


def save_staff_tierlist_catalog(account_id, payload, expected_version):
    characters = catalog.validate_tierlist_catalog(payload)
    with db.transaction() as tx:
        tx('SELECT pg_advisory_xact_lock(%s)', (catalog.CATALOG_LOCK_ID,)).close()
        rows = tx(
            "SELECT data, birth_month, birth_day FROM character_catalog WHERE is_active AND kind = 'game' ORDER BY position, id",
        ).all()
        current = [catalog._with_birthday(row) for row in rows]
        if catalog.tierlist_catalog_version(current) != expected_version:
            raise catalog.TierListCatalogConflictError('Каталог уже изменён в другой вкладке')
        for position, character in enumerate(characters):
            tx(
                '''
                INSERT INTO character_catalog (
                    id, game_code, name, image, birth_month, birth_day,
                    data, position, is_active, updated_by, staff_account_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, TRUE, NULL, %s)
                ON CONFLICT (id) DO UPDATE SET
                    game_code = EXCLUDED.game_code, name = EXCLUDED.name, image = EXCLUDED.image,
                    birth_month = EXCLUDED.birth_month, birth_day = EXCLUDED.birth_day,
                    data = EXCLUDED.data, position = EXCLUDED.position, is_active = TRUE,
                    lock_version = character_catalog.lock_version + 1,
                    updated_at = now(), updated_by = NULL, staff_account_id = EXCLUDED.staff_account_id
                ''',
                (
                    character['id'], character['game'], character['name'], character['image'],
                    character.get('birthMonth'), character.get('birthDay'),
                    json.dumps(character, ensure_ascii=False), position, account_id,
                ),
            ).close()
        ids = [character['id'] for character in characters]
        tx(
            '''
            UPDATE character_catalog SET is_active = FALSE,
                lock_version = lock_version + 1, updated_at = now(),
                updated_by = NULL, staff_account_id = %s
            WHERE is_active AND kind = 'game' AND id <> ALL(%s)
            ''',
            (account_id, ids),
        ).close()
        _audit(tx, account_id, 'bulk_update', 'tierlist_catalog', 'catalog', {'characters': len(characters)})
    return characters


def delete_staff_tierlist_character(account_id, character_id):
    with db.transaction() as tx:
        tx('SELECT pg_advisory_xact_lock(%s)', (catalog.CATALOG_LOCK_ID,)).close()
        row = tx(
            '''
            UPDATE character_catalog
            SET is_active = FALSE, lock_version = lock_version + 1,
                updated_at = now(), updated_by = NULL, staff_account_id = %s
            WHERE id = %s AND is_active
            RETURNING data
            ''',
            (account_id, character_id),
        ).one()
        if not row:
            raise ValueError('Персонаж не найден')
        _audit(tx, account_id, 'delete', 'tierlist_catalog', character_id, {})
        return row['data']


def list_staff_tier_lists():
    rows = db(
        '''
        SELECT tl.id, tl.user_id, tl.title, tl.author_note, tl.lock_version,
               tl.created_at, tl.updated_at, u.id AS owner_id, u.tag AS owner_tag,
            COALESCE((SELECT array_agg(g.name ORDER BY g.name)
                FROM tier_list_game tlg JOIN games g ON g.code = tlg.game_code
                WHERE tlg.tier_list_id = tl.id), ARRAY[]::text[]) AS game_names,
            COALESCE((SELECT array_agg(tlg.game_code ORDER BY tlg.game_code)
                FROM tier_list_game tlg WHERE tlg.tier_list_id = tl.id), ARRAY[]::text[]) AS game_codes,
            (SELECT COUNT(*) FROM tier_list_entry tle
                WHERE tle.tier_list_id = tl.id AND tle.tier <> 'UNRANKED') AS ranked_count,
            (SELECT COUNT(*) FROM tier_list_entry tle WHERE tle.tier_list_id = tl.id) AS total_count
        FROM tier_list tl JOIN users u ON u.id = tl.user_id
        ORDER BY tl.updated_at DESC, tl.id DESC
        '''
    ).all()
    from database.tierlists import attach_tier_list_previews
    return attach_tier_list_previews(rows)


def get_staff_tier_list(tier_list_id):
    owner = db('SELECT user_id FROM tier_list WHERE id = %s', (tier_list_id,)).one()
    if not owner:
        return None
    from database.tierlists import get_tier_list
    return get_tier_list(tier_list_id, owner['user_id'])


def update_staff_tier_list(
    account_id, tier_list_id, title, game_codes, entries, version,
    tier_descriptions=None, author_note=None,
):
    current = get_staff_tier_list(tier_list_id)
    if not current:
        raise ValueError('Тирлист не найден')
    from database.tierlists import update_tier_list
    return update_tier_list(
        current['user_id'], tier_list_id, title, game_codes, entries, version,
        tier_descriptions, author_note, staff_account_id=account_id,
    )


def delete_staff_tier_list(account_id, tier_list_id):
    with db.transaction() as tx:
        row = tx('DELETE FROM tier_list WHERE id = %s RETURNING title', (tier_list_id,)).one()
        if not row:
            raise ValueError('Тирлист не найден')
        _audit(tx, account_id, 'delete', 'tier_list', tier_list_id, {'title': row['title']})
