from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from config.config import config
from database.staff_content import set_staff_media_visibility
from web.queries import count_media, list_media
from web.staff_auth import require_staff_permission, staff_csrf_protect

router = APIRouter(prefix='/api/staff/media')
MEDIA_MODERATOR = require_staff_permission('media:moderate')


def _media_payload(item):
    file_url = item['media_url'] or (
        f'{config.web_public_base_url.rstrip("/")}/media/files/{item["id"]}'
    )
    return {
        'id': item['id'], 'kind': item['media_type'], 'caption': item['caption'] or '',
        'url': file_url, 'usedAt': item['used_at'].isoformat(), 'isPublic': item['is_public'],
        'author': {'id': str(item['author_id']), 'tag': item['author_tag']} if item['author_id'] else None,
        'tags': item['tag_items'], 'games': item['game_codes'],
        'width': item['media_width'], 'height': item['media_height'],
    }


@router.get('')
def staff_media_list(
    response: Response,
    kind: str = '', visibility: str = '', page: int = Query(1, ge=1),
    limit: int = Query(24, ge=1, le=100), _=Depends(MEDIA_MODERATOR),
):
    if visibility not in {'', 'public', 'hidden'}:
        raise HTTPException(status_code=400, detail='Неизвестный статус публикации')
    kinds = [kind] if kind else None
    offset = (page - 1) * limit
    try:
        items = list_media(
            kinds=kinds, public_only=False, visibility=visibility or None,
            limit=limit, offset=offset,
        )
        total = count_media(kinds=kinds, public_only=False, visibility=visibility or None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    response.headers['Cache-Control'] = 'no-store'
    return {
        'items': [_media_payload(item) for item in items], 'page': page, 'limit': limit,
        'total': total, 'pages': (total + limit - 1) // limit,
    }


@router.patch('/{usage_id}/visibility')
async def staff_media_visibility(usage_id: int, request: Request, session=Depends(MEDIA_MODERATOR)):
    await staff_csrf_protect(request)
    payload = await request.json()
    is_public = payload.get('is_public')
    if not isinstance(is_public, bool):
        raise HTTPException(status_code=400, detail='Укажите статус публикации')
    try:
        set_staff_media_visibility(session['account_id'], usage_id, is_public)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    item = list_media(usage_id=usage_id, public_only=False, limit=1)
    if not item:
        raise HTTPException(status_code=404, detail='Публикация не найдена')
    return _media_payload(item[0])
