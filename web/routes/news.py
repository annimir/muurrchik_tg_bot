from fastapi import APIRouter, HTTPException, Request

from database.news import get_public_news, list_news_tags, list_public_news
from services.news_markdown import render_news_markdown
from web.media import get_media_store
from web.rendering import templates

router = APIRouter()


@router.get('/news', name='news_page')
async def news_page(request: Request, tag: str = '', game: str = ''):
    tag = tag.strip()
    game = game.strip()
    games = [
        ('community', 'Сообщество'), ('genshin', 'Genshin Impact'),
        ('hsr', 'Honkai: Star Rail'), ('zzz', 'Zenless Zone Zero'),
        ('hi3', 'Honkai Impact 3rd'),
        ('petitplanet', 'Petit Planet'),
    ]
    if game not in {code for code, _ in games}:
        game = ''
    return templates.TemplateResponse(
        request=request,
        name='news.html',
        context={
            'posts': list_public_news(tag=tag, game=game),
            'tags': list_news_tags(),
            'games': games,
            'selected_tag': tag,
            'selected_game': game,
            'active_page': 'news',
        },
    )


@router.get('/news/{news_id}', name='news_detail')
async def news_detail(request: Request, news_id: int):
    post = get_public_news(news_id)
    if not post:
        raise HTTPException(status_code=404, detail='Новость не найдена')
    return templates.TemplateResponse(
        request=request,
        name='news_detail.html',
        context={
            'post': post,
            'content_html': render_news_markdown(post['content']),
            'active_page': 'news',
        },
    )


@router.get('/media/news/{filename}', name='news_cover_image')
async def news_cover_image(filename: str):
    return get_media_store().get_local_response(f'local:{filename}')
