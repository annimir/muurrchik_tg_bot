from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Response

from database.staff_audit import get_recent_staff_audit
from web.staff_auth import require_staff_permission
from web.dashboard import TAG_USAGE_PERIODS, resolve_tag_usage_period
from web.queries import (
    get_admin_overview, get_daily_analytics, get_public_stats,
    get_tag_popularity_for_day, get_tag_subscription_popularity, get_tag_usage_series,
)

router = APIRouter(prefix='/api/staff')


def _tag_rows(rows):
    return [{'id': row['id'], 'name': row['name'], 'count': row['cnt']} for row in rows]


@router.get('/dashboard')
def staff_dashboard(
    response: Response,
    day: date | None = None,
    period: str = 'two_weeks',
    date_from: date | None = None,
    date_to: date | None = None,
    _=Depends(require_staff_permission('dashboard:view')),
):
    selected_day = day or date.today()
    try:
        usage_period = resolve_tag_usage_period(period, date_from, date_to)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    usage_rows = get_tag_usage_series(
        usage_period['start'], usage_period['end'], usage_period['interval'],
    )
    daily = get_daily_analytics(selected_day)
    overview = get_admin_overview()
    subscription_rows = get_tag_subscription_popularity()
    response.headers['Cache-Control'] = 'no-store'
    return {
        'overview': {
            'users': overview['users'],
            'characters': overview['characters'],
            'tags': overview['tags'],
            'media': get_public_stats()['media'],
        },
        'selectedDay': selected_day.isoformat(),
        'daily': {
            'total': daily['total'], 'photo': daily['photo'],
            'video': daily['video'], 'videoLink': daily['video_link'],
        },
        'period': {
            'selected': period,
            'options': [{'value': value, 'label': label} for value, label in TAG_USAGE_PERIODS],
            'dateFrom': date_from.isoformat() if date_from else '',
            'dateTo': date_to.isoformat() if date_to else '',
        },
        'usage': {
            'start': usage_period['start'].isoformat(),
            'end': usage_period['end'].isoformat(),
            'interval': usage_period['interval'],
            'buckets': [
                {
                    'timestamp': row['day'].isoformat(), 'total': row['total'],
                    'photo': row['photo'], 'video': row['video'], 'videoLink': row['video_link'],
                }
                for row in usage_rows
            ],
        },
        'subscriptions': {
            'total': sum(row['cnt'] for row in subscription_rows),
            'tags': _tag_rows(subscription_rows),
        },
        'popularTags': _tag_rows(get_tag_popularity_for_day(selected_day)),
        'rareTags': _tag_rows(get_tag_popularity_for_day(selected_day, rare=True)),
        'audit': [
            {
                'id': row['id'], 'createdAt': row['created_at'].isoformat(),
                'action': row['action'], 'entityType': row['entity_type'],
                'entityId': str(row['entity_id']),
                'admin': row['actor_display_name'] or 'Удалённый аккаунт',
                'accountId': row['actor_id'],
            }
            for row in get_recent_staff_audit()
        ],
    }
