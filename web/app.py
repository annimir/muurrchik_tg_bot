import mimetypes
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from web.auth import SESSION_COOKIE, read_admin_session, set_session_cookie
from web.rendering import templates
from web.routes import (
    account, account_wishes_api, admin, api_calendar_external, api_catalog, api_v1, auth_api, authentication, calendar,
    calendar_activity, news, news_admin, public, staff_accounts_api, staff_api, staff_assistance_api,
    staff_audit_api, staff_auth_api,
    staff_calendar_api, staff_games_api, staff_media_api, staff_news_api, staff_players_api, staff_taxonomy_api,
    staff_tierlist_catalog_api, staff_tierlists_api, staff_wishes_api,
    tierlist_catalog_admin, tierlists, wishes,
)

mimetypes.add_type('image/webp', '.webp')


def create_app():
    app = FastAPI(
        title='P.A.I.M.O.N. — архив сообщества',
        version='0.11.0',
        docs_url=None,
        redoc_url=None,
        openapi_url='/api/v1/openapi.json',
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            'https://next.murrlestia.ru',
            'http://localhost:5173',
            'http://127.0.0.1:5173',
        ],
        allow_methods=['GET'],
        allow_headers=['Accept', 'Content-Type'],
    )
    app.mount('/static', StaticFiles(directory=Path(__file__).resolve().parent / 'static'), name='static')
    app.include_router(api_v1.router)
    app.include_router(api_calendar_external.router)
    app.include_router(api_catalog.router)
    app.include_router(public.router)
    app.include_router(auth_api.router)
    app.include_router(staff_api.router)
    app.include_router(staff_auth_api.router)
    app.include_router(staff_accounts_api.router)
    app.include_router(staff_audit_api.router)
    app.include_router(staff_calendar_api.router)
    app.include_router(staff_players_api.router)
    app.include_router(staff_taxonomy_api.router)
    app.include_router(staff_assistance_api.router)
    app.include_router(staff_wishes_api.router)
    app.include_router(staff_games_api.router)
    app.include_router(staff_news_api.router)
    app.include_router(staff_media_api.router)
    app.include_router(staff_tierlist_catalog_api.router)
    app.include_router(staff_tierlists_api.router)
    app.include_router(authentication.router)
    app.include_router(admin.router)
    app.include_router(wishes.router)
    app.include_router(tierlists.router)
    app.include_router(tierlist_catalog_admin.router)
    app.include_router(account.router)
    app.include_router(account_wishes_api.router)
    app.include_router(news.router)
    app.include_router(news_admin.router)
    app.include_router(calendar.router)
    app.include_router(calendar_activity.router)

    def public_openapi():
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            schema['paths'] = {
                path: operations for path, operations in schema['paths'].items()
                if path.startswith('/api/v1/')
            }

            def schema_refs(value):
                refs = set()
                if isinstance(value, dict):
                    for key, item in value.items():
                        if key == '$ref' and isinstance(item, str) and item.startswith('#/components/schemas/'):
                            refs.add(item.rsplit('/', 1)[-1])
                        else:
                            refs.update(schema_refs(item))
                elif isinstance(value, list):
                    for item in value:
                        refs.update(schema_refs(item))
                return refs

            used = schema_refs(schema['paths'])
            pending = set(used)
            while pending:
                name = pending.pop()
                related = schema_refs(schema['components']['schemas'].get(name, {}))
                pending.update(related - used)
                used.update(related)
            schema['components']['schemas'] = {
                name: model for name, model in schema['components']['schemas'].items()
                if name in used
            }
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = public_openapi

    @app.middleware('http')
    async def refresh_persistent_session(request: Request, call_next):
        response = await call_next(request)
        token = request.cookies.get(SESSION_COOKIE)
        is_html = response.headers.get('content-type', '').startswith('text/html')
        if token and is_html and not getattr(request.state, 'skip_session_refresh', False):
            if read_admin_session(request):
                set_session_cookie(response, token)
        return response

    @app.middleware('http')
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        vary = response.headers.get('Vary')
        if 'origin' not in {value.strip().lower() for value in (vary or '').split(',')}:
            response.headers['Vary'] = f'{vary}, Origin' if vary else 'Origin'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self' https://telegram.org https://*.telegram.org; "
            "frame-src https://oauth.telegram.org https://www.youtube-nocookie.com "
            "https://www.youtube.com https://www.tiktok.com https://www.instagram.com; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "media-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        return response

    @app.exception_handler(404)
    async def not_found(request: Request, exc):
        if request.url.path.startswith('/api/staff'):
            return JSONResponse({'detail': 'Страница не найдена'}, status_code=404)
        return templates.TemplateResponse(
            request=request, name='error.html',
            context={'message': 'Страница не найдена'}, status_code=404,
        )

    @app.exception_handler(403)
    async def forbidden(request: Request, exc):
        if request.url.path.startswith('/api/staff'):
            return JSONResponse({'detail': exc.detail}, status_code=403)
        return templates.TemplateResponse(
            request=request, name='error.html',
            context={'message': exc.detail}, status_code=403,
        )

    return app


app = create_app()
