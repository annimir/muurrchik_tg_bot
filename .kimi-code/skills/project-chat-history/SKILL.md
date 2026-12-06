---
name: project-chat-history
description: Восстанавливает контекст разработки muurrchik_tg_bot по истории чата, предыдущим задачам, MR и проверкам
type: prompt
whenToUse: Когда пользователь просит продолжить предыдущую работу, вспомнить историю проекта или изменить ранее реализованные функции тегов, админки, веба и карточек Telegram
---

# История разработки muurrchik_tg_bot

Используй этот документ как исторический контекст, а не как список новых задач. Перечисленные ниже изменения уже реализованы, если явно не указано обратное. Перед новой работой сверяйся с текущей веткой, Git и кодом: состояние репозитория могло измениться после сохранения этой заметки.

Не повторяй завершённые проверки, очистку базы или пересборку контейнеров без новой необходимости. Не включай в коммиты пользовательские untracked-файлы без запроса.

## Проект и рабочий процесс

- Всегда отвечать пользователю на русском; в начале проектных задач загружать этот скилл для восстановления контекста.
- Telegram-бот и веб-приложение с админкой, PostgreSQL, Docker Compose и тестами на `unittest`.
- Работа велась в отдельных feature/fix-ветках; после изменений пользователь обычно просил commit, MR и пересборку dev-контейнеров.
- По подтверждению пользователя от 15.11.2026 стандартный процесс выпуска изменений кода:
  1. Создать feature/fix-ветку от актуального `master`.
  2. Добавить в commit только относящиеся к задаче файлы; пользовательские untracked-файлы, включая `.kimi-code/`, не включать.
  3. Отправить ветку в `origin` и создать MR в `master`.
  4. Дождаться всех обязательных проверок, влить MR без обхода защиты ветки.
  5. Дождаться CI и автоматического publish/deploy, затем проверить изменённый сценарий и healthy-статусы на проде.
- Не делать прямой push в защищённый `master`: изменения проводить через MR. Локальные правки без запроса на выпуск не коммитить и не публиковать.
- Стандартная полная проверка, использованная в последнем этапе:

  ```bash
  TZ=UTC TEST_POSTGRES_DSN='host=localhost port=5432 dbname=test_bot_ci user=bot_user password=bot_password' PYTHONIOENCODING=utf-8 python -m unittest discover -s tests -v
  python -m ruff check .
  ```

- Пересборка dev bot и web выполнялась через `docker compose up -d --build bot web`; для отдельного изменения пересобирался только нужный сервис.
- Последняя полная проверка: 66 тестов, OK; Ruff и Docker build также прошли.
- Не трогать оставленные пользователем untracked-файлы `.browser-check/` и `Снимок экрана 2026-11-03 100711.png`.

## Хронология задач

### 1. Семантическая карта и облако слов

В веб добавлен раздел аналитики по полученной истории чата: семантическая карта и облако слов.

- Ветка: `feature/chat-insights`.
- Commit: `adeca14 Add semantic chat insights`.
- MR #6: https://github.com/annimir/muurrchik_tg_bot/pull/6
- Merge commit в `master`: `55fec83`.

### 2. Тегирование нескольких фото

Исправлена обработка Telegram media group: если пользователь отмечает тегом несколько фото, в веб должны загружаться все элементы группы, а не только одно.

- Ветка: `fix/multi-media-responce`.
- Commit: `1ae79d5 Fix tagging for Telegram media groups`.
- MR #7: https://github.com/annimir/muurrchik_tg_bot/pull/7
- Merge commit: `94c008e`.

### 3. Поиск похожих тегов и подтверждение создания

Исходная ошибка: новый тег `митя` ошибочно сопоставлялся с `еимия`, после чего сообщение со строкой `67%` вызывало `configparser.InterpolationSyntaxError`. Процент в подставляемом тексте должен быть безопасен для `ConfigParser`.

Реализовано:

- более осторожное нечёткое сопоставление, чтобы близкие варианты вроде `Арлекииино` и `Арлекино` распознавались, а короткие непохожие теги не связывались случайно;
- при предположительном совпадении пользователь подтверждает выбор вместо автоматического связывания;
- доступны создание нового тега с подпиской и выбор существующего;
- к кнопке подписки на новый тег добавлена `Отмена`;
- по просьбе пользователя выполнялась очистка ошибочных тегов в БД; не повторять её автоматически без нового анализа и подтверждения.

Примеры ожидаемого поведения из проверки: `#митя` создаётся и позволяет подписаться; `#мииитяя` и `#ммииииттяяя` не должны ошибочно попадать в существующий `митя`.

- Ветка: `fix/search-new-tag`.
- Commit: `c3f15ff Improve tag matching and confirmation flow`.
- MR #8: https://github.com/annimir/muurrchik_tg_bot/pull/8
- Merge commit: `dd444bd`.

### 4. Отображение тегов и имён игроков в вебе

- В фильтре тегов используемые теги выводятся первыми и сортируются по алфавиту.
- В разделе «Игроки» длинные имена не должны выходить за границы карточки.
- Обсуждался показ inline-кнопок только автору команды в Telegram; в сохранённом контексте нет подтверждения, что эта идея была реализована.

### 5. Теги, алиасы и персонажи

Принятая модель: алиасы не сливают пользователей/игроков в одну личность. Например, игрок может быть привязан к основному тегу `Фокалорс`, а `Фурина` — связанный тег/алиас для общего триггера и подписок. Другой игрок теоретически может быть привязан к `Фурина` отдельно.

В админке добавлен раздел «Теги и алиасы» и затем доработан:

- связывание тегов с алиасами и привязка персонажей к тегам;
- поиск тегов и персонажей по аналогии с поиском в «Медиа»;
- имена в селекторах без символа `#`;
- ошибка занятого имени показывает существующую связь, а не только общий текст;
- основные теги: префиксный поиск, фильтр по статусу и быстрый поиск;
- переход по имени тега в детальную карточку: изменение статуса, удаление тега, удаление алиасов и привязки персонажа;
- цветные рамки/бейджи статусов;
- исправлены отступы между контейнерами на странице тега и `/tags`;
- «Основные теги» и «Привязка персонажей» сворачиваются кнопкой-стрелкой с двумя состояниями;
- в привязке персонажей поиск, селекторы и кнопка компактно выровнены, добавлен поиск как в управлении тегами.

### 6. Принадлежности персонажей

Добавлено администрирование affiliations:

- создание, редактирование и удаление принадлежностей;
- назначение персонажу нескольких принадлежностей;
- поиск нужной принадлежности по имени с префиксным совпадением.

Пример существующей связи из данных: у `Царицы` есть принадлежность `Фатуи`; это affiliation, а не алиас.

Изменения п. 4–6 собраны вместе:

- Ветка: `fix/web-tag-order-and-usernames`.
- Commit: `858fb5a Add tag and affiliation administration`.
- MR #9: https://github.com/annimir/muurrchik_tg_bot/pull/9
- Merge commit: `f31deca`.

### 7. Расширенные карточки Telegram и управление фото

Последний завершённый этап. По предоставленному пользователем макету карточка `/card` дополнена:

- фото персонажа;
- владельцем, играми, должностью и принадлежностями;
- краткой и полной биографией;
- редактированием текущего сообщения вместо отправки нового при переключении описания;
- кнопками «Полное»/«Краткое» и пагинацией без новых сообщений.

Дополнительно:

- `character.wiki_url` имеет приоритет над Wiki роли;
- в админке можно загружать, заменять и удалять фото персонажей и ролей;
- если у игрока нет фото персонажа, карточка использует картинку роли;
- поддержаны PNG/JPEG/WEBP до 10 МБ;
- локальные фото хранятся как `local:<filename>` в общем `media_data` volume для сайта и бота;
- обновлены публичные маршруты фото и интеграционные тесты.

Проверено: 66 тестов, Ruff, Docker build, запуск bot/web в dev и наличие `character.wiki_url` с общим volume.

- Ветка: `feature/telegram-rich-card`.
- Commit: `12c7d79 Add rich Telegram cards and photo management`.
- MR #10: https://github.com/annimir/muurrchik_tg_bot/pull/10
- На момент сохранения ветка отправлена в `origin`, MR создан; не считать его влитым без проверки.

### 8. Фильтры персонажей внутри тирлиста

В редакторе и на публичной странице тирлиста добавлены общие фильтры по имени, игре, региону, стихии, полу, фракции и редкости. Они работают для карточек во всех тирах, комбинируются, скрывают пустые строки и показывают число совпадений. Экспорт PNG использует видимые после фильтрации карточки.

В каталог добавлены отдельные `affiliations`; заполнены «Фатуи» и «Дом очага» для связанных персонажей. «Фатуи» убрано из регионов Тартальи и Арлекино.

Ветка `feature/tierlist-character-filters`, commit `77a952a`, MR #42 влит в `master` merge commit `3f071ba`. Проверено: 128 тестов, Ruff, синтаксис JS и реальный сценарий в Chrome на редакторе и публичной странице с экспортом PNG.

### 9. Будущие и неигровые персонажи в тирлистах

В каталог добавлен 21 персонаж с локальными WebP-изображениями: Анастасия, Даника, Ной, Алиса, Дайнслейф, Панталоне, Пьеро, Дотторе, Барбелот, Рейндоттир и Набериус отдельными карточками, Ронова, Астарот, Асмодей, Капитано, Пульчинелла, Синьора, Ария, Канон, Сонет и Рерир (Рери).

- Анастасия и Даника отмечены `upcoming`, остальные новые — `npc`; старые записи по умолчанию `playable`.
- Для NPC редкость `null`; неизвестная стихия — `unknown`, уточнённые пользователем стихии сохранены; шаблон не выводит `None★`.
- Добавлены бейджи «Скоро»/«NPC» и фильтр «Тип».
- Новые фракции: «Ведьмин шабаш», «Пять грешников», «Четыре тени», «Богини Луны».
- Общий размер каталога — 150 персонажей.

Ветка `feature/tierlist-npc-characters`, commit `b13b256`, MR #43: https://github.com/annimir/muurrchik_tg_bot/pull/43. MR открыт; Lint, unit/integration tests и Docker build прошли. Локально проверено: 129 тестов, Ruff, синтаксис JS/JSON, реальные сценарии в Chrome с новыми метаданными, фильтрами, перемещением Капитано в S, сохранением и публичной страницей.

### 10. Новый фронтенд `paimon-next` и `next.murrlestia.ru`

30.11.2026 изучен отдельный репозиторий `C:/Users/ndrnk/PycharmProjects/paimon-next` (`origin`: `https://github.com/lanialove/paimon-next.git`, ветка `main`, initial commit `c9656b9`). Это React 19 + TypeScript + Vite, Node.js 24. Локальный Vite отвечал `200 OK` на `http://localhost:5173/`; визуальная приёмка в этой проверке не выполнялась.

Уже есть главная, галерея, игроки и профили, календарь и центр помощи. Данные в основном тестовые; игровые события календаря загружаются напрямую из стороннего `api.ennead.cc`. Точка будущей интеграции — `src/data/repository.ts` и `PaimonRepository` в `src/data/types.ts`.

Перед работой в `paimon-next` обязательно прочитай его `AGENTS.md` и актуальный `docs/HANDOFF.md`: там основной сохранённый контекст фронтенда, карта сайта и проверки.

Рабочее направление для безопасного тестирования дизайна администраторами — `next.murrlestia.ru`, не затрагивая текущие сайт и бота. Рекомендованная архитектура:

- React собирается в статический `dist` и раздаётся Nginx с SPA fallback на `index.html`; постоянный Node.js-процесс на проде не нужен.
- `/api/v1` и необходимые `/media` на поддомене проксируются в существующий FastAPI основного проекта, чтобы избежать CORS.
- Второй полноценный бэкенд и отдельная база не нужны: сначала добавляется read-only JSON API поверх текущей PostgreSQL; Telegram-бот и старые HTML-маршруты продолжают работать.
- Неперенесённые разделы временно ведут на `https://murrlestia.ru` через `VITE_LEGACY_SITE_URL`.
- Авторизация, операции записи и перенос админки — отдельный поздний этап; не расширять текущую session-cookie на поддомены без отдельного проектирования.
- Для тестового поддомена предложены `noindex` и опциональный Basic Auth.

Отдельно покупать/регистрировать поддомен не нужно. DNS `next.murrlestia.ru` уже указывал на текущий сервер `87.199.209.239`.

01.12.2026 выпуск `v0.2.1-f235fd7` опубликован на `https://next.murrlestia.ru`. React dist раздаёт host Nginx из `/opt/paimon/next/current` (symlink на `/opt/paimon/next/releases/v0.2.1-f235fd7`), Docker для фронтенда не используется. Конфигурация сохранена в `paimon-next/deploy/next.murrlestia.ru.conf`. Certbot выпустил сертификат до 01.03.2027 и настроил автопродление и redirect HTTP→HTTPS.

Доступ ко всему поддомену закрыт Nginx Basic Auth (`admin`, htpasswd `/etc/nginx/paimon-next.htpasswd`, root:www-data 640); пароль передан пользователю в чате и не сохранён в репозитории. Включены `X-Robots-Tag: noindex, nofollow, noarchive` и `robots.txt` с `Disallow: /`. Проверено: без/с неверным паролем 401, с верным 200 для главной, deep link и JS, основной сайт 200. Тесты фронтенда 25/25 и production build прошли.

01.12.2026 настроен CI/CD через PR #1 (`ee871ef`, merge `9db2428`): https://github.com/lanialove/paimon-next/pull/1. В репозитории `.github/workflows/deploy-next.yml` запускает npm test/build для PR и публикует main через `deploy/publish.sh`; статика атомарно переключается по SHA в `/opt/paimon/next/releases`, при неуспешной проверке предусмотрен rollback. Nginx, README, AGENTS и HANDOFF обновлены. Secrets `DEPLOY_*` и `NEXT_ADMIN_PASSWORD` настроены, приватный ключ пользователь добавил через GitHub UI. Первый GitHub Actions run 46701949229 (build и deploy) прошёл, current = `9db2428850fbf7feea99d16161fb7599963a8b95`, прежний релиз `v0.2.1-f235fd7` сохранён. Повторно проверены next 200/401, `/calendar` 200 и основной сайт 200. JSON API сообщества пока не реализован.

### 11. Read-only доступ фронтендера к production PostgreSQL

01.12.2026 по запросу пользователя создан безопасный прямой доступ для фронтендера `lanialove` без открытия PostgreSQL в интернет.

- SQL: `database/frontend_readonly.sql` (пароль в файл не сохраняется).
- Роль: `paimon_frontend_ro`, база `bot_db`, CONNECTION LIMIT 3, `default_transaction_read_only=on`, statement timeout 15s, idle transaction timeout 30s, lock timeout 3s, search_path `frontend_public, pg_catalog`.
- Схема `frontend_public`: 20 views для публичных пользователей, персонажей, игр, тегов, медиа, новостей, календаря и тирлистов. Telegram ID, admins, заявки, подписки, wishes и служебные логи не выданы.
- Роль не имеет SELECT на базовые `public.users`/`public.admins`, CREATE в `public` или INSERT в выданные views. Проверено через реальный SSH-туннель: SELECT users/media успешен, SELECT admins и INSERT запрещены (`42501`).
- Пароль роли передан пользователю в чате, в Git/HANDOFF не сохранять.
- Публичный SSH-ключ `lanialove` добавлен в `/home/deploy/.ssh/authorized_keys` с `command="/bin/false"`, no-pty/no-forwarding кроме `permitopen="172.18.0.2:5432"`. Shell заблокирован, туннель только к внутреннему IP `paimon-postgres-1`.
- Подключение: `ssh -N -L 15432:172.18.0.2:5432 deploy@murrlestia.ru`, затем PostgreSQL `127.0.0.1:15432`, `bot_db`, роль выше.
- Важно: `172.18.0.2` — текущий внутренний IP контейнера. После пересоздания postgres он может измениться; тогда обновить `permitopen` в authorized_keys и команду туннеля. Временный тестовый ключ удалён, shell и запись проверены как заблокированные.

### 12. Read-only API v1 и реальные данные в `paimon-next`

01.12.2026 завершён первый API-этап. Backend MR #63 `1b17abf` влит в master merge `a516d766d1e66569517368fff6e9917283f8d982`, CI и production publish/deploy прошли. Frontend PR #2 `fe020cd` влит в main merge `282593cb217eac118aeb91f675e3b395f94993f8`, GitHub Actions run 46709801505 build/deploy успешен; current frontend — этот SHA.

Backend `web/routes/api_v1.py` предоставляет только GET:
- `/api/v1/media` и `/api/v1/media/{id}`: 24 элемента на страницу, page/pages/total, kind/tag/sort/date_from/date_to/page;
- `/api/v1/news`;
- `/api/v1/players` и `/api/v1/players/{slug}`: профили, персонажи, игры, титулы, работы, тирлисты и новости.

`video_link` → `link`, slug = публичный числовой user ID в строке, Telegram ID и приватные поля не возвращаются. Ссылки на файлы — существующие `/media` основного домена. API доступен как `https://murrlestia.ru/api/v1` (не same-origin proxy): CORS только `https://next.murrlestia.ru` и локальный Vite 5173, GET only. Проверен CORS и для файлов `/media/files/{id}`. Placeholder ссылок — `web/static/api-media-link.svg`. Контракт задокументирован в основном README.

Frontend `src/data/httpRepository.ts` подключает реальные данные; галерея получает страницы и кнопку «Показать ещё», глобальный поиск догружает все страницы. Width/height в БД отсутствуют: React измеряет naturalWidth/naturalHeight и обновляет masonry. Игровой календарь продолжает использовать внешний `api.ennead.cc`; его дни рождения остаются моками. Авторизация и write API не реализованы.

Проверки: backend 150 тестов + Ruff, frontend 28 тестов + typecheck/build, CI обоих репозиториев. Production API: 69 игроков, 2 новости, 176 фото, page 2 по 24; Telegram ID отсутствует. Chrome на production next: реальный каталог из 69 игроков, `/media?type=photo` показывает 24 из 176, отдельный материал и профиль без ошибок. next без пароля 401, с паролем 200, основной сайт 200; backend bot/web/postgres healthy. Локальные mock/браузерные временные файлы и Vite-процесс очищены/остановлены.

### 13. OpenAPI и Swagger UI для фронтендера

01.12.2026 добавлена документация публичного API. Backend MR #64 (`a8e1e0c`, merge `a2fd681`) включает `/api/v1/openapi.json` и Pydantic response models; MR #65 (`aa1e6e2`, merge `a21dfa2`) дополнительно ограничивает components.schemas только моделями, достижимыми по `$ref` публичных routes. Оба production deploy прошли.

Схема содержит ровно 5 путей: media list/detail, news, players list/profile. Модели: MediaAuthor, MediaItem, MediaPage, NewsItem, PlayerCharacter, PlayerProfile, PlayerSummary, PlayerTierlist, HTTPValidationError, ValidationError. Admin/HTML paths и Body_admin-схемы отсутствуют. `/docs` и `/redoc` остаются отключены.

Frontend PR #3 (`69d7ca6`, merge `606814dc246532a0617257e557333ebd3406113d`) опубликован через GitHub Actions run 46714468060. Swagger UI: `https://next.murrlestia.ru/api-docs.html`, статический `public/api-docs.html` со Swagger UI 5.17.14 из jsDelivr, схема `https://murrlestia.ru/api/v1/openapi.json`, Try it out только GET. Basic Auth общий для next, изменения Nginx не потребовались.

Проверено: backend 151 тест и Ruff; frontend 28 тестов и build; production OpenAPI не содержит admin models; Chrome реально рендерит Swagger routes и schemas без Failed to fetch; `/api-docs.html` без пароля 401, с паролем 200. README обоих проектов и `paimon-next/docs/HANDOFF.md` обновлены.

### 14. Полный публичный read-only API каталога

01.12.2026 backend MR #66 (`e7ba4a9`, merge `0e622d4a3d90c0188d365d135e634ce2f8899804`) расширил API до 19 публичных GET paths и 37 моделей. Production CI/deploy успешен, bot/web/postgres healthy. Frontend docs PR #4 (`83fab00`, merge `34a1405e08978136376706bd55b98fddcb3395e2`) обновил README и HANDOFF.

Новые endpoints `web/routes/api_catalog.py`:
- `/characters`, `/characters/{id}` — персонажи, владельцы, теги и связанные материалы;
- `/tierlists`, `/tierlists/{id}`, `/tierlists/catalog` — списки, раскладки и каталог;
- `/calendar/events` — события, циклы и дни рождения с date_from/date_to/game/type;
- `/news/{id}` — полная новость;
- `/tags`, `/games`, `/lore`, `/insights`, `/commands`, `/stats`;
- `/search?q=` — до 8 результатов в группах media/players/characters/tags/news/tierlists.

Старые контракты media/news/players не изменены. Молитвы, аккаунт, админка и write API не добавлены. Swagger `/api-docs.html` обновляется автоматически по новой схеме, отдельный frontend deploy кода не требуется.

Проверки: 154 теста и Ruff. Production: 38 персонажей, 9 тирлистов, 16 событий календаря, 91 запись лора, 48 узлов карты чата, stats users=69/characters=38/tags=355/media=222. Детальный character имеет 4 media, tierlist #1 имеет 129 entries. OpenAPI 19 paths/37 models, admin paths и Body_admin отсутствуют. Chrome Swagger показывает новые модели без ошибок загрузки.

### 15. Ноябрь 2026: лор и карта чата

02.12.2026 пользователь предоставил `result_11_2026.json` (14199 записей, включая 02.12). Для обновления использованы только сообщения ноября: 13675. Старый полный `result.json` позволил пересчитать общий период: previous до 01.11 = 999916 записей + ноябрь, merged 1013591, затем штатный `build_chat_insights`.

Backend MR #67 (`4336249`, merge `e29ee57a2fcd32484ed7e4b0a0209b92bfc8e015`) содержит:
- 13 подтверждённых записей лора: запуск сайта, тирлисты/PNG/NPC, карточки участников, юбилеи, события Genshin/HSR/ZZZ, лазанья;
- новую категорию `community` («Сообщество»), чтобы не привязывать общие события к игре;
- `web/content/lore.json`: 105 записей, 9 в community; counts по играм genshin=34, hsr=32, zzz=30;
- `web/content/chat_insights.json`: 884333 сообщения, last_date 30.11.2026 23:47:17; за 2026 — 223549 сообщений, 67 авторов, 48 nodes/96 edges.

Проверки: 154 теста и Ruff; все новые source ID найдены в ноябрьской выгрузке. Production CI/deploy прошёл, bot/web/postgres healthy. API lore=105, community=9, insights all=884333, period2026=223549/67. Chrome `/lore?game=community` и `/insights` подтверждает текущие данные. Исходные result.json и result_11_2026.json остаются untracked и не включены в коммит. Frontend docs PR #5 (`426df08`, merge `ccafe00ff07f7f14a896dc338d8b442628e50fbe`) обновляет HANDOFF; CI/deploy успешен.

### 16. Общий Redis-кэш внешнего календаря

03.12.2026 внешние JSON календаря перенесены из браузера в общий Redis-кэш backend. Ennead, StarRailAssistant, genshin-db и JSON-каталог Enka ZZZ доступны только через фиксированные `/api/v1/calendar/...` маршруты, открытого прокси произвольных URL нет. `/calendar/events` по-прежнему использует PostgreSQL для событий сообщества и дней рождения.

- Универсальный `services/external_api_cache.py`: свежесть 15 минут, stale до 48 часов, single-flight блокировка, последний успешный ответ при сбое, прямой запрос при недоступном Redis.
- Redis 8.2: AOF `appendfsync everysec`, volume, 128 МБ, `allkeys-lru`, healthcheck, без опубликованного порта.
- Backend MR #68 и исправления #69–71, frontend PR #11. CD дополнительно синхронизирует `compose.prod.yml` и `deploy.sh`, сохраняя резервные копии и проверяя Compose. Deploy-пользователю выданы права на эти файлы.
- Production: внешние API отвечают 200, CORS работает, OpenAPI 24 GET paths. Проверки: 159 backend-тестов и Ruff, 78 frontend-тестов и build. Реальные запросы и AOF-перезапуск подтверждены.

### 17. Канонический каталог персонажей

По `db_discus.json` реализована модель, разделяющая канонического персонажа, роль игрока и тег:

- `character_catalog`: id, игра, имя, день/месяц рождения, изображение, JSONB-метаданные и тип `game`/`community`;
- `character.catalog_id`: связь карточки игрока с каталогом, сохраняются владелец, отображаемое имя, биография и пользовательское фото;
- `tag_character`: явные связи `main`/`alias`, поэтому Фурина и Фокалорс остаются разными ролями, но могут иметь общий тег;
- tierlist entries используют те же строковые ID, старые раскладки не переписывались;
- календарь включает канонические дни рождения без владельца, галерея получила фильтр `game` через связи тегов;
- админка позволяет выбрать канонического персонажа и показывает карточки, которым нужна ручная привязка;
- `/character-catalog` и деталь с владельцами/тегами добавлены в Swagger.

Backend MR #72 и frontend PR #12, релизы `v0.4.0` в обоих репозиториях. Production: 315 канонических записей (151 Genshin, 99 HSR, 65 ZZZ), 135 дней рождения, 119 материалов по Genshin, OpenAPI 26 GET paths. Проверки: 163 backend-теста и Ruff, 78 frontend-тестов, production deploy. HSR-изображения сжаты примерно с 400 до 8 МБ, Docker build проходит.

После ручной привязки пользователем оставшихся карточек добавлена curated-миграция MR #73, релиз backend `v0.4.1`: Фанет и Гуй Чжун — Genshin NPC; Киана Каслана и Сенти — игровые персонажи HI3; Шерстяка — HSR NPC; Себастьян и Сэнсома Томура — community. Production содержит 320 записей, непривязанных карточек не осталось. Ранее выбранные вручную связи не перезаписывались. Для новых записей пока нейтральная заглушка изображения.

### 18. Размеры медиа для галереи

Backend MR #74 и frontend PR #13, релизы backend `v0.4.2` и frontend `v0.4.1`.

- `tag_usage.media_width` и `media_height`; размеры новых Telegram-фото и видео сохраняются сразу.
- `/api/v1/media` и OpenAPI `0.4.2` возвращают `width`/`height`, если они известны.
- `web/media_dimensions.py` выполняет возобновляемый backfill через Pillow и PyAV; уже заполненные строки не трогает, одинаковые file_id не скачивает повторно.
- Backfill запускается после production deploy. На dev обновлены 84 файла без ошибок, повторный запуск дал 0 изменений.
- MR #75 исправляет бесконечное повторение недоступных файлов: запуск завершается после ошибочного пакета, повторная попытка возможна на следующем deploy. Лог ошибок содержит только тип исключения, без URL и секретов.
- Frontend использует размеры в masonry, карточках и скелетонах; при отсутствии сохраняется измерение в браузере.

Проверки: 167 backend-тестов и Ruff, 78 frontend-тестов и build, реальный сценарий в Chrome, production API и deploy успешны. Текущие синхронизированные ветки: backend `6c9a97f`, frontend `c97c671`.

### 19. Канонические страницы персонажей и тирлисты

Backend MR #76 влит merge `e166788`, frontend PR #19 — merge `8b6c56d`; production deploy обоих проектов успешен. Backend OpenAPI `0.5.0` возвращает материалы канонического персонажа, ссылки владельцев на отдельные роли и `previewRows` тирлистов. Frontend предлагает `/characters`, `/characters/:id`, `/character-cards/:id`, `/tierlists` и `/tierlists/:id` с поиском, фильтрами, переходами и экспортом видимой раскладки в PNG. Для Canvas исправлены `Vary: Origin` и загрузка изображений через Blob. Перед PR frontend влит свежий `origin/main` с оптимизациями; новые страницы используют lazy loading и prefetch. Проверено: 168 backend-тестов и Ruff, 97 frontend-тестов, typecheck/build, Chrome на 1440/390 и production API. Локальные ветки: backend `e166788`, frontend `8b6c56d`. GitHub Releases `0.5.0` ещё не создавались; версия frontend в package остаётся `0.4.3` до отдельного релизного PR.

### 20. Привязанные персонажи и секции игр

Frontend PR #22 влит merge `e5aa9f4`, production deploy успешен. `/characters` по умолчанию показывает 35 привязанных к игрокам записей, группирует их по Genshin, HSR и HI3, а `all=1` открывает все 320 с привязанными первыми. Игры переключаются кнопками в стиле календаря; поиск, фильтры, игра и режим сохраняются в URL. Привязка вычисляется по `catalogId` из `/players` параллельно с `/character-catalog`, без сотен детальных запросов. Проверено: 99 frontend-тестов, typecheck/build и Chrome на 1440/390 с production API. Локальный `main` синхронизирован на `e5aa9f4`.

### 21. Пояснительная записка автора тирлиста

4.12.2026 в backend-ветке `feature/tierlist-author-note` и одноимённой frontend-ветке добавлена опциональная `tier_list.author_note` до 2000 символов. Поле доступно при создании и в редакторе тирлиста, сохраняет многострочный текст с нормализацией CRLF→LF, очищается пустым значением и не показывается на публичной странице без текста. Старый и новый frontend выводят отдельный блок «Пояснительная записка автора», не смешивая его с названием и описаниями тиров. API списка и детали возвращает `authorNote`; OpenAPI обновлён до `0.5.1`, frontend `package.json` остаётся `0.5.1` без нового релиза. Проверены 168 backend-тестов, повторный `tests.test_tierlists` после нормализации, Ruff, 121 frontend-тест, typecheck/build и Chrome на 1440/390 с реальным созданием/редактированием через форму и чтением в React. Backend MR #77 влит merge `d235d91a037c55b7dff938b3660817ede4a985a1`, frontend PR #31 — merge `8374a950a023c9bc0a401c9700ef535c2d0ae0df`. Оба production deploy успешны; production OpenAPI 0.5.1 содержит `authorNote`, основной сайт и публичный тирлист отвечают 200, `next.murrlestia.ru` без Basic Auth — 401.

### 22. Устойчивая авторизация аккаунта: этап 1

6.12.2026 в backend-ветке `feature/account-auth-resilience` начат перенос авторизации на общий модуль. Telegram Login Widget остаётся первичным способом входа; три callback админки, молитв и тирлистов используют единый `create_telegram_login_response`. Подписанная stateless-cookie заменена непрозрачным случайным токеном: `auth_sessions` хранит только его SHA-256-хеш, внутренний `user_id`, CSRF-токен, способ входа, время создания/активности и отзыв. Планового повторного входа больше нет: cookie продлевается при посещении HTML-страниц, а серверная сессия действует до выхода, отзыва или очистки cookie. Выход отзывает токен на сервере; в ЛК добавлено «Выйти со всех устройств». Конфигурация `session_ttl_seconds` и неиспользуемый `web.secret_key` удалены из документации, вместо них заданы срок продления cookie и интервал touch. Проверены 40 относящихся тестов ЛК, молитв, тирлистов и безопасности, затем полный набор — 176 тестов, OK, 2 Redis-проверки без `TEST_REDIS_URL` пропущены; Ruff прошёл. Следующие локальные этапы: пароль с восстановлением и rate limiting, passkeys, затем авторизация `paimon-next`.

### 23. Устойчивая авторизация аккаунта: этап 2 — пароль и восстановление

6.12.2026 в той же backend-ветке добавлен общий `/login`: Telegram и необязательные логин/пароль открывают тот же существующий `users.id`, старые адреса входа сохранены. Пароль задаётся в `/account/security`, проверяется при изменении и хранится только как Argon2id (`argon2-cffi==25.1.0`, 19 MiB, `t=2`, `p=1`); минимум 15 и максимум 128 символов, без правил обязательного состава. Логин нормализуется через `casefold`, уникален и не совпадает автоматически с публичным Telegram username. Предусмотрены pre-auth CSRF, одинаковые ошибки и dummy-hash для несуществующего логина. `auth_login_attempts` временно и прогрессивно ограничивает перебор по логину и IP без постоянной блокировки. Десять одноразовых кодов восстановления хранятся как SHA-256-хеши; сброс меняет пароль, отзывает все сессии и старые коды, автоматического входа после сброса нет. Смена пароля в ЛК отзывает остальные устройства, сохраняя текущую сессию. Старые дублирующиеся шаблоны входа и неиспользуемый `itsdangerous` удалены. Полный набор: 179 тестов, OK, 2 Redis-проверки без `TEST_REDIS_URL` пропущены; Ruff прошёл.

### 24. Устойчивая авторизация аккаунта: этап 3 — passkeys

6.12.2026 добавлены passkeys через `webauthn==3.0.1`: регистрация нескольких discoverable credentials в `/account/security` и вход без логина на `/login`. RP ID и origins настраиваются через `web.passkey_rp_id` / `web.passkey_origins`; resident key и user verification обязательны. Серверные challenge разделяются по назначению, живут пять минут и атомарно погашаются; в БД сохраняются credential ID, публичный ключ, счётчик, название и признак backup, приватный ключ не передаётся. Вход создаёт ту же постоянную серверную сессию с `auth_method=passkey`. Реализованы JSON CSRF, pre-auth CSRF, удаление только своего credential и подтверждение текущим паролем, если он задан. Полный набор: 182 теста, OK, 2 Redis-проверки без `TEST_REDIS_URL` пропущены; Ruff, синтаксис JS и Docker build прошли. Реальный headless Edge с виртуальным CTAP2 internal authenticator подтвердил регистрацию, вход после полной очистки cookies без Telegram, persistent-cookie и сохранение ЛК после reload. Временные браузерные файлы и тестовый пользователь удалены.

### 25. Устойчивая авторизация аккаунта: этап 4 — React `/account`

6.12.2026 backend получил same-origin `/api/auth`: pre-auth CSRF, session с публичным `user.id` без Telegram ID, password login/recovery/settings, logout/revoke-all и aliases единых WebAuthn-обработчиков. Ответы сессии `no-store`; даты passkeys сериализуются ISO, найденная реальным React E2E ошибка `datetime` закрыта регрессионным тестом. В `paimon-next` ветке `feature/account-auth` `/account` перенесён в React: вход/восстановление, настройка пароля и кодов, регистрация/удаление passkeys, выход и отзыв устройств; Telegram остаётся переходом на основной сайт. `accountEntry` внутренний, страница lazy и со скелетоном, session API вызывается при полном входе в приложение для продления cookie. Vite proxy направляет auth API на `localhost:8000`; Nginx config проксирует только `/api/auth/` на основной домен без расширения CORS, `nginx -t` в контейнере прошёл. Production требует применить Nginx config и задать RP ID `murrlestia.ru` с origins основного и next доменов; публикация не выполнялась. Проверки: 184 backend-теста и Ruff, 135 frontend-тестов, typecheck/build, синтаксис JS. Реальный Edge CTAP2 на React подтвердил password login, passkey registration/login после очистки cookies, persistent-cookie и отсутствие переполнения на 1440/390 px. Временные процессы, браузерные профили и тестовые пользователи очищены.

### 26. Исправление первичного Telegram-входа после ручной приёмки

6.12.2026 пользователь обнаружил, что при отсутствии настроенного пароля экран показывает только логин/пароль и passkey. Причины: старый интерфейс полагался на внешний `telegram.org/js/telegram-widget.js`, который не загружался, а React скрывал Telegram-ссылку при пустом `VITE_LEGACY_SITE_URL`. Добавлена явная ссылка `https://oauth.telegram.org/embed/{bot}` с `origin`, `return_to` и прежней HMAC-проверкой callback; если штатный iframe появляется, fallback скрывается через CSS. React в dev использует `http://localhost:8000/login?next=/account`, production по-прежнему получает legacy URL из workflow. Оба экрана объясняют: существующему пользователю нужно ещё раз войти через Telegram, затем задать пароль/passkey в «Способах входа». Полностью нерешённый случай остаётся только для человека без доступа к Telegram и без заранее настроенного резервного способа — ему нужен отдельный admin recovery. Проверены фактический DOM старого и React экранов, backend login integration, Ruff, 135 frontend-тестов, typecheck/build. Локальные серверы оставлены запущенными.

### 27. Passkeys исключены по решению владельца

6.12.2026 после ручного тестирования пользователь решил, что passkeys не соответствуют нужному сценарию. Функция полностью удалена до публикации: `webauthn` и его транзитивные зависимости убраны из Docker build, удалены backend routes/database helpers/static JS и React `src/data/passkeys.ts`, WebAuthn API aliases, обе схемы `auth_passkey_*`, кнопки/настройки в старом и React `/account`. Конфиги `passkey_rp_id`/`passkey_origins` больше не нужны. Локальные таблицы в `bot_db` и `test_bot_ci` удалены; production passkeys никогда не разворачивался. Сохранены Telegram с явным fallback, необязательные логин/пароль, Argon2id, одноразовые коды, rate limiting, постоянные отзываемые сессии и same-origin `/api/auth`. Предыдущие разделы 24–25 фиксируют историческую реализацию, не текущее поведение. Проверки: 180 backend-тестов и Ruff, 135 frontend-тестов, typecheck/build, Docker build. Фактический DOM обоих локальных экранов содержит Telegram и пароль без passkey; удалённые endpoints отвечают 404. Локальные frontend-серверы оставлены запущенными.

### 28. Восстановление пароля через подтверждённый email

6.12.2026 по решению пользователя десять секретных кодов полностью заменены email-восстановлением. В `users` добавлены recovery email и время подтверждения, нормализованный адрес уникален и отсутствует в публичных API/views. `auth_email_tokens` хранит только SHA-256-хеши отдельных `email_verify` (1 час) и `password_reset` (30 минут); токены одноразовые, с ограничением повторных запросов и одинаковым ответом для существующего/несуществующего логина. Изменение email требует текущий пароль, если он задан. Сброс меняет Argon2id-хеш, отзывает все сессии и остальные reset-токены, автоматического входа нет. `auth_recovery_codes` и старые UI/API удалены, локальные таблицы в dev/test удалены. Реализовано в старом и React `/account`, включая reset-страницы и same-origin `/api/auth`. SMTP через stdlib поддерживает SSL/STARTTLS/plain и настраивается секцией `email`; production credentials ещё нужно задать при выпуске. Dev использует Mailpit `http://localhost:8025`, `web.public_base_url` исправлен на `http://localhost:8000`. Проверки: 182 backend-теста и Ruff, 135 frontend-тестов, typecheck/build. Реальный Mailpit/SMTP HTTP E2E подтвердил оба письма, верификацию, сброс, отзыв сессий, вход новым паролем и 404/400 при повторном токене. Mailpit, старый web и Vite оставлены запущенными для ручной проверки; production не публиковался.

### 29. Защищённый `mailpit.murrlestia.ru`: подготовка и блокеры

6.12.2026 по запросу пользователя подготовлены `deploy/compose.mailpit.yml` и `deploy/mailpit.murrlestia.ru.conf`: Mailpit UI на loopback `127.0.0.1:8025`, persistent volume, HTTPS, noindex/no-referrer, proxy с upgrade и та же `/etc/nginx/paimon-next.htpasswd` Basic Auth, что next; SMTP 1025 наружу не публикуется. Production backend специально не переключён на Mailpit. Compose config и реальный `nginx -t` в контейнере прошли. После добавления DNS оба resolver и authoritative `ns1.reg.ru` возвращают `mailpit.murrlestia.ru → 87.199.209.239`. Рабочий SSH — `ssh -i ~/.ssh/paimon_github_deploy_ed25519 -o IdentitiesOnly=yes deploy@murrlestia.ru`; `paimon_prod_ed25519` не принимается. Удалённый Mailpit уже запущен в `/home/deploy/mailpit` (`/opt/paimon` для записи недоступен), container healthy, loopback UI 200, только `127.0.0.1:8025` опубликован; основной сайт 200 и next 401 не изменились. Остались Nginx/Certbot и публичные проверки: у deploy нет sudo, root этот ключ пока не принимает. Через временный root-доступ установлены ACME webroot, итоговый Nginx config и сертификат Certbot до 06.03.2027 с автопродлением; root-ключ после настройки удалён и повторный root login отклонён. Production Mailpit доступен на `https://mailpit.murrlestia.ru`, использует общий htpasswd next. Проверены HTTPS 401 без и с неверным паролем, API 401, security headers/noindex/X-Frame-Options, HTTP 301, закрытые внешние порты 1025/8025, container healthy и loopback UI 200; основной сайт 200 и next 401 сохранены. Вход с действительным паролем оставлен пользователю для ручной проверки, секрет не запрашивался и не сохранялся.

### 30. Telegram-onboarding и подключение production Mailpit

6.12.2026 `create_telegram_login_response` проверяет `user_password_credentials`: если пароля нет, вместо исходного target выдаёт `/account/security?setup=1&next=<target>`. На странице показан сценарий «Настройте резервный вход»; POST сохраняет логин/Argon2id-пароль, отзывает остальные сессии и возвращает 303 в разрешённый `/account`, `/admin`, `/wishes` или `/tierlists/mine`. При наличии пароля Telegram сразу ведёт в target. Проверены первый и повторный вход, полный набор — 183 backend-теста, Ruff. Для production Mailpit `deploy/compose.mailpit.yml` подключён к внешней `paimon_default` вместе с `mailpit_default`, aliases `mailpit` и `mailpit-mailpit-1`; container пересоздан с сохранением volume, UI по-прежнему loopback/HTTPS Basic Auth, SMTP наружу закрыт. Реальный `smtplib` из production `paimon-web-1` успешно отправил `Paimon production SMTP check`, письмо найдено в серверном Mailpit. В root-owned `/opt/paimon/config.prod.yml` добавлен блок `email` (`mailpit:1025`, plain, `paimon@murrlestia.ru`), права 0600 сохранены. Новый процесс production web успешно загрузил config без вывода секретов; повторный SMTP тест `Paimon production SMTP configured` найден последним письмом в Mailpit. Проверены healthy container, сети `mailpit_default,paimon_default`, публичные Mailpit/next 401 и main 200, внешние 1025/8025 закрыты. Временный root key снова удалён. Production auth-код ещё не опубликован, текущий сайт продолжает работать на прежнем release; новый backend автоматически использует уже настроенный Mailpit после будущего MR/deploy.

### 31. Финальное восстановление через Telegram-бота, удаление почты и Mailpit

6.12.2026 выбран вариант без email: `auth_telegram_recovery` хранит SHA-256-хеш 15-минутного токена, nullable `user_id` для одинакового ответа неизвестного логина, `verified_tg_id` и отметки подтверждения/расхода. Сайт и React создают deep link `/start restore_<token>`; `handlers/users/recovery.py` и `/restore` подтверждают только совпадающий `from.id`, сообщения в RU/EN через `message/`. Pending/verified status доступен старому сайту и `/api/auth/recovery/status`. Reset проверяет verified token, меняет Argon2id-хеш, отзывает сессии и аннулирует все запросы; автоматического входа нет. Удалены email UI/API, recovery email columns из схемы, `auth_email_tokens`, SMTP config/service, локальные и deploy-конфиги Mailpit. Локальные email-таблицы/columns и контейнер удалены. Проверки: 183 backend-теста, Ruff, Docker bot/web build, 135 frontend-тестов, typecheck/build. Серверный Mailpit полностью удалён после release: контейнер/volume/network через deploy, Nginx config, Certbot certificate и production SMTP-блок через root console; `/home/deploy/mailpit` очищен, production config загружается, root key удалён. DNS A `mailpit.murrlestia.ru` осталось удалить пользователю в REG.RU, поэтому до удаления записи поддомен идёт на default server и не имеет собственного валидного сертификата.

### 32. Релизы `0.7.0` и production deploy

6.12.2026 завершён выпуск устойчивой авторизации. Backend feature MR #81 влит merge `ea082a1`, release MR #82 — `846a41d`; frontend feature PR #52 — `7882b8e`, release PR #53 — `00bd19f`. Все обязательные CI прошли без обхода защиты; backend CI/publish/deploy и frontend CI/deploy успешны. Созданы GitHub Releases `v0.7.0`: https://github.com/annimir/muurrchik_tg_bot/releases/tag/v0.7.0 и https://github.com/lanialove/paimon-next/releases/tag/v0.7.0. Production OpenAPI `0.7.0`, auth API возвращает корректный anonymous response, Telegram recovery виден, bot/web/postgres/redis healthy; next current `/opt/paimon/next/releases/00bd19fc4b2b629e5c3c60c5fd91f2d7c72d1fac`, Basic Auth сохранён. Локальные ветки feature/release удалены, рабочие копии без tracked-изменений. Проверки перед выпуском: 183 backend-теста и Ruff, Docker bot/web, 135 frontend-тестов, typecheck/build. Итоговый пользовательский контур: Telegram или необязательный логин/пароль, persistent sessions, onboarding и recovery через Telegram-бота; email, SMTP, Mailpit и passkeys не используются.

### 33. Список следующих задач

1. **Качество данных:**
   - заменить заглушки изображений на реальные аватары;
   - заполнить `region`, `gender`, `element` и фракции вместо `unknown`;
   - проверить алиасы и альтернативные имена;
   - дополнить дни рождения ZZZ из подтверждённых источников;
   - неизвестные даты HSR оставить пустыми.
2. **Финальная очистка старой модели:**
   - убрать `character.birth_date` и fallback-связывание по имени;
   - выполнить `VALIDATE CONSTRAINT` для `tier_list_entry`;
   - полностью перевести создание и редактирование карточек на `catalog_id`;
   - убрать дублирование свойств в формах администратора.
3. **Авторизация и перенос закрытых разделов:**
   - этапы устойчивой авторизации выполняются в `feature/account-auth-resilience` (раздел 22);
   - после неё продолжить перенос ЛК, молитв, редактора и админки на новый frontend.

Уже выполнено: тирлисты по Genshin/HSR/ZZZ, Redis-кэш календаря, фильтр галереи по игре, единый каталог персонажей, размеры медиа, канонические страницы и публичные тирлисты на новом frontend.

## Как продолжать работу

1. Прочитай новый запрос пользователя и определи, к какому завершённому этапу он относится.
2. Проверь текущую ветку и `git status`; не перезаписывай изменения пользователя.
3. Найди актуальную реализацию в коде, поскольку эта история фиксирует состояние на момент создания skill.
4. Для правок сохраняй прежний стиль: существующие паттерны проекта, без лишних зависимостей и новых тестовых каркасов.
5. После изменений выполни относящиеся к ним стандартные проверки и реальный сценарий. Пересборку Docker, commit и MR делай по запросу пользователя; исторические просьбы не означают автоматическое разрешение на каждую будущую задачу.
