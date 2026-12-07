from datetime import datetime, time, timedelta, timezone

from web.queries import get_tag_usage_bounds

TAG_USAGE_PERIODS = (
    ('all', 'За весь период'),
    ('hour', 'За час'),
    ('day', 'За день'),
    ('week', 'За неделю'),
    ('two_weeks', 'За две недели'),
    ('custom', 'Выбранный период'),
)
TAG_USAGE_PERIOD_LABELS = dict(TAG_USAGE_PERIODS)


def resolve_tag_usage_period(period, date_from=None, date_to=None):
    if period not in TAG_USAGE_PERIOD_LABELS:
        raise ValueError('Неизвестный период статистики')
    now = datetime.now(timezone.utc)
    if period == 'custom':
        if not date_from or not date_to:
            raise ValueError('Укажите даты начала и окончания периода')
        if date_from > date_to:
            raise ValueError('Дата начала не может быть позже даты окончания')
        start = datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc)
    elif period == 'all':
        first_usage = get_tag_usage_bounds()['first']
        start = first_usage or now - timedelta(days=14)
        end = now
    else:
        duration = {
            'hour': timedelta(hours=1),
            'day': timedelta(days=1),
            'week': timedelta(days=7),
            'two_weeks': timedelta(days=14),
        }[period]
        start = now - duration
        end = now

    duration = end - start
    if period == 'hour':
        interval, label_format = '5 minutes', '%H:%M'
    elif duration <= timedelta(days=2):
        interval, label_format = '1 hour', '%d.%m %H:%M'
    elif duration <= timedelta(days=60):
        interval, label_format = '1 day', '%d.%m'
    else:
        interval, label_format = '1 month', '%m.%Y'
    return {'start': start, 'end': end, 'interval': interval, 'label_format': label_format}
