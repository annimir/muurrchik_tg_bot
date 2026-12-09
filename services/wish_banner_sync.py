import hashlib
import json
from datetime import datetime, timezone

from database.queries import db
from database.wishes import WISH_GAME_CODES, get_or_create_current_wish_event
from services.external_api_cache import ExternalSourceUnavailable, get_cached_json
from services.wish_catalog import get_item_localization

WISH_FEEDS = {
    'genshin': 'https://api.ennead.cc/mihoyo/genshin/calendar?lang=ru',
    'hsr': 'https://api.ennead.cc/mihoyo/starrail/calendar?lang=ru',
    'zzz': 'https://api.ennead.cc/mihoyo/zenless/calendar?lang=ru',
}
STANDARD_THREE_WEAPONS = {
    'genshin': (
        'Cool Steel', 'Debate Club', 'Black Tassel', 'White Tassel', 'Harbinger of Dawn',
        'Ferrous Shadow', 'Skyrider Sword', 'Skyrider Greatsword', 'Slingshot',
        'Sharpshooter’s Oath', 'Raven Bow', 'Emerald Orb', 'Thrilling Tales of Dragon Slayers',
        'Magic Guide', 'Otherworldly Story', 'Dark Iron Sword', 'Bloodtainted Greatsword',
        'White Iron Greatsword', 'Halberd',
    ),
    'hsr': (
        'Arrows', 'Chorus', 'Cogs', 'Cornucopia', 'Darting Arrow', 'Data Bank', 'Defense',
        'Fine Fruit', 'Hidden Shadow', 'Meditation', 'Meshing Gears', 'Passkey',
        'Pioneering', 'Sagacity', 'Shattered Home', 'The Seriousness of Breakfast',
    ),
    'zzz': (
        'Cinder', 'Gloom', 'Noise', 'Puzzle', 'Rain', 'Silence', 'Starlight',
        'The Restrained', 'Vortex', 'Wilderness',
    ),
}
ITEM_FIELDS = (
    ('characters', 'character'), ('agents', 'character'), ('light_cones', 'weapon'),
    ('weapons', 'weapon'), ('w_engines', 'weapon'),
)


def _timestamp(value):
    if not value:
        return None
    return datetime.fromtimestamp(value, timezone.utc)


def _source_items(raw):
    for field, item_type in ITEM_FIELDS:
        for item in raw.get(field) or []:
            name = item.get('name')
            if not name:
                continue
            rarity = int(item.get('rarity') or 5)
            if rarity not in {3, 4, 5}:
                rarity = 5
            localization = get_item_localization(name)
            canonical = db(
                '''
                SELECT id, name, image, data FROM character_catalog
                WHERE is_active AND (
                    lower(name) = lower(%s) OR lower(COALESCE(data->>'name', '')) = lower(%s)
                )
                LIMIT 1
                ''',
                (name, name),
            ).one()
            if not localization and not canonical:
                continue
            yield {
                'catalog_id': canonical['id'] if canonical else None,
                'name': (canonical.get('data') or {}).get('name', name) if canonical else name,
                'display_name': localization.get('display_name') or (canonical['name'] if canonical else name),
                'image_url': localization.get('local_url') or (canonical['image'] if canonical else None),
                'rarity': rarity,
                'item_type': item_type,
                'featured': True,
            }


def _standard_items(game_code):
    rows = db(
        '''
        SELECT id, name, image, data FROM character_catalog
        WHERE is_active AND game_code = %s AND kind = 'game'
          AND COALESCE(data->>'rarity', '') IN ('4', '5')
        ORDER BY name
        ''',
        (game_code,),
    ).all()
    for row in rows:
        rarity = int(row['data']['rarity'])
        yield {
            'catalog_id': row['id'], 'name': row['data'].get('name', row['name']),
            'display_name': row['name'], 'image_url': row['image'],
            'rarity': rarity, 'item_type': 'character', 'featured': False,
        }
    for name in STANDARD_THREE_WEAPONS[game_code]:
        localization = get_item_localization(name)
        yield {
            'catalog_id': None, 'name': name,
            'display_name': localization.get('display_name') or name,
            'image_url': localization.get('local_url'),
            'rarity': 3, 'item_type': 'weapon', 'featured': False,
        }


def _upsert_banner(event, provider, raw):
    source_id = str(raw.get('id') or hashlib.sha256(
        json.dumps(raw, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest())
    items = list(_source_items(raw))
    if not items:
        return {'status': 'skipped', 'unmapped': True}
    featured_names = {item['name'].casefold() for item in items}
    items.extend(
        item for item in _standard_items(event['game_code'])
        if item['name'].casefold() not in featured_names
    )
    unique_items = []
    seen_names = set()
    for item in items:
        normalized = item['name'].casefold()
        if normalized not in seen_names:
            seen_names.add(normalized)
            unique_items.append(item)
    items = unique_items
    with db.transaction() as tx:
        banner = tx(
            '''
            SELECT * FROM wish_banners
            WHERE event_id = %s AND source_provider = %s AND source_event_id = %s
            FOR UPDATE
            ''',
            (event['id'], provider, source_id),
        ).one()
        if banner and banner['mode'] != 'auto':
            return {'status': 'manual', 'unmapped': False}
        name = raw.get('name') or raw.get('banner_type') or raw.get('version') or f'Баннер {source_id}'
        if banner:
            banner_id = banner['id']
            tx(
                '''
                UPDATE wish_banners SET name = %s, starts_at = %s, ends_at = %s, source_data = %s::jsonb
                WHERE id = %s
                ''',
                (name, _timestamp(raw.get('start_time')), _timestamp(raw.get('end_time')),
                 json.dumps(raw, ensure_ascii=False), banner_id),
            ).close()
            status = 'updated'
        else:
            banner_id = tx(
                '''
                INSERT INTO wish_banners (
                    event_id, name, mode, source_provider, source_event_id, starts_at, ends_at, source_data
                ) VALUES (%s, %s, 'auto', %s, %s, %s, %s, %s::jsonb) RETURNING id
                ''',
                (
                    event['id'], name, provider, source_id,
                    _timestamp(raw.get('start_time')), _timestamp(raw.get('end_time')),
                    json.dumps(raw, ensure_ascii=False),
                ),
            ).one()['id']
            status = 'created'
        tx('DELETE FROM wish_items WHERE banner_id = %s', (banner_id,)).close()
        for position, item in enumerate(items):
            tx(
                '''
                INSERT INTO wish_items (
                    banner_id, catalog_id, name, rarity, item_type, featured,
                    image_url, display_name, sort_order
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ''',
                (
                    banner_id, item['catalog_id'], item['name'], item['rarity'], item['item_type'],
                    item['featured'], item['image_url'], item['display_name'], position,
                ),
            ).close()
    return {'status': status, 'unmapped': False}


def sync_wish_banners(feeds=None, game_codes=WISH_GAME_CODES):
    results = {}
    for game_code in game_codes:
        try:
            payload = feeds[game_code] if feeds is not None else get_cached_json(
                f'ennead:calendar:{game_code}', WISH_FEEDS[game_code],
            )
            event = get_or_create_current_wish_event(game_code)
            stats = {'created': 0, 'updated': 0, 'skipped': 0, 'manual': 0, 'unmapped': 0}
            for raw in payload.get('banners', []):
                result = _upsert_banner(event, f'ennead:{game_code}', raw)
                stats[result['status']] += 1
                stats['unmapped'] += int(result['unmapped'])
            results[game_code] = stats
        except ExternalSourceUnavailable:
            results[game_code] = {'error': 'Внешний источник временно недоступен'}
    return results
