from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile

from config.config import config
from database.news import get_admin_news, list_admin_news
from database.staff_content import create_staff_news, delete_staff_news, update_staff_news
from services.hoyoverse_news import sync_hoyoverse_news
from web.media import get_media_store
from web.news_cover import apply_news_cover, delete_news_cover
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff/news')
NEWS_MANAGER = require_staff_permission('news:manage')


def _absolute_media(path):
    if path and path.startswith('/media/'):
        return f'{config.web_public_base_url.rstrip("/")}{path}'
    return path


def _news_payload(post):
    return {
        'id': post['id'], 'title': post['title'], 'summary': post['summary'],
        'content': post['content'], 'isPublished': post['is_published'],
        'publishedAt': post['published_at'].isoformat() if post['published_at'] else None,
        'createdAt': post['created_at'].isoformat(), 'updatedAt': post['updated_at'].isoformat(),
        'coverImage': _absolute_media(post['cover_image']), 'coverAlt': post['cover_alt'] or '',
        'tags': post['tags'], 'externalUrl': post['external_url'],
        'externalGame': post['external_game'],
    }


def _error(exc):
    status = 404 if 'не найдена' in str(exc) else 400
    return HTTPException(status_code=status, detail=str(exc))


@router.get('')
def staff_news_list(response: Response, _=Depends(NEWS_MANAGER)):
    response.headers['Cache-Control'] = 'no-store'
    return [_news_payload(post) for post in list_admin_news()]


@router.post('/sync')
async def staff_news_sync(request: Request, _=Depends(NEWS_MANAGER)):
    await staff_csrf_protect(request)
    return await sync_hoyoverse_news()


@router.get('/{news_id}')
def staff_news_detail(news_id: int, _=Depends(NEWS_MANAGER)):
    post = get_admin_news(news_id)
    if not post:
        raise HTTPException(status_code=404, detail='Новость не найдена')
    return _news_payload(post)


@router.post('', status_code=201)
async def staff_news_create(
    request: Request,
    title: str = Form(...), summary: str = Form(...), content: str = Form(...),
    cover_alt: str = Form(''), tags: str = Form(''), is_published: bool = Form(False),
    remove_cover: bool = Form(False), photo: UploadFile | None = File(None),
    session=Depends(NEWS_MANAGER),
):
    await staff_csrf_protect(request)
    post = {'cover_image': None}
    saved_photo = None
    try:
        post['cover_image'], saved_photo = await apply_news_cover(post, photo, remove_cover)
        created = create_staff_news(
            session['account_id'], title, summary, content, is_published,
            post['cover_image'], cover_alt, tags.split(','),
        )
    except ValueError as exc:
        if saved_photo:
            get_media_store().delete_local(saved_photo)
        raise _error(exc) from None
    return _news_payload(created)


@router.patch('/{news_id}')
async def staff_news_update(
    news_id: int, request: Request,
    title: str = Form(...), summary: str = Form(...), content: str = Form(...),
    cover_alt: str = Form(''), tags: str = Form(''), is_published: bool = Form(False),
    remove_cover: bool = Form(False), photo: UploadFile | None = File(None),
    session=Depends(NEWS_MANAGER),
):
    await staff_csrf_protect(request)
    current = get_admin_news(news_id)
    if not current:
        raise HTTPException(status_code=404, detail='Новость не найдена')
    saved_photo = None
    try:
        cover_image, saved_photo = await apply_news_cover(current, photo, remove_cover)
        updated = update_staff_news(
            session['account_id'], news_id, title, summary, content, is_published,
            cover_image, cover_alt, tags.split(','),
        )
    except ValueError as exc:
        if saved_photo:
            get_media_store().delete_local(saved_photo)
        raise _error(exc) from None
    if current['cover_image'] != updated['cover_image']:
        delete_news_cover(current['cover_image'])
    return _news_payload(updated)


@router.delete('/{news_id}')
async def staff_news_delete(news_id: int, request: Request, session=Depends(NEWS_MANAGER)):
    await staff_csrf_protect(request)
    post = get_admin_news(news_id)
    try:
        delete_staff_news(session['account_id'], news_id)
    except ValueError as exc:
        raise _error(exc) from None
    if post:
        delete_news_cover(post['cover_image'])
    return {'deleted': True}
