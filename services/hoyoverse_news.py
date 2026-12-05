import asyncio
import html
import json
import logging
import re
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException

from database.news import import_external_news, list_external_news
from web.media import get_media_store

logger = logging.getLogger(__name__)

GAMES = {
    'genshin': {'code': 'genshin', 'name': 'Genshin Impact'},
    'starrail': {'code': 'hsr', 'name': 'Honkai: Star Rail'},
    'zenless': {'code': 'zzz', 'name': 'Zenless Zone Zero'},
    'honkai': {'code': 'hi3', 'name': 'Honkai Impact 3rd'},
    'petitplanet': {'code': 'petitplanet', 'name': 'Petit Planet'},
}
CATEGORIES = {'notices': 'уведомление', 'info': 'информация', 'events': 'событие'}
POST_URL = 'https://bbs-api-os.hoyolab.com/community/post/wapi/getPostFull'


def _limited(value, limit):
    value = re.sub(r'\s+', ' ', str(value or '')).strip()
    if len(value) <= limit:
        return value
    shortened = value[:limit - 1].rsplit(' ', 1)[0].rstrip() or value[:limit - 1].rstrip()
    return shortened + '…'


def _safe_link(value):
    try:
        parsed = urlparse(str(value))
    except ValueError:
        return None
    return str(value) if parsed.scheme == 'https' and parsed.netloc else None


def _inline_markdown(value, attributes):
    if attributes.get('code'):
        value = f'`{value}`'
    if attributes.get('strike'):
        value = f'~~{value}~~'
    if attributes.get('underline'):
        value = f'__{value}__'
    if attributes.get('italic'):
        value = f'*{value}*'
    if attributes.get('bold'):
        value = f'**{value}**'
    link = _safe_link(attributes.get('link'))
    return f'[{value}]({link})' if link else value


def _structured_operations(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    return value if isinstance(value, list) else []


def structured_image_urls(value):
    urls = []
    for operation in _structured_operations(value):
        insert = operation.get('insert') if isinstance(operation, dict) else None
        url = insert.get('image') if isinstance(insert, dict) else None
        url = _safe_link(url)
        if url and url not in urls:
            urls.append(url)
    return urls


def structured_content_to_markdown(value, image_urls=None):
    image_urls = image_urls or {}
    lines = []
    current = ''

    def finish_line(attributes=None):
        nonlocal current
        attributes = attributes or {}
        line = current.rstrip()
        if line:
            if attributes.get('header'):
                line = '## ' + line
            elif attributes.get('list'):
                line = '- ' + line
            elif attributes.get('blockquote'):
                line = '> ' + line
        lines.append(line)
        current = ''

    for operation in _structured_operations(value):
        if not isinstance(operation, dict):
            continue
        insert = operation.get('insert', '')
        attributes = operation.get('attributes') or {}
        if isinstance(insert, str):
            parts = insert.split('\n')
            for index, part in enumerate(parts):
                if part:
                    current += _inline_markdown(part, attributes)
                if index < len(parts) - 1:
                    finish_line(attributes)
            continue
        if not isinstance(insert, dict):
            continue
        if current:
            finish_line()
        image = insert.get('image')
        if image:
            local_url = image_urls.get(image, image)
            alt = _limited(attributes.get('alt') or 'Изображение из публикации HoYoLAB', 200)
            lines.extend([f'![{alt}]({local_url})', ''])
            continue
        video = insert.get('video')
        video_url = _safe_link(video if isinstance(video, str) else video.get('url') if isinstance(video, dict) else None)
        if video_url:
            lines.extend([f'[Видео из публикации]({video_url})', ''])
    if current:
        finish_line()

    output = []
    for line in lines:
        if line or (output and output[-1]):
            output.append(line)
    return '\n'.join(output).strip()


def _fallback_content(post):
    content = post.get('content') or post.get('desc') or ''
    return html.unescape(re.sub(r'<[^>]+>', '', content)).strip()


class HoYoverseNewsImporter:
    def __init__(self, client, media_store=None):
        self.client = client
        self.media_store = media_store or get_media_store()

    async def _json(self, url, **params):
        response = await self.client.get(
            url,
            params=params,
            headers={'Accept': 'application/json', 'x-rpc-language': 'ru-ru'},
        )
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict) and payload.get('retcode', 0) != 0:
            raise ValueError('HoYoLAB вернул ошибку')
        return payload

    async def _feed(self, game, category):
        return await self._json(
            f'https://api.ennead.cc/mihoyo/{game}/news/{category}', lang='ru',
        )

    async def _full_post(self, post_id):
        payload = await self._json(POST_URL, post_id=post_id)
        return payload.get('data', {}).get('post', {})

    async def _localize_images(self, urls):
        localized = {}
        for url in urls:
            try:
                saved = await self.media_store.save_external_image(url, self.client)
                localized[url] = '/media/news/' + saved.removeprefix('local:')
            except (httpx.HTTPError, HTTPException, OSError, ValueError) as exc:
                logger.warning('Не удалось сохранить изображение HoYoLAB: %s', type(exc).__name__)
        return localized

    async def import_post(self, slug, item, existing=None):
        game = GAMES[slug]
        full = await self._full_post(item['id'])
        post = full.get('post', {})
        last_modified = int(post.get('last_modify_time') or item.get('last_modified') or 0)
        if existing and (
            existing['is_published'] and last_modified <= existing['external_last_modified']
        ):
            return existing, 'unchanged'
        structured = post.get('structured_content')
        image_urls = structured_image_urls(structured)
        banner = _safe_link(item.get('banner'))
        if banner and banner not in image_urls:
            image_urls.append(banner)
        localized = await self._localize_images(image_urls)
        content = structured_content_to_markdown(structured, localized) or _fallback_content(post)
        source_url = _safe_link(item.get('url')) or f'https://www.hoyolab.com/article/{item["id"]}'
        if len(content) > 19000:
            content = content[:19000].rsplit('\n', 1)[0].rstrip() + '\n…'
        if content:
            content += f'\n\n---\n\n[Открыть оригинал на HoYoLAB]({source_url})'
        content = content.strip()
        title = _limited(post.get('subject') or item.get('title'), 120)
        if not title or not content:
            raise ValueError('Публикация HoYoLAB не содержит заголовок или текст')
        cover = localized.get(banner) if banner else None
        if not cover and image_urls:
            cover = next((localized[url] for url in image_urls if url in localized), None)
        return import_external_news({
            'title': title,
            'summary': _limited(item.get('description') or post.get('desc') or title, 300),
            'content': content,
            'cover_image': cover,
            'cover_alt': _limited(f'Обложка: {title}', 200),
            'tags': [game['name'], 'HoYoLAB', CATEGORIES[item['category']]],
            'external_id': str(item['id']),
            'external_url': source_url,
            'external_game': game['code'],
            'external_category': item['category'],
            'created_at': int(item['created_at']),
            'last_modified': last_modified,
        })

    async def sync_game(self, slug):
        game = GAMES[slug]
        results = await asyncio.gather(
            *(self._feed(slug, category) for category in CATEGORIES), return_exceptions=True,
        )
        items = {}
        errors = 0
        for category, result in zip(CATEGORIES, results, strict=True):
            if isinstance(result, Exception):
                errors += 1
                logger.warning('Не удалось получить новости %s/%s: %s', slug, category, type(result).__name__)
                continue
            for item in result:
                if not isinstance(item, dict) or not item.get('id') or not item.get('created_at'):
                    continue
                items[str(item['id'])] = {**item, 'category': category}

        existing = list_external_news(game['code'])
        by_id = {row['external_id']: row for row in existing}
        ordered = sorted(items.values(), key=lambda item: int(item['created_at']), reverse=True)
        if existing:
            latest = max(row['external_created_at'] for row in existing)
            selected = [
                item for item in ordered
                if str(item['id']) not in by_id and int(item['created_at']) > latest
            ]
            selected.extend(
                item for item in ordered if str(item['id']) in by_id
                and (
                    not by_id[str(item['id'])]['is_published']
                    or int(item.get('last_modified') or 0)
                    > by_id[str(item['id'])]['external_last_modified']
                )
            )
        else:
            selected = ordered[:3]
        if slug == 'petitplanet':
            selected_ids = {str(item['id']) for item in selected}
            selected.extend(
                item for item in ordered if str(item['id']) not in by_id
                and str(item['id']) not in selected_ids
                and item['category'] in {'notices', 'info'}
                and re.search(r'Описание события|Астральн\w* призыв', item.get('title') or '', re.I)
            )
        selected.sort(key=lambda item: int(item['created_at']))

        stats = {'created': 0, 'updated': 0, 'unchanged': 0, 'errors': errors}
        for item in selected:
            try:
                _, status = await self.import_post(slug, item, by_id.get(str(item['id'])))
                stats[status] += 1
            except (httpx.HTTPError, HTTPException, OSError, TypeError, ValueError) as exc:
                stats['errors'] += 1
                logger.warning('Не удалось импортировать новость %s/%s: %s', slug, item['id'], type(exc).__name__)
        return stats

    async def sync(self):
        total = {'created': 0, 'updated': 0, 'unchanged': 0, 'errors': 0}
        for slug in GAMES:
            stats = await self.sync_game(slug)
            for key in total:
                total[key] += stats[key]
        logger.info('Синхронизация новостей HoYoverse: %s', total)
        return total


async def sync_hoyoverse_news():
    async with httpx.AsyncClient(timeout=45, follow_redirects=True) as client:
        return await HoYoverseNewsImporter(client).sync()
