import json
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class HoyoVerseNewsTests(PostgresTestCase):
    async def test_structured_content_and_confirmed_calendar_periods(self):
        from services.hoyoverse_news import structured_content_to_markdown, structured_image_urls
        from services.petitplanet_calendar import UTC_PLUS_8, parse_event_period

        structured = json.dumps([
            {'insert': 'Важная новость'},
            {'insert': '\n', 'attributes': {'header': 4}},
            {'insert': 'Полужирный', 'attributes': {'bold': True}},
            {'insert': '\n- обычный текст\n'},
            {'insert': 'Пункт'},
            {'insert': '\n', 'attributes': {'list': 'bullet'}},
            {'insert': {'image': 'https://upload-os-bbs.hoyolab.com/image.png'}},
            {'insert': '\n'},
        ])
        self.assertEqual(
            structured_image_urls(structured), ['https://upload-os-bbs.hoyolab.com/image.png'],
        )
        markdown = structured_content_to_markdown(
            structured, {'https://upload-os-bbs.hoyolab.com/image.png': '/media/news/local.webp'},
        )
        self.assertIn('## Важная новость', markdown)
        self.assertIn('**Полужирный**', markdown)
        self.assertIn('- Пункт', markdown)
        self.assertIn('![Изображение из публикации HoYoLAB](/media/news/local.webp)', markdown)

        content = (
            '## ⭐Время события⭐\nС момента релиза 4 декабря 2026 г. '
            'до 3 января 2027 г., 05:59:59 (UTC+8)\n## ⭐Условия участия⭐'
        )
        start, end = parse_event_period(content)
        self.assertEqual(
            start, int(datetime(2026, 12, 4, 9, tzinfo=UTC_PLUS_8).timestamp()),
        )
        self.assertEqual(
            end, int(datetime(2027, 1, 3, 5, 59, 59, tzinfo=UTC_PLUS_8).timestamp()),
        )
        reversed_time = (
            '⭐Время события⭐ С момента открытия серверов после релиза 4 декабря 2026 года '
            'до 05:29:59 24 февраля 2027 года (UTC+8)'
        )
        self.assertEqual(
            parse_event_period(reversed_time)[1],
            int(datetime(2027, 2, 24, 5, 29, 59, tzinfo=UTC_PLUS_8).timestamp()),
        )
        self.assertIsNone(parse_event_period(content.replace('(UTC+8)', '(по времени сервера)')))
        self.assertIsNone(parse_event_period('⭐Время события⭐ Бессрочно с момента релиза (UTC+8)'))

    async def test_import_is_deduplicated_and_localizes_cover_and_inline_image(self):
        from database.news import get_public_news, update_news
        from services.hoyoverse_news import HoYoverseNewsImporter
        from services.news_markdown import render_news_markdown, telegram_news_text
        from web.media import TelegramMediaStore

        store = TelegramMediaStore('data/test-media', '123456:test-token')
        saved = []
        image = Path('web/static/tierlists/characters/furina.webp').read_bytes()

        async def save_external(url, client):
            file_id = store.save_image(image)
            saved.append(file_id)
            return file_id

        store.save_external_image = AsyncMock(side_effect=save_external)
        importer = HoYoverseNewsImporter(MagicMock(), media_store=store)
        full_post = {'post': {
            'subject': 'Описание события «Письмо Планетянину»',
            'last_modify_time': 0,
            'structured_content': json.dumps([
                {'insert': 'Время события'},
                {'insert': '\n', 'attributes': {'header': 4}},
                {'insert': 'С момента релиза 4 декабря 2026 г. до 3 января 2027 г., 05:59:59 (UTC+8)'},
                {'insert': {'video': 'https://upload-os-bbs.hoyolab.com/video.mp4'}},
                {'insert': '\n'},
                {'insert': {'image': 'https://upload-os-bbs.hoyolab.com/inline.webp'}},
                {'insert': '\n'},
            ]),
        }}
        item = {
            'id': '47653349', 'title': 'Письмо Планетянину', 'description': 'Описание события',
            'created_at': 1796344226, 'banner': 'https://upload-os-bbs.hoyolab.com/cover.webp',
            'url': 'https://www.hoyolab.com/article/47653349', 'category': 'notices',
        }
        try:
            with patch.object(importer, '_full_post', new=AsyncMock(return_value=full_post)):
                post, status = await importer.import_post('petitplanet', item)
                self.assertEqual(status, 'created')
                self.assertTrue(post['is_published'])
                self.assertEqual(post['external_game'], 'petitplanet')
                self.assertEqual(post['external_category'], 'notices')
                self.assertEqual(post['tags'], ['Petit Planet', 'HoYoLAB', 'уведомление'])
                self.assertTrue(post['cover_image'].startswith('/media/news/'))
                self.assertIn('![Изображение из публикации HoYoLAB](/media/news/', post['content'])
                self.assertIn('[Видео из публикации](https://upload-os-bbs.hoyolab.com/video.mp4)', post['content'])
                self.assertIn('<video src="https://upload-os-bbs.hoyolab.com/video.mp4"', render_news_markdown(post['content']))
                self.assertIn('[Открыть оригинал на HoYoLAB](https://www.hoyolab.com/article/47653349)', post['content'])
                self.assertEqual(store.save_external_image.await_count, 2)
                self.assertEqual(get_public_news(post['id'])['external_id'], '47653349')
                self.assertIn('<img src="/media/news/', render_news_markdown(post['content']))
                self.assertNotIn('<img', telegram_news_text(post))

                repeated, status = await importer.import_post('petitplanet', item, post)
                self.assertEqual(status, 'unchanged')
                self.assertEqual(repeated['id'], post['id'])
                self.assertEqual(store.save_external_image.await_count, 2)

                full_post['post']['last_modify_time'] = 10
                full_post['post']['subject'] = 'Обновлённое описание события'
                item['last_modified'] = 10
                updated, status = await importer.import_post('petitplanet', item, post)
                self.assertEqual(status, 'updated')
                self.assertTrue(updated['is_published'])
                self.assertEqual(updated['title'], 'Обновлённое описание события')

            published = update_news(
                100, post['id'], post['title'], post['summary'], post['content'], True,
                post['cover_image'], post['cover_alt'], post['tags'],
            )
            self.assertTrue(published['is_published'])
            self.assertEqual(published['published_at'], post['published_at'])
            self.assertEqual(get_public_news(post['id'])['external_id'], '47653349')
        finally:
            for file_id in saved:
                store.delete_local(file_id)

    async def test_first_sync_takes_only_three_latest_posts_per_game(self):
        from services.hoyoverse_news import HoYoverseNewsImporter

        importer = HoYoverseNewsImporter(MagicMock(), media_store=MagicMock())
        items = [
            {'id': str(index), 'created_at': index, 'title': f'Новость {index}'}
            for index in range(1, 6)
        ]
        with (
            patch.object(importer, '_feed', new=AsyncMock(return_value=items)),
            patch.object(importer, 'import_post', new=AsyncMock(return_value=({}, 'created'))) as imported,
        ):
            stats = await importer.sync_game('genshin')
        self.assertEqual(stats['created'], 3)
        self.assertEqual(stats['errors'], 0)
        self.assertEqual(
            [call.args[1]['id'] for call in imported.await_args_list], ['3', '4', '5'],
        )

    async def test_petitplanet_sync_includes_older_current_event_descriptions(self):
        from services.hoyoverse_news import HoYoverseNewsImporter

        importer = HoYoverseNewsImporter(MagicMock(), media_store=MagicMock())
        items = [
            {'id': str(index), 'created_at': index, 'title': f'Новость {index}', 'category': 'info'}
            for index in range(2, 6)
        ]
        items.append({
            'id': '1', 'created_at': 1, 'title': 'Описание события «Письмо Планетянину»',
            'category': 'notices',
        })
        with (
            patch.object(importer, '_feed', new=AsyncMock(side_effect=[[], items, []])),
            patch.object(importer, 'import_post', new=AsyncMock(return_value=({}, 'created'))) as imported,
        ):
            await importer.sync_game('petitplanet')
        self.assertEqual(
            [call.args[1]['id'] for call in imported.await_args_list], ['1', '3', '4', '5'],
        )

    async def test_sync_selects_published_post_modified_at_source(self):
        from services.hoyoverse_news import HoYoverseNewsImporter

        importer = HoYoverseNewsImporter(MagicMock(), media_store=MagicMock())
        item = {
            'id': '1', 'created_at': 100, 'last_modified': 10,
            'title': 'Обновлённая новость', 'category': 'info',
        }
        existing = {
            'external_id': '1', 'external_created_at': 100,
            'external_last_modified': 5, 'is_published': True,
        }
        with (
            patch.object(importer, '_feed', new=AsyncMock(side_effect=[[], [item], []])),
            patch('services.hoyoverse_news.list_external_news', return_value=[existing]),
            patch.object(importer, 'import_post', new=AsyncMock(return_value=({}, 'updated'))) as imported,
        ):
            stats = await importer.sync_game('genshin')
        self.assertEqual(stats['updated'], 1)
        imported.assert_awaited_once_with('genshin', item, existing)

    async def test_home_news_has_two_posts_per_game_and_fills_missing_games(self):
        from fastapi.testclient import TestClient
        from database.news import create_news, import_external_news, list_home_news
        from web.app import create_app

        admins = [
            create_news(100, f'Админская новость {index}', 'Кратко', 'Текст', True)
            for index in range(1, 5)
        ]

        def external(external_id, game, title, created, published=True):
            post, _ = import_external_news({
                'title': title, 'summary': title, 'content': 'Текст', 'tags': [game],
                'external_id': external_id,
                'external_url': f'https://www.hoyolab.com/article/{external_id}',
                'external_game': game, 'external_category': 'info', 'created_at': created,
            })
            queries.db(
                'UPDATE news_posts SET is_published = %s WHERE id = %s', (published, post['id']),
            ).close()
            return post

        external('99', 'genshin', 'Genshin четвёртая', 50)
        external('100', 'genshin', 'Genshin третья', 100)
        external('101', 'genshin', 'Genshin вторая', 200)
        external('106', 'genshin', 'Genshin последняя', 250)
        external('102', 'hsr', 'HSR последняя', 300)
        external('107', 'zzz', 'ZZZ последняя', 350)
        external('103', 'hi3', 'HI3 последняя', 400)
        external('104', 'petitplanet', 'Petit Planet последняя', 500)
        external('105', 'hsr', 'HSR неопубликованный черновик', 600, published=False)

        home = list_home_news()
        self.assertEqual([row['id'] for row in home['admin']], [admins[3]['id'], admins[2]['id'], admins[1]['id']])
        self.assertEqual([row['title'] for row in home['games']], [
            'Genshin последняя', 'Genshin вторая', 'HSR последняя',
            'ZZZ последняя', 'HI3 последняя', 'Petit Planet последняя',
            'Genshin третья', 'Genshin четвёртая',
        ])

        client = TestClient(create_app())
        try:
            response = client.get('/')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn('Последние новости игр', response.text)
            self.assertLess(response.text.index(admins[3]['title']), response.text.index('Genshin последняя'))
            self.assertNotIn('Админская новость 1', response.text)
            self.assertNotIn('HSR неопубликованный черновик', response.text)
            genshin_page = client.get('/news?game=genshin')
            self.assertIn('Genshin последняя', genshin_page.text)
            self.assertNotIn('HSR последняя', genshin_page.text)
            community_page = client.get('/news?game=community')
            self.assertIn(admins[3]['title'], community_page.text)
            self.assertNotIn('Genshin последняя', community_page.text)
            api = client.get('/api/v1/news')
            genshin = next(item for item in api.json() if item['title'] == 'Genshin последняя')
            self.assertEqual(genshin['source'], 'hoyolab')
            self.assertEqual(genshin['gameCode'], 'genshin')
            self.assertEqual(genshin['gameName'], 'Genshin Impact')
            detail = client.get(f'/api/v1/news/{genshin["id"]}').json()
            self.assertEqual(detail['source'], 'hoyolab')
            self.assertEqual(detail['gameCode'], 'genshin')
        finally:
            client.close()

    async def test_petitplanet_feed_combines_community_and_imported_events(self):
        from services.petitplanet_calendar import get_petitplanet_calendar

        community = {'data': {'list': [{
            'id': '10', 'name': 'Конкурс', 'desc': 'Описание', 'start': '1800000000',
            'end': '1800100000', 'banner_url': 'https://upload-os-bbs.hoyolab.com/event.webp',
        }]}}
        imported = [{
            'external_id': '20', 'title': 'Описание события «Письмо Планетянину»',
            'summary': 'Внутриигровое событие', 'content': (
                '⭐Время события⭐ С момента релиза 4 декабря 2026 г. '
                'до 3 января 2027 г., 05:59:59 (UTC+8)'
            ),
            'cover_image': '/media/news/cover.webp',
            'external_url': 'https://www.hoyolab.com/article/20',
        }]
        with (
            patch('services.petitplanet_calendar.get_cached_json', return_value=community),
            patch('services.petitplanet_calendar.list_external_news', return_value=imported),
        ):
            feed = get_petitplanet_calendar()
        self.assertEqual(feed['banners'], [])
        self.assertEqual(feed['challenges'], [])
        self.assertEqual(len(feed['events']), 2)
        events = {item['id']: item for item in feed['events']}
        self.assertEqual(events['community-10']['url'], 'https://www.hoyolab.com/article/10')
        self.assertEqual(events['in-game-20']['type_name'], 'In-Game')
        self.assertEqual(events['in-game-20']['image_url'], 'http://testserver/media/news/cover.webp')
