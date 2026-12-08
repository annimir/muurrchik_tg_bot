import json
from datetime import datetime, timezone

from database.queries import db


def _values(title, summary, content, cover_alt='', tags=()):
    title = title.strip()
    summary = summary.strip()
    content = content.strip()
    cover_alt = cover_alt.strip()
    if not 1 <= len(title) <= 120:
        raise ValueError('Заголовок должен содержать от 1 до 120 символов')
    if not 1 <= len(summary) <= 300:
        raise ValueError('Краткое описание должно содержать от 1 до 300 символов')
    if not 1 <= len(content) <= 20000:
        raise ValueError('Текст новости должен содержать от 1 до 20000 символов')
    if len(cover_alt) > 200:
        raise ValueError('Описание обложки должно содержать не более 200 символов')
    normalized_tags = []
    for tag in tags:
        tag = tag.strip().lstrip('#').strip()
        if not tag:
            continue
        if len(tag) > 50:
            raise ValueError('Каждый тег должен содержать не более 50 символов')
        if tag.casefold() not in {value.casefold() for value in normalized_tags}:
            normalized_tags.append(tag)
    if len(normalized_tags) > 10:
        raise ValueError('Можно указать не более 10 тегов')
    return title, summary, content, cover_alt, normalized_tags


def _audit(tx, admin_tg_id, action, news_id, details):
    tx(
        '''
        INSERT INTO admin_audit_log (admin_tg_id, action, entity_type, entity_id, details)
        VALUES (%s, %s, 'news', %s, %s::jsonb)
        ''',
        (admin_tg_id, action, str(news_id), json.dumps(details, ensure_ascii=False)),
    ).close()


def _public_select():
    return '''
        SELECT n.*, u.id AS author_id, COALESCE(u.tag, staff.display_name) AS author_tag
        FROM news_posts n LEFT JOIN users u ON u.tg_id = n.created_by
        LEFT JOIN staff_accounts staff ON staff.id = n.staff_account_id
    '''


def list_public_news(limit=None, tag='', game=''):
    query = _public_select() + ' WHERE n.is_published'
    params = []
    if tag:
        query += ' AND %s = ANY(n.tags)'
        params.append(tag)
    if game == 'community':
        query += ' AND n.external_id IS NULL'
    elif game:
        query += ' AND n.external_game = %s'
        params.append(game)
    query += ' ORDER BY n.published_at DESC, n.id DESC'
    if limit is not None:
        query += ' LIMIT %s'
        params.append(limit)
    return db(query, tuple(params)).all()


def list_home_news():
    admin_news = db(
        _public_select() + '''
            WHERE n.is_published AND n.external_id IS NULL
            ORDER BY n.published_at DESC, n.id DESC LIMIT 3
        ''',
    ).all()
    game_codes = ['genshin', 'hsr', 'zzz', 'hi3', 'petitplanet']
    game_rows = db(
        '''
        WITH ranked AS (
            SELECT n.*, u.id AS author_id, u.tag AS author_tag,
                row_number() OVER (
                    PARTITION BY n.external_game
                    ORDER BY n.published_at DESC, n.id DESC
                ) AS game_position
            FROM news_posts n LEFT JOIN users u ON u.tg_id = n.created_by
            WHERE n.is_published AND n.external_game = ANY(%s)
        )
        SELECT * FROM ranked WHERE game_position <= 2
        ORDER BY array_position(%s, external_game), published_at DESC, id DESC
        ''',
        (game_codes, game_codes),
    ).all()
    if len(game_rows) < 10:
        game_rows.extend(db(
            _public_select() + '''
                WHERE n.is_published AND n.external_game = ANY(%s) AND NOT n.id = ANY(%s)
                ORDER BY n.published_at DESC, n.id DESC LIMIT %s
            ''',
            (game_codes, [row['id'] for row in game_rows], 10 - len(game_rows)),
        ).all())
    return {'admin': admin_news, 'games': game_rows}


def get_public_news(news_id):
    return db(
        _public_select() + ' WHERE n.id = %s AND n.is_published', (news_id,),
    ).one()


def list_admin_news():
    return db('SELECT * FROM news_posts ORDER BY created_at DESC, id DESC').all()


def get_admin_news(news_id):
    return db('SELECT * FROM news_posts WHERE id = %s', (news_id,)).one()


def list_news_tags():
    return db(
        '''
        SELECT DISTINCT unnest(tags) AS name FROM news_posts
        WHERE is_published ORDER BY name
        ''',
    ).all()


def create_news(
    admin_tg_id, title, summary, content, is_published,
    cover_image=None, cover_alt='', tags=(),
):
    title, summary, content, cover_alt, tags = _values(
        title, summary, content, cover_alt, tags,
    )
    with db.transaction() as tx:
        row = tx(
            '''
            INSERT INTO news_posts (
                title, summary, content, is_published, published_at, created_by,
                cover_image, cover_alt, tags
            ) VALUES (%s, %s, %s, %s, CASE WHEN %s THEN now() END, %s, %s, %s, %s)
            RETURNING *
            ''',
            (
                title, summary, content, is_published, is_published, admin_tg_id,
                cover_image or None, cover_alt or None, tags,
            ),
        ).one()
        _audit(tx, admin_tg_id, 'create', row['id'], {'title': title, 'published': is_published})
        return row


def update_news(
    admin_tg_id, news_id, title, summary, content, is_published,
    cover_image=None, cover_alt='', tags=(),
):
    title, summary, content, cover_alt, tags = _values(
        title, summary, content, cover_alt, tags,
    )
    with db.transaction() as tx:
        row = tx(
            '''
            UPDATE news_posts
            SET title = %s, summary = %s, content = %s, is_published = %s,
                published_at = CASE
                    WHEN %s THEN COALESCE(published_at, now())
                    ELSE published_at
                END,
                cover_image = %s, cover_alt = %s, tags = %s, updated_at = now()
            WHERE id = %s RETURNING *
            ''',
            (
                title, summary, content, is_published, is_published,
                cover_image or None, cover_alt or None, tags, news_id,
            ),
        ).one()
        if not row:
            raise ValueError('Новость не найдена')
        _audit(tx, admin_tg_id, 'update', news_id, {'title': title, 'published': is_published})
        return row


def delete_news(admin_tg_id, news_id):
    with db.transaction() as tx:
        row = tx('DELETE FROM news_posts WHERE id = %s RETURNING title', (news_id,)).one()
        if not row:
            raise ValueError('Новость не найдена')
        _audit(tx, admin_tg_id, 'delete', news_id, {'title': row['title']})


def mark_news_telegram_sent(news_id, message_id):
    return db(
        '''
        UPDATE news_posts SET telegram_message_id = %s, telegram_sent_at = now()
        WHERE id = %s RETURNING *
        ''',
        (message_id, news_id),
    ).one()


def list_external_news(game_code):
    return db(
        'SELECT * FROM news_posts WHERE external_game = %s ORDER BY external_created_at DESC',
        (game_code,),
    ).all()


def import_external_news(post):
    title, summary, content, cover_alt, tags = _values(
        post['title'], post['summary'], post['content'], post.get('cover_alt', ''),
        post.get('tags', ()),
    )
    external_id = str(post['external_id'])
    external_game = post['external_game']
    created_at = int(post['created_at'])
    modified_at = int(post.get('last_modified') or 0)
    existing = db(
        'SELECT * FROM news_posts WHERE external_source = %s AND external_id = %s',
        ('hoyolab', external_id),
    ).one()
    if existing and (
        existing['is_published'] and modified_at <= existing['external_last_modified']
    ):
        return existing, 'unchanged'

    if existing:
        row = db(
            '''
            UPDATE news_posts SET title = %s, summary = %s, content = %s,
                cover_image = %s, cover_alt = %s, tags = %s, external_url = %s,
                external_category = %s, external_created_at = %s,
                external_last_modified = %s, is_published = TRUE,
                published_at = COALESCE(published_at, to_timestamp(%s)), updated_at = now()
            WHERE id = %s RETURNING *
            ''',
            (
                title, summary, content, post.get('cover_image') or None, cover_alt or None,
                tags, post['external_url'], post['external_category'], created_at, modified_at,
                created_at, existing['id'],
            ),
        ).one()
        if row is None:
            return existing, 'unchanged'
        return row, 'updated'

    published_at = datetime.fromtimestamp(created_at, timezone.utc)
    row = db(
        '''
        INSERT INTO news_posts (
            title, summary, content, is_published, published_at, created_by,
            cover_image, cover_alt, tags, external_source, external_id, external_url,
            external_game, external_category, external_created_at, external_last_modified
        ) VALUES (
            %s, %s, %s, TRUE, %s, NULL, %s, %s, %s, 'hoyolab', %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (external_source, external_id) WHERE external_id IS NOT NULL DO NOTHING
        RETURNING *
        ''',
        (
            title, summary, content, published_at, post.get('cover_image') or None,
            cover_alt or None, tags, external_id, post['external_url'], external_game,
            post['external_category'], created_at, modified_at,
        ),
    ).one()
    if row is None:
        existing = db(
            'SELECT * FROM news_posts WHERE external_source = %s AND external_id = %s',
            ('hoyolab', external_id),
        ).one()
        return existing, 'unchanged'
    return row, 'created'
