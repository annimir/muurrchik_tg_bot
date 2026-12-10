-- =============================================================
-- P.A.I.M.O.N. — консолидированная схема БД
-- =============================================================

-- ---------- USERS ----------
CREATE TABLE IF NOT EXISTS users (
    id                   SERIAL PRIMARY KEY,
    tg_id                BIGINT NOT NULL UNIQUE,
    tag                  TEXT,
    language             VARCHAR(2) NOT NULL DEFAULT 'RU',
    left_at              TIMESTAMPTZ,
    deletion_warned_at   TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    id                   BIGSERIAL PRIMARY KEY,
    user_id              INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash           CHAR(64) NOT NULL UNIQUE,
    csrf_token           TEXT NOT NULL,
    auth_method          VARCHAR(24) NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at           TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS auth_sessions_user_active_idx
    ON auth_sessions (user_id, last_used_at DESC)
    WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS user_password_credentials (
    user_id              INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    login                TEXT NOT NULL,
    login_normalized     TEXT NOT NULL UNIQUE,
    password_hash        TEXT NOT NULL,
    password_changed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS auth_telegram_recovery (
    id                   BIGSERIAL PRIMARY KEY,
    user_id              INTEGER REFERENCES users(id) ON DELETE CASCADE,
    token_hash           CHAR(64) NOT NULL UNIQUE,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at           TIMESTAMPTZ NOT NULL,
    verified_at          TIMESTAMPTZ,
    verified_tg_id       BIGINT,
    consumed_at          TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS auth_telegram_recovery_user_idx
    ON auth_telegram_recovery (user_id, created_at DESC)
    WHERE consumed_at IS NULL;

CREATE TABLE IF NOT EXISTS auth_login_attempts (
    key_hash             CHAR(64) PRIMARY KEY,
    failed_count         INTEGER NOT NULL,
    window_started_at    TIMESTAMPTZ NOT NULL,
    locked_until         TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS staff_accounts (
    id                   BIGSERIAL PRIMARY KEY,
    login                TEXT NOT NULL,
    login_normalized     TEXT NOT NULL UNIQUE,
    display_name         TEXT NOT NULL,
    role                 VARCHAR(16) NOT NULL CHECK (role IN ('OWNER', 'ADMIN', 'CONTENT')),
    password_hash        TEXT NOT NULL,
    is_active            BOOLEAN NOT NULL DEFAULT TRUE,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at        TIMESTAMPTZ,
    password_changed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS staff_sessions (
    id                   BIGSERIAL PRIMARY KEY,
    account_id           BIGINT NOT NULL REFERENCES staff_accounts(id) ON DELETE CASCADE,
    token_hash           CHAR(64) NOT NULL UNIQUE,
    csrf_token           TEXT NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at           TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS staff_sessions_account_active_idx
    ON staff_sessions (account_id, last_used_at DESC)
    WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS staff_login_attempts (
    key_hash             CHAR(64) PRIMARY KEY,
    failed_count         INTEGER NOT NULL,
    window_started_at    TIMESTAMPTZ NOT NULL,
    locked_until         TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS staff_audit_log (
    id                   BIGSERIAL PRIMARY KEY,
    account_id           BIGINT REFERENCES staff_accounts(id) ON DELETE SET NULL,
    actor_id             BIGINT,
    account_login        TEXT,
    account_display_name TEXT,
    action               TEXT NOT NULL,
    entity_type          TEXT NOT NULL,
    entity_id            TEXT,
    details              JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE staff_audit_log ADD COLUMN IF NOT EXISTS actor_id BIGINT;
ALTER TABLE staff_audit_log ADD COLUMN IF NOT EXISTS account_login TEXT;
ALTER TABLE staff_audit_log ADD COLUMN IF NOT EXISTS account_display_name TEXT;
UPDATE staff_audit_log SET actor_id = account_id WHERE actor_id IS NULL;
UPDATE staff_audit_log a SET account_login = account.login, account_display_name = account.display_name
FROM staff_accounts account
WHERE account.id = a.account_id AND a.account_login IS NULL;

CREATE INDEX IF NOT EXISTS staff_audit_log_created_at_idx
    ON staff_audit_log (created_at DESC);
CREATE INDEX IF NOT EXISTS staff_audit_log_actor_created_idx
    ON staff_audit_log (actor_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS staff_audit_log_action_created_idx
    ON staff_audit_log (action, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS staff_audit_log_entity_created_idx
    ON staff_audit_log (entity_type, created_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS user_titles (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS user_titles_unique_name
    ON user_titles (user_id, lower(name));

-- ---------- ЧАТЫ, ГДЕ СОСТОИТ БОТ ----------
CREATE TABLE IF NOT EXISTS chats (
    chat_id   BIGINT PRIMARY KEY,
    title     TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

-- ---------- ЧЛЕНСТВО ПОЛЬЗОВАТЕЛЕЙ В ЧАТАХ (для автоочистки, Этап 3) ----------
CREATE TABLE IF NOT EXISTS user_chat_memberships (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    chat_id    BIGINT NOT NULL,
    is_member  BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, chat_id)
);



-- ---------- ИГРЫ ПОЛЬЗОВАТЕЛЯ (Этап 5) ----------
CREATE TABLE IF NOT EXISTS user_games (
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_code TEXT NOT NULL,
    PRIMARY KEY (user_id, game_code)
);

-- =============================================================
-- TAG / CHARACTER, разделены по BRD
-- =============================================================

CREATE TABLE IF NOT EXISTS tag (
    id            SERIAL PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    status        TEXT NOT NULL DEFAULT 'ACTIVE',   -- ACTIVE | DELETED | BLOCKED
    created_by    BIGINT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS tag_active_name_lower_prefix_idx
    ON tag (lower(name) text_pattern_ops)
    WHERE status = 'ACTIVE';

CREATE TABLE IF NOT EXISTS tag_alias (
    id     SERIAL PRIMARY KEY,
    tag_id INTEGER NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
    alias  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS subscription (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tag_id     INTEGER NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
    active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, tag_id)
);

CREATE TABLE IF NOT EXISTS character (
    id            SERIAL PRIMARY KEY,
    owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name          TEXT NOT NULL UNIQUE,
    photo_file_id TEXT,
    description   TEXT,
    is_primary    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS one_primary_character_per_user
    ON character (owner_user_id) WHERE is_primary = TRUE;

CREATE TABLE IF NOT EXISTS tag_usage (
    id                   SERIAL PRIMARY KEY,
    tag_id               INTEGER NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
    telegram_message_id  BIGINT,
    author_tg_id         BIGINT NOT NULL,
    media_type           TEXT,             -- 'photo' | 'video' | ...
    used_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tag_usage_tag_used_at ON tag_usage (tag_id, used_at);

CREATE TABLE IF NOT EXISTS character_requests (
    id             SERIAL PRIMARY KEY,
    request_type   TEXT NOT NULL DEFAULT 'create',   -- 'create' | 'edit'
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    character_id   INTEGER REFERENCES character(id) ON DELETE CASCADE,  -- NULL для 'create', заполнено для 'edit'
    chat_id        BIGINT NOT NULL,
    name           TEXT,             -- используется только для 'create' — имя неизменяемо после создания (CHAR-04)
    birth_date     DATE,
    description    TEXT,
    photo_file_id  TEXT,
    status         TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | rejected
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS birthdays (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    day     SMALLINT NOT NULL CHECK (day BETWEEN 1 AND 31),
    month   SMALLINT NOT NULL CHECK (month BETWEEN 1 AND 12),
    year    SMALLINT
);

CREATE TABLE IF NOT EXISTS user_card (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    bio     TEXT
);

CREATE TABLE IF NOT EXISTS card_requests (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    chat_id     BIGINT NOT NULL,
    bio         TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | rejected
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS admins (
    tg_id BIGINT PRIMARY KEY
);

ALTER TABLE character_requests ADD COLUMN IF NOT EXISTS claimed_by BIGINT;
ALTER TABLE character_requests ADD COLUMN IF NOT EXISTS claimed_at TIMESTAMPTZ;
ALTER TABLE character_requests ADD COLUMN IF NOT EXISTS requester_display_name TEXT;
ALTER TABLE character_requests ADD COLUMN IF NOT EXISTS requester_username TEXT;

ALTER TABLE card_requests ADD COLUMN IF NOT EXISTS claimed_by BIGINT;
ALTER TABLE card_requests ADD COLUMN IF NOT EXISTS claimed_at TIMESTAMPTZ;
ALTER TABLE card_requests ADD COLUMN IF NOT EXISTS requester_display_name TEXT;
ALTER TABLE card_requests ADD COLUMN IF NOT EXISTS requester_username TEXT;

CREATE TABLE IF NOT EXISTS request_notifications (
    id           SERIAL PRIMARY KEY,
    request_type TEXT NOT NULL,   -- 'character' | 'card'
    request_id   INTEGER NOT NULL,
    admin_tg_id  BIGINT NOT NULL,
    message_id   BIGINT NOT NULL,
    UNIQUE (request_type, request_id, admin_tg_id)
);

CREATE TABLE IF NOT EXISTS games (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

INSERT INTO games (code, name) VALUES
    ('genshin', 'Genshin Impact'),
    ('hsr', 'Honkai: Star Rail'),
    ('zzz', 'Zenless Zone Zero'),
    ('endfield', 'Arknights: Endfield'),
    ('hi3', 'Honkai Impact 3rd'),
    ('wuthering_waves', 'Wuthering Waves'),
    ('petitplanet', 'Petit Planet')
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS calendar_event (
    id           SERIAL PRIMARY KEY,
    game_code    TEXT NOT NULL REFERENCES games(code) ON DELETE CASCADE,
    title        VARCHAR(120) NOT NULL CHECK (length(btrim(title)) > 0),
    description  VARCHAR(1000) NOT NULL DEFAULT '',
    event_type   TEXT NOT NULL CHECK (event_type IN ('event', 'banner', 'stream')),
    start_date   DATE NOT NULL,
    end_date     DATE NOT NULL CHECK (end_date >= start_date),
    url          TEXT,
    created_by   BIGINT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE calendar_event DROP CONSTRAINT IF EXISTS calendar_event_event_type_check;
ALTER TABLE calendar_event
    ADD CONSTRAINT calendar_event_event_type_check
    CHECK (event_type IN ('event', 'banner', 'stream'));

CREATE INDEX IF NOT EXISTS idx_calendar_event_dates
    ON calendar_event (game_code, start_date, end_date);

ALTER TABLE calendar_event ADD COLUMN IF NOT EXISTS staff_account_id BIGINT
    REFERENCES staff_accounts(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS calendar_activity (
    id            SERIAL PRIMARY KEY,
    game_code     TEXT NOT NULL REFERENCES games(code) ON DELETE CASCADE,
    code          TEXT NOT NULL,
    name          VARCHAR(120) NOT NULL,
    description   VARCHAR(500) NOT NULL DEFAULT '',
    schedule_rule TEXT NOT NULL CHECK (schedule_rule IN ('month_start', 'month_16', 'patch_day8')),
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (game_code, code)
);

CREATE TABLE IF NOT EXISTS calendar_activity_cycle (
    id          SERIAL PRIMARY KEY,
    activity_id INTEGER NOT NULL REFERENCES calendar_activity(id) ON DELETE CASCADE,
    start_date  DATE NOT NULL,
    end_date    DATE NOT NULL CHECK (end_date >= start_date),
    details     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (activity_id, start_date)
);

CREATE INDEX IF NOT EXISTS idx_calendar_activity_cycle_dates
    ON calendar_activity_cycle (start_date, end_date);

INSERT INTO calendar_activity (game_code, code, name, description, schedule_rule)
SELECT 'genshin', values.code, values.name, values.description, values.schedule_rule
FROM (VALUES
    ('theater', 'Театр Воображариума', 'Ежемесячный Театр Воображариума', 'month_start'),
    ('abyss', 'Витая Бездна', 'Ежемесячный цикл Витой Бездны', 'month_16'),
    ('onslaught', 'Мрачный натиск', 'Натиск начинается на восьмой день патча', 'patch_day8')
) AS values(code, name, description, schedule_rule)
WHERE EXISTS (SELECT 1 FROM games WHERE code = 'genshin')
ON CONFLICT (game_code, code) DO NOTHING;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'fk_user_games_game_code'
          AND conrelid = 'user_games'::regclass
    ) THEN
        ALTER TABLE user_games
            ADD CONSTRAINT fk_user_games_game_code
            FOREIGN KEY (game_code)
            REFERENCES games(code)
            ON DELETE CASCADE;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS tier_list_catalog_character (
    id           TEXT PRIMARY KEY,
    game_code    TEXT NOT NULL REFERENCES games(code) ON DELETE RESTRICT,
    data         JSONB NOT NULL,
    position     INTEGER NOT NULL CHECK (position >= 0),
    is_active    BOOLEAN NOT NULL DEFAULT TRUE,
    lock_version INTEGER NOT NULL DEFAULT 1,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by   BIGINT
);

CREATE INDEX IF NOT EXISTS idx_tier_list_catalog_active
    ON tier_list_catalog_character (is_active, game_code, position);

CREATE TABLE IF NOT EXISTS tier_list (
    id           SERIAL PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title        VARCHAR(100) NOT NULL CHECK (length(btrim(title)) > 0),
    author_note  VARCHAR(2000) CHECK (author_note IS NULL OR length(btrim(author_note)) > 0),
    lock_version INTEGER NOT NULL DEFAULT 1,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tier_list_user_updated
    ON tier_list (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS tier_list_game (
    tier_list_id INTEGER NOT NULL REFERENCES tier_list(id) ON DELETE CASCADE,
    game_code    TEXT NOT NULL REFERENCES games(code) ON DELETE CASCADE,
    PRIMARY KEY (tier_list_id, game_code)
);

CREATE TABLE IF NOT EXISTS tier_list_entry (
    tier_list_id INTEGER NOT NULL REFERENCES tier_list(id) ON DELETE CASCADE,
    character_id TEXT NOT NULL,
    tier         TEXT NOT NULL CHECK (tier IN ('S', 'A', 'B', 'C', 'D', 'UNRANKED')),
    position     INTEGER NOT NULL CHECK (position >= 0),
    PRIMARY KEY (tier_list_id, character_id),
    UNIQUE (tier_list_id, tier, position)
);

CREATE TABLE IF NOT EXISTS tier_list_tier_description (
    tier_list_id INTEGER NOT NULL REFERENCES tier_list(id) ON DELETE CASCADE,
    tier         TEXT NOT NULL CHECK (tier IN ('S', 'A', 'B', 'C', 'D')),
    description  VARCHAR(300) NOT NULL CHECK (length(btrim(description)) > 0),
    PRIMARY KEY (tier_list_id, tier)
);

ALTER TABLE tier_list ADD COLUMN IF NOT EXISTS author_note VARCHAR(2000) CHECK (author_note IS NULL OR length(btrim(author_note)) > 0);
ALTER TABLE tier_list ADD COLUMN IF NOT EXISTS first_saved_at TIMESTAMPTZ;
ALTER TABLE tier_list ADD COLUMN IF NOT EXISTS announcement_sent_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS positions (
    id   SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

ALTER TABLE character ADD COLUMN IF NOT EXISTS position_id INTEGER REFERENCES positions(id) ON DELETE SET NULL;

DROP INDEX IF EXISTS one_holder_per_position;

CREATE TABLE IF NOT EXISTS affiliations (
    id        SERIAL PRIMARY KEY,
    parent_id INTEGER REFERENCES affiliations(id) ON DELETE CASCADE,
    name      TEXT NOT NULL
);

-- уникальность имени в рамках одного уровня дерева, а не глобально —
-- Postgres не считает NULL равным NULL в обычном UNIQUE, поэтому для
-- корневых узлов (parent_id IS NULL) нужен отдельный частичный индекс
CREATE UNIQUE INDEX IF NOT EXISTS affiliations_unique_root ON affiliations (name) WHERE parent_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS affiliations_unique_child ON affiliations (parent_id, name) WHERE parent_id IS NOT NULL;

ALTER TABLE character ADD COLUMN IF NOT EXISTS affiliation_id INTEGER REFERENCES affiliations(id) ON DELETE SET NULL;
ALTER TABLE character ADD COLUMN IF NOT EXISTS wiki_url TEXT;

CREATE TABLE IF NOT EXISTS character_affiliation (
    character_id   INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    affiliation_id INTEGER NOT NULL REFERENCES affiliations(id) ON DELETE CASCADE,
    PRIMARY KEY (character_id, affiliation_id)
);

CREATE INDEX IF NOT EXISTS idx_character_affiliation_affiliation
    ON character_affiliation (affiliation_id);

INSERT INTO character_affiliation (character_id, affiliation_id)
SELECT id, affiliation_id FROM character WHERE affiliation_id IS NOT NULL
ON CONFLICT (character_id, affiliation_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS youtube_publications (
    id                  SERIAL PRIMARY KEY,
    video_id            TEXT NOT NULL UNIQUE,
    kind                TEXT NOT NULL CHECK (kind IN ('video', 'shorts')),
    title               TEXT,
    url                 TEXT NOT NULL,
    published_at        TIMESTAMPTZ,
    chat_id             BIGINT NOT NULL,
    telegram_message_id BIGINT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_youtube_publications_published_at
    ON youtube_publications (published_at DESC);

CREATE TABLE IF NOT EXISTS youtube_api_usage (
    id          SERIAL PRIMARY KEY,
    operation   TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_youtube_api_usage_created_at
    ON youtube_api_usage (created_at);

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX IF NOT EXISTS idx_users_tag_trgm ON users USING gin (tag gin_trgm_ops);

ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_file_id TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_updated_at TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS chat_position TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS lock_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE character ADD COLUMN IF NOT EXISTS lock_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE character ADD COLUMN IF NOT EXISTS photo_position_x SMALLINT NOT NULL DEFAULT 50 CHECK (photo_position_x BETWEEN 0 AND 100);
ALTER TABLE character ADD COLUMN IF NOT EXISTS photo_position_y SMALLINT NOT NULL DEFAULT 50 CHECK (photo_position_y BETWEEN 0 AND 100);
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_attribute
        WHERE attrelid = 'users'::regclass AND attname = 'titles'
            AND attnum > 0 AND NOT attisdropped
    ) THEN
        INSERT INTO user_titles (user_id, name)
        SELECT u.id, trim(title)
        FROM users u
        CROSS JOIN LATERAL regexp_split_to_table(u.titles, E'\\n|,') AS title
        WHERE u.titles IS NOT NULL AND trim(title) <> ''
        ON CONFLICT DO NOTHING;
        ALTER TABLE users DROP COLUMN titles;
    END IF;
END $$;
ALTER TABLE users DROP COLUMN IF EXISTS flavor_role_id;
DROP TABLE IF EXISTS flavor_roles;

ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS chat_id BIGINT;
ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS message_thread_id BIGINT;
ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS media_file_id TEXT;
ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS media_file_unique_id TEXT;
ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS media_url TEXT;
ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS caption TEXT;
ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS is_public BOOLEAN NOT NULL DEFAULT TRUE;

CREATE INDEX IF NOT EXISTS idx_tag_usage_used_at ON tag_usage (used_at DESC);
CREATE INDEX IF NOT EXISTS idx_tag_usage_public_media
    ON tag_usage (used_at DESC) WHERE is_public = TRUE;

CREATE TABLE IF NOT EXISTS admin_audit_log (
    id          SERIAL PRIMARY KEY,
    admin_tg_id BIGINT NOT NULL,
    action      TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id   TEXT,
    details     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_admin_audit_log_created_at
    ON admin_audit_log (created_at DESC);

CREATE TABLE IF NOT EXISTS game_modes (
    id          SERIAL PRIMARY KEY,
    game_code   TEXT NOT NULL REFERENCES games(code) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (game_code, name)
);

CREATE TABLE IF NOT EXISTS helper_profiles (
    user_id      INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    is_active    BOOLEAN NOT NULL DEFAULT TRUE,
    is_paused    BOOLEAN NOT NULL DEFAULT FALSE,
    dm_available BOOLEAN NOT NULL DEFAULT FALSE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS helper_modes (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mode_id     INTEGER NOT NULL REFERENCES game_modes(id) ON DELETE CASCADE,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, mode_id)
);

CREATE TABLE IF NOT EXISTS help_requests (
    id                  SERIAL PRIMARY KEY,
    requester_user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mode_id             INTEGER NOT NULL REFERENCES game_modes(id),
    chat_id             BIGINT NOT NULL,
    message_thread_id   BIGINT,
    status              TEXT NOT NULL DEFAULT 'OPEN',
    assigned_helper_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    scheduled_for       TIMESTAMPTZ,
    request_message_id  BIGINT,
    expires_at          TIMESTAMPTZ,
    lock_version        INTEGER NOT NULL DEFAULT 1,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at        TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS help_request_offers (
    id                  SERIAL PRIMARY KEY,
    request_id          INTEGER NOT NULL REFERENCES help_requests(id) ON DELETE CASCADE,
    helper_user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status              TEXT NOT NULL DEFAULT 'PENDING',
    telegram_message_id BIGINT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    responded_at        TIMESTAMPTZ,
    UNIQUE (request_id, helper_user_id)
);

CREATE INDEX IF NOT EXISTS idx_helper_modes_mode_active
    ON helper_modes (mode_id) WHERE is_active = TRUE;
CREATE INDEX IF NOT EXISTS idx_help_requests_status_created
    ON help_requests (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_help_requests_requester_status
    ON help_requests (requester_user_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_help_request_per_mode
    ON help_requests (requester_user_id, mode_id)
    WHERE status IN ('OPEN', 'SCHEDULING', 'CONFIRMING', 'ASSIGNED');
CREATE INDEX IF NOT EXISTS idx_help_request_offers_helper_status
    ON help_request_offers (helper_user_id, status);

INSERT INTO game_modes (game_code, name) VALUES
    ('genshin', 'Театр воображариума'),
    ('genshin', 'Витая бездна'),
    ('genshin', 'Мрачный натиск')
ON CONFLICT (game_code, name) DO NOTHING;

CREATE TABLE IF NOT EXISTS wish_events (
    id              SERIAL PRIMARY KEY,
    period          TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'ACTIVE',
    game_code       TEXT NOT NULL DEFAULT 'genshin' REFERENCES games(code) ON DELETE RESTRICT,
    pull_allowance  INTEGER NOT NULL DEFAULT 300,
    reset_from_id   INTEGER REFERENCES wish_events(id) ON DELETE SET NULL,
    created_by      BIGINT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE wish_events ADD COLUMN IF NOT EXISTS game_code TEXT NOT NULL DEFAULT 'genshin'
    REFERENCES games(code) ON DELETE RESTRICT;

DROP INDEX IF EXISTS one_active_wish_event;
CREATE UNIQUE INDEX IF NOT EXISTS one_active_wish_event_per_game
    ON wish_events (game_code) WHERE status = 'ACTIVE';

ALTER TABLE wish_events ADD COLUMN IF NOT EXISTS staff_account_id BIGINT
    REFERENCES staff_accounts(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS wish_banners (
    id          SERIAL PRIMARY KEY,
    event_id    INTEGER NOT NULL REFERENCES wish_events(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    mode        TEXT NOT NULL DEFAULT 'manual' CHECK (mode IN ('auto', 'manual')),
    source_provider TEXT,
    source_event_id TEXT,
    starts_at   TIMESTAMPTZ,
    ends_at     TIMESTAMPTZ,
    source_data JSONB,
    UNIQUE (event_id, name),
    UNIQUE (event_id, source_provider, source_event_id)
);

ALTER TABLE wish_banners ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'manual'
    CHECK (mode IN ('auto', 'manual'));
ALTER TABLE wish_banners ADD COLUMN IF NOT EXISTS source_provider TEXT;
ALTER TABLE wish_banners ADD COLUMN IF NOT EXISTS source_event_id TEXT;
ALTER TABLE wish_banners ADD COLUMN IF NOT EXISTS starts_at TIMESTAMPTZ;
ALTER TABLE wish_banners ADD COLUMN IF NOT EXISTS ends_at TIMESTAMPTZ;
ALTER TABLE wish_banners ADD COLUMN IF NOT EXISTS source_data JSONB;
CREATE UNIQUE INDEX IF NOT EXISTS wish_banner_source_unique
    ON wish_banners (event_id, source_provider, source_event_id);

CREATE TABLE IF NOT EXISTS wish_participants (
    event_id                INTEGER NOT NULL REFERENCES wish_events(id) ON DELETE CASCADE,
    user_id                 INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    remaining               INTEGER NOT NULL,
    pity5                   INTEGER NOT NULL DEFAULT 0,
    pity4                   INTEGER NOT NULL DEFAULT 0,
    featured5_guaranteed    BOOLEAN NOT NULL DEFAULT FALSE,
    featured4_guaranteed    BOOLEAN NOT NULL DEFAULT FALSE,
    radiance_streak         INTEGER NOT NULL DEFAULT 0,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (event_id, user_id)
);

CREATE TABLE IF NOT EXISTS wish_drops (
    id              BIGSERIAL PRIMARY KEY,
    event_id        INTEGER NOT NULL REFERENCES wish_events(id) ON DELETE CASCADE,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    banner_id       INTEGER REFERENCES wish_banners(id) ON DELETE SET NULL,
    item_name       TEXT NOT NULL,
    rarity          SMALLINT NOT NULL,
    item_type       TEXT NOT NULL,
    featured        BOOLEAN NOT NULL DEFAULT FALSE,
    radiant         BOOLEAN NOT NULL DEFAULT FALSE,
    pull_number     INTEGER NOT NULL,
    pity5_at        INTEGER NOT NULL,
    pity4_at        INTEGER NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (event_id, user_id, pull_number)
);

CREATE INDEX IF NOT EXISTS idx_wish_drops_event_user ON wish_drops (event_id, user_id, id);

CREATE TABLE IF NOT EXISTS wish_winners (
    event_id    INTEGER NOT NULL REFERENCES wish_events(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('LUCKIEST', 'UNLUCKIEST')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (event_id, kind)
);

ALTER TABLE wish_participants ADD COLUMN IF NOT EXISTS bonus_earned INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS wish_reward_rules (
    code            TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    description     TEXT NOT NULL,
    reward          INTEGER NOT NULL CHECK (reward > 0),
    threshold       INTEGER NOT NULL DEFAULT 1 CHECK (threshold > 0),
    daily_limit     INTEGER CHECK (daily_limit > 0),
    monthly_limit   INTEGER CHECK (monthly_limit > 0),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order      INTEGER NOT NULL DEFAULT 0
);

INSERT INTO wish_reward_rules (
    code, title, description, reward, threshold, daily_limit, monthly_limit, sort_order
) VALUES
    ('daily_message', 'Первое сообщение дня', 'Написать сообщение в Telegram-чате.', 1, 1, 1, NULL, 10),
    ('paimon_praise', 'Похвалить Паймон', 'Написать Паймон что-нибудь приятное в чате.', 1, 1, 1, NULL, 20),
    ('five_daily_photos', 'Архивист дня', 'Опубликовать пять уникальных изображений с тегами за день.', 10, 5, 1, NULL, 30),
    ('new_tag', 'Новый тег', 'Создать новый тег и использовать его в публикации.', 10, 1, 1, NULL, 40),
    ('help_completed', 'Помощь игроку', 'Успешно завершить заявку на помощь.', 81, 1, 1, 3, 50),
    ('first_ten_five_star', 'Звёздный старт', 'Получить 5★ в своей первой молитве ×10 за ивент.', 50, 1, NULL, 1, 60)
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS wish_reward_rule_levels (
    rule_code  TEXT NOT NULL REFERENCES wish_reward_rules(code) ON DELETE CASCADE,
    level      SMALLINT NOT NULL CHECK (level BETWEEN 1 AND 3),
    threshold  INTEGER NOT NULL CHECK (threshold > 0),
    reward     INTEGER NOT NULL CHECK (reward > 0),
    PRIMARY KEY (rule_code, level)
);

INSERT INTO wish_reward_rule_levels (rule_code, level, threshold, reward)
SELECT code, 1, threshold, reward FROM wish_reward_rules
ON CONFLICT (rule_code, level) DO NOTHING;

INSERT INTO wish_reward_rule_levels (rule_code, level, threshold, reward)
SELECT code, 2,
    CASE code
        WHEN 'daily_message' THEN 5
        WHEN 'paimon_praise' THEN 3
        WHEN 'five_daily_photos' THEN 10
        WHEN 'new_tag' THEN 2
        ELSE 2
    END,
    CEIL(reward * 1.5)::INTEGER
FROM wish_reward_rules
ON CONFLICT (rule_code, level) DO NOTHING;

INSERT INTO wish_reward_rule_levels (rule_code, level, threshold, reward)
SELECT code, 3,
    CASE code
        WHEN 'daily_message' THEN 10
        WHEN 'paimon_praise' THEN 5
        WHEN 'five_daily_photos' THEN 20
        WHEN 'new_tag' THEN 3
        ELSE 3
    END,
    GREATEST(reward * 2, 3)
FROM wish_reward_rules
ON CONFLICT (rule_code, level) DO NOTHING;

CREATE TABLE IF NOT EXISTS wish_reward_activities (
    id              BIGSERIAL PRIMARY KEY,
    event_id        INTEGER NOT NULL REFERENCES wish_events(id) ON DELETE CASCADE,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rule_code       TEXT NOT NULL REFERENCES wish_reward_rules(code),
    source_type     TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    activity_date   DATE NOT NULL,
    amount          INTEGER NOT NULL DEFAULT 0 CHECK (amount >= 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (event_id, user_id, rule_code, source_type, source_id)
);

CREATE INDEX IF NOT EXISTS idx_wish_reward_activities_progress
    ON wish_reward_activities (event_id, user_id, rule_code, activity_date);
CREATE INDEX IF NOT EXISTS idx_wish_reward_activities_grants
    ON wish_reward_activities (event_id, user_id, created_at DESC) WHERE amount > 0;

ALTER TABLE wish_reward_activities
    ADD COLUMN IF NOT EXISTS level SMALLINT NOT NULL DEFAULT 0 CHECK (level BETWEEN 0 AND 3);
UPDATE wish_reward_activities SET level = 1 WHERE amount > 0 AND level = 0;

CREATE TABLE IF NOT EXISTS news_posts (
    id                   SERIAL PRIMARY KEY,
    title                VARCHAR(120) NOT NULL CHECK (length(btrim(title)) > 0),
    summary              VARCHAR(300) NOT NULL CHECK (length(btrim(summary)) > 0),
    content              TEXT NOT NULL CHECK (length(btrim(content)) > 0),
    is_published         BOOLEAN NOT NULL DEFAULT FALSE,
    published_at         TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by           BIGINT,
    telegram_message_id  BIGINT,
    telegram_sent_at     TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_news_posts_public
    ON news_posts (is_published, published_at DESC, id DESC);

ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS cover_image TEXT;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS staff_account_id BIGINT REFERENCES staff_accounts(id) ON DELETE SET NULL;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS cover_alt TEXT;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS tags TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS external_source TEXT;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS external_id TEXT;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS external_url TEXT;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS external_game TEXT;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS external_category TEXT;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS external_created_at BIGINT;
ALTER TABLE news_posts ADD COLUMN IF NOT EXISTS external_last_modified BIGINT NOT NULL DEFAULT 0;
CREATE UNIQUE INDEX IF NOT EXISTS idx_news_posts_external_id
    ON news_posts (external_source, external_id) WHERE external_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_news_posts_external_game
    ON news_posts (external_game, external_created_at DESC) WHERE external_id IS NOT NULL;
UPDATE news_posts
SET is_published = TRUE,
    published_at = COALESCE(published_at, to_timestamp(external_created_at), now()),
    updated_at = now()
WHERE external_source = 'hoyolab' AND is_published = FALSE;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_tables WHERE tablename = 'tier_list_catalog_character')
        AND NOT EXISTS (SELECT 1 FROM pg_tables WHERE tablename = 'character_catalog') THEN
        ALTER TABLE tier_list_catalog_character RENAME TO character_catalog;
    ELSIF EXISTS (SELECT 1 FROM pg_tables WHERE tablename = 'tier_list_catalog_character') THEN
        DROP TABLE tier_list_catalog_character;
    END IF;
END $$;
ALTER TABLE character_catalog ADD COLUMN IF NOT EXISTS name TEXT;
ALTER TABLE character_catalog ADD COLUMN IF NOT EXISTS image TEXT;
ALTER TABLE character_catalog ADD COLUMN IF NOT EXISTS staff_account_id BIGINT REFERENCES staff_accounts(id) ON DELETE SET NULL;
ALTER TABLE character_catalog ADD COLUMN IF NOT EXISTS birth_month SMALLINT;
ALTER TABLE character_catalog ADD COLUMN IF NOT EXISTS birth_day SMALLINT;
ALTER TABLE character_catalog ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'game';
UPDATE character_catalog
SET name = COALESCE(data->>'name', name),
    image = COALESCE(data->>'image', image, '/static/api-media-link.svg');
ALTER TABLE character_catalog ALTER COLUMN name SET NOT NULL;
ALTER TABLE character_catalog ALTER COLUMN image SET NOT NULL;
ALTER TABLE character_catalog ALTER COLUMN game_code DROP NOT NULL;
ALTER TABLE character_catalog DROP CONSTRAINT IF EXISTS character_catalog_kind_check;
ALTER TABLE character_catalog ADD CONSTRAINT character_catalog_kind_check
    CHECK (kind IN ('game', 'community'));
ALTER TABLE character_catalog DROP CONSTRAINT IF EXISTS character_catalog_birthday_check;
ALTER TABLE character_catalog ADD CONSTRAINT character_catalog_birthday_check
    CHECK (
        (birth_month IS NULL AND birth_day IS NULL)
        OR (birth_month BETWEEN 1 AND 12 AND birth_day BETWEEN 1 AND 31)
    );
CREATE INDEX IF NOT EXISTS idx_character_catalog_birthday
    ON character_catalog (birth_month, birth_day) WHERE birth_month IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_character_catalog_name ON character_catalog (lower(name));

CREATE TABLE IF NOT EXISTS wish_items (
    id          SERIAL PRIMARY KEY,
    banner_id   INTEGER NOT NULL REFERENCES wish_banners(id) ON DELETE CASCADE,
    catalog_id  TEXT REFERENCES character_catalog(id) ON DELETE SET NULL,
    name        TEXT NOT NULL,
    rarity      SMALLINT NOT NULL CHECK (rarity IN (3, 4, 5)),
    item_type   TEXT NOT NULL CHECK (item_type IN ('character', 'weapon')),
    featured    BOOLEAN NOT NULL DEFAULT FALSE,
    image_url   TEXT,
    display_name TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (banner_id, name)
);

ALTER TABLE wish_items ADD COLUMN IF NOT EXISTS catalog_id TEXT
    REFERENCES character_catalog(id) ON DELETE SET NULL;

ALTER TABLE character ADD COLUMN IF NOT EXISTS catalog_id TEXT REFERENCES character_catalog(id) ON DELETE RESTRICT;
CREATE INDEX IF NOT EXISTS idx_character_catalog_id ON character (catalog_id);
UPDATE character c SET catalog_id = cc.id
FROM character_catalog cc
WHERE c.catalog_id IS NULL AND lower(c.name) = lower(cc.name)
    AND (SELECT COUNT(*) FROM character_catalog matches WHERE lower(matches.name) = lower(c.name)) = 1;
UPDATE character c SET catalog_id = 'tartaglia'
WHERE c.catalog_id IS NULL AND lower(c.name) = lower('Чайлд')
    AND EXISTS (SELECT 1 FROM character_catalog WHERE id = 'tartaglia');
UPDATE character c SET catalog_id = 'wanderer'
WHERE c.catalog_id IS NULL AND lower(c.name) = lower('Скарамучча')
    AND EXISTS (SELECT 1 FROM character_catalog WHERE id = 'wanderer');
UPDATE character c SET catalog_id = 'rhinedottir'
WHERE c.catalog_id IS NULL AND lower(c.name) = lower('Рэйндоттир')
    AND EXISTS (SELECT 1 FROM character_catalog WHERE id = 'rhinedottir');

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'character' AND column_name = 'birth_date'
    ) THEN
        UPDATE character_catalog cc SET birth_month = EXTRACT(MONTH FROM c.birth_date), birth_day = EXTRACT(DAY FROM c.birth_date)
        FROM character c
        WHERE c.catalog_id = cc.id AND c.birth_date IS NOT NULL AND cc.birth_month IS NULL
            AND (
                SELECT COUNT(DISTINCT c2.birth_date) FROM character c2
                WHERE c2.catalog_id = cc.id AND c2.birth_date IS NOT NULL
            ) = 1;
    END IF;
END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM character WHERE catalog_id IS NULL) THEN
        RAISE EXCEPTION 'character.catalog_id contains NULL values; link the cards manually before migration';
    END IF;
END $$;
ALTER TABLE character ALTER COLUMN catalog_id SET NOT NULL;

ALTER TABLE character_requests ADD COLUMN IF NOT EXISTS catalog_id TEXT
    REFERENCES character_catalog(id) ON DELETE RESTRICT;
CREATE INDEX IF NOT EXISTS idx_character_requests_catalog_id ON character_requests (catalog_id);
UPDATE character_requests r SET catalog_id = c.catalog_id
FROM character c
WHERE r.character_id = c.id AND r.catalog_id IS NULL;
UPDATE character_requests r SET catalog_id = c.catalog_id
FROM character c
WHERE r.request_type = 'create' AND r.catalog_id IS NULL AND lower(r.name) = lower(c.name);
UPDATE character_requests r SET catalog_id = cc.id
FROM character_catalog cc
WHERE r.catalog_id IS NULL AND lower(r.name) = lower(cc.name)
    AND (SELECT COUNT(*) FROM character_catalog matches WHERE lower(matches.name) = lower(r.name)) = 1;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM character_requests WHERE status = 'pending' AND catalog_id IS NULL) THEN
        RAISE EXCEPTION 'Pending character requests without catalog_id require manual linking before migration';
    END IF;
END $$;
ALTER TABLE character_requests ALTER COLUMN catalog_id DROP NOT NULL;
ALTER TABLE character_requests DROP CONSTRAINT IF EXISTS character_requests_catalog_required_pending;
ALTER TABLE character_requests ADD CONSTRAINT character_requests_catalog_required_pending
    CHECK (catalog_id IS NOT NULL OR status <> 'pending');

ALTER TABLE tag_alias ADD COLUMN IF NOT EXISTS catalog_id TEXT REFERENCES character_catalog(id) ON DELETE CASCADE;
UPDATE tag_alias ta SET catalog_id = cc.id
FROM character_catalog cc
WHERE ta.catalog_id IS NULL AND lower(ta.alias) = lower(cc.name)
    AND (SELECT COUNT(*) FROM character_catalog matches WHERE lower(matches.name) = lower(ta.alias)) = 1;

CREATE TABLE IF NOT EXISTS tag_character (
    tag_id       INTEGER NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
    character_id TEXT NOT NULL REFERENCES character_catalog(id) ON DELETE CASCADE,
    relation     TEXT NOT NULL CHECK (relation IN ('main', 'alias')),
    PRIMARY KEY (tag_id, character_id)
);
CREATE INDEX IF NOT EXISTS idx_tag_character_character ON tag_character (character_id, tag_id);
INSERT INTO tag_character (tag_id, character_id, relation)
SELECT t.id, cc.id, 'main'
FROM tag t
JOIN character_catalog cc ON lower(cc.name) = lower(t.name)
WHERE (SELECT COUNT(*) FROM character_catalog matches WHERE lower(matches.name) = lower(t.name)) = 1
ON CONFLICT DO NOTHING;
INSERT INTO tag_character (tag_id, character_id, relation)
SELECT ta.tag_id, cc.id, 'alias'
FROM tag_alias ta
JOIN character_catalog cc ON lower(cc.name) = lower(ta.alias)
WHERE (SELECT COUNT(*) FROM character_catalog matches WHERE lower(matches.name) = lower(ta.alias)) = 1
ON CONFLICT DO NOTHING;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_tier_list_entry_catalog' AND conrelid = 'tier_list_entry'::regclass
    ) THEN
        ALTER TABLE tier_list_entry
            ADD CONSTRAINT fk_tier_list_entry_catalog
            FOREIGN KEY (character_id) REFERENCES character_catalog(id) ON DELETE RESTRICT NOT VALID;
    END IF;
END $$;
ALTER TABLE tier_list_entry VALIDATE CONSTRAINT fk_tier_list_entry_catalog;
CREATE INDEX IF NOT EXISTS idx_tier_list_entry_character ON tier_list_entry (character_id);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_views WHERE schemaname = 'frontend_public' AND viewname = 'characters'
    ) THEN
        EXECUTE $view$
            CREATE OR REPLACE VIEW frontend_public.characters AS
            SELECT
                c.id,
                c.owner_user_id,
                c.name,
                make_date(2000, cc.birth_month::integer, cc.birth_day::integer) AS birth_date,
                c.photo_file_id,
                c.description,
                c.is_primary,
                c.position_id,
                c.wiki_url,
                c.photo_position_x,
                c.photo_position_y
            FROM character c
            JOIN users u ON u.id = c.owner_user_id
            LEFT JOIN character_catalog cc ON cc.id = c.catalog_id
            WHERE u.left_at IS NULL
        $view$;
    END IF;
END $$;
ALTER TABLE character DROP COLUMN IF EXISTS birth_date;

ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS media_width INTEGER;
ALTER TABLE tag_usage ADD COLUMN IF NOT EXISTS media_height INTEGER;
CREATE INDEX IF NOT EXISTS idx_tag_usage_missing_dimensions ON tag_usage (id)
    WHERE media_width IS NULL AND media_file_id IS NOT NULL;