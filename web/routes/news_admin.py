from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse

from database.news import (
    create_news, delete_news, get_admin_news, list_admin_news, update_news,
)
from services.hoyoverse_news import sync_hoyoverse_news
from web.auth import csrf_protect, require_admin
from web.media import get_media_store
from web.rendering import templates

router = APIRouter(prefix='/admin/news')
ERRORS = {
    'not_found': 'Новость не найдена',
}


def _list_context(session, error=None, message=''):
    return {
        'posts': list_admin_news(),
        'csrf_token': session['csrf'],
        'active_page': 'admin_news',
        'error': error,
        'message': message,
    }


def _form_context(session, post=None, error=None):
    post = post or {
        'title': '', 'summary': '', 'content': '', 'is_published': False,
        'telegram_message_id': None, 'cover_image': None, 'cover_alt': '', 'tags': [],
    }
    return {
        'post': post,
        'csrf_token': session['csrf'],
        'active_page': 'admin_news',
        'error': error,
    }


def _tags(value):
    return value.split(',')


def _local_file_id(image):
    if image and image.startswith('/media/news/'):
        return f'local:{image.removeprefix("/media/news/")}'
    return None


def _delete_cover(image):
    file_id = _local_file_id(image)
    if file_id:
        get_media_store().delete_local(file_id)


async def _apply_cover(post, photo, remove_cover=False):
    if photo and photo.filename:
        saved = await get_media_store().save_upload(photo)
        return f'/media/news/{saved.removeprefix("local:")}', saved
    if remove_cover:
        return '', None
    return post.get('cover_image'), None


@router.get('', name='admin_news')
async def news_list(
    request: Request, error: str = '', created: int = 0, updated: int = 0,
    session=Depends(require_admin),
):
    message = (
        f'HoYoverse: добавлено публикаций — {created}, обновлено — {updated}.'
        if created or updated else ''
    )
    return templates.TemplateResponse(
        request=request,
        name='admin/news.html',
        context=_list_context(session, ERRORS.get(error), message),
    )


@router.post('/sync', name='admin_news_sync')
async def news_sync(session=Depends(require_admin), _=Depends(csrf_protect)):
    stats = await sync_hoyoverse_news()
    return RedirectResponse(
        f'/admin/news?created={stats["created"]}&updated={stats["updated"]}', status_code=303,
    )


@router.get('/new', name='admin_news_new')
async def news_new(request: Request, session=Depends(require_admin)):
    return templates.TemplateResponse(
        request=request, name='admin/news_edit.html', context=_form_context(session),
    )


@router.post('/new', name='admin_news_create')
async def news_create(
    request: Request,
    title: str = Form(...),
    summary: str = Form(...),
    content: str = Form(...),
    cover_alt: str = Form(''),
    tags: str = Form(''),
    is_published: bool = Form(False),
    remove_cover: bool = Form(False),
    photo: UploadFile | None = File(None),
    session=Depends(require_admin),
    _=Depends(csrf_protect),
):
    post = {
        'title': title, 'summary': summary, 'content': content,
        'cover_alt': cover_alt, 'tags': _tags(tags),
        'is_published': is_published, 'telegram_message_id': None, 'cover_image': None,
    }
    saved_photo = None
    try:
        post['cover_image'], saved_photo = await _apply_cover(post, photo, remove_cover)
        create_news(
            session['tg_id'], title, summary, content, is_published,
            post['cover_image'], cover_alt, post['tags'],
        )
    except ValueError as exc:
        if saved_photo:
            get_media_store().delete_local(saved_photo)
        return templates.TemplateResponse(
            request=request,
            name='admin/news_edit.html',
            context=_form_context(session, post, str(exc)),
            status_code=400,
        )
    return RedirectResponse('/admin/news', status_code=303)


@router.get('/{news_id}/edit', name='admin_news_edit')
async def news_edit(request: Request, news_id: int, session=Depends(require_admin)):
    post = get_admin_news(news_id)
    if not post:
        raise HTTPException(status_code=404, detail='Новость не найдена')
    return templates.TemplateResponse(
        request=request, name='admin/news_edit.html', context=_form_context(session, post),
    )


@router.post('/{news_id}/edit', name='admin_news_update')
async def news_update(
    request: Request,
    news_id: int,
    title: str = Form(...),
    summary: str = Form(...),
    content: str = Form(...),
    cover_alt: str = Form(''),
    tags: str = Form(''),
    is_published: bool = Form(False),
    remove_cover: bool = Form(False),
    photo: UploadFile | None = File(None),
    session=Depends(require_admin),
    _=Depends(csrf_protect),
):
    current = get_admin_news(news_id)
    if not current:
        raise HTTPException(status_code=404, detail='Новость не найдена')
    post = {
        'title': title, 'summary': summary, 'content': content,
        'cover_alt': cover_alt, 'tags': _tags(tags),
        'is_published': is_published, 'telegram_message_id': current['telegram_message_id'],
        'cover_image': current['cover_image'],
    }
    saved_photo = None
    try:
        post['cover_image'], saved_photo = await _apply_cover(post, photo, remove_cover)
        saved = update_news(
            session['tg_id'], news_id, title, summary, content, is_published,
            post['cover_image'], cover_alt, post['tags'],
        )
    except ValueError as exc:
        if saved_photo:
            get_media_store().delete_local(saved_photo)
        return templates.TemplateResponse(
            request=request,
            name='admin/news_edit.html',
            context=_form_context(session, post, str(exc)),
            status_code=400,
        )
    if current['cover_image'] != saved['cover_image']:
        _delete_cover(current['cover_image'])
    return RedirectResponse('/admin/news', status_code=303)


@router.post('/{news_id}/delete', name='admin_news_delete')
async def news_delete(
    news_id: int,
    session=Depends(require_admin),
    _=Depends(csrf_protect),
):
    post = get_admin_news(news_id)
    try:
        delete_news(session['tg_id'], news_id)
    except ValueError:
        pass
    else:
        if post:
            _delete_cover(post['cover_image'])
    return RedirectResponse('/admin/news', status_code=303)
