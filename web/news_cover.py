from web.media import get_media_store


def _local_file_id(image):
    if image and image.startswith('/media/news/'):
        return f'local:{image.removeprefix("/media/news/")}'
    return None


def delete_news_cover(image):
    file_id = _local_file_id(image)
    if file_id:
        get_media_store().delete_local(file_id)


async def apply_news_cover(post, photo, remove_cover=False):
    if photo and photo.filename:
        saved = await get_media_store().save_upload(photo)
        return f'/media/news/{saved.removeprefix("local:")}', saved
    if remove_cover:
        return '', None
    return post.get('cover_image'), None
