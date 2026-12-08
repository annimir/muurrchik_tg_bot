import json

from database.news import _values
from database.queries import db


def _audit(tx, account_id, action, entity_type, entity_id, details=None):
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


def create_staff_news(
    account_id, title, summary, content, is_published,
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
                staff_account_id, cover_image, cover_alt, tags
            ) VALUES (%s, %s, %s, %s, CASE WHEN %s THEN now() END, NULL, %s, %s, %s, %s)
            RETURNING *
            ''',
            (
                title, summary, content, is_published, is_published, account_id,
                cover_image or None, cover_alt or None, tags,
            ),
        ).one()
        _audit(tx, account_id, 'create', 'news', row['id'], {'title': title, 'published': is_published})
        return row


def update_staff_news(
    account_id, news_id, title, summary, content, is_published,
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
        _audit(tx, account_id, 'update', 'news', news_id, {'title': title, 'published': is_published})
        return row


def delete_staff_news(account_id, news_id):
    with db.transaction() as tx:
        row = tx('DELETE FROM news_posts WHERE id = %s RETURNING title', (news_id,)).one()
        if not row:
            raise ValueError('Новость не найдена')
        _audit(tx, account_id, 'delete', 'news', news_id, {'title': row['title']})


def set_staff_media_visibility(account_id, usage_id, is_public):
    with db.transaction() as tx:
        item = tx('SELECT * FROM tag_usage WHERE id = %s FOR UPDATE', (usage_id,)).one()
        if not item:
            raise ValueError('Публикация не найдена')
        if item['media_file_unique_id']:
            tx(
                'UPDATE tag_usage SET is_public = %s WHERE media_file_unique_id = %s',
                (is_public, item['media_file_unique_id']),
            ).close()
        elif item['media_file_id']:
            tx(
                'UPDATE tag_usage SET is_public = %s WHERE media_file_id = %s',
                (is_public, item['media_file_id']),
            ).close()
        elif item['media_url']:
            tx(
                'UPDATE tag_usage SET is_public = %s WHERE media_url = %s',
                (is_public, item['media_url']),
            ).close()
        else:
            tx('UPDATE tag_usage SET is_public = %s WHERE id = %s', (is_public, usage_id)).close()
        _audit(tx, account_id, 'show' if is_public else 'hide', 'tag_usage', usage_id)
