# SportMemo

[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=Onoiro_sportmemo&metric=coverage)](https://sonarcloud.io/project/overview?id=Onoiro_sportmemo)
[![Quality gate status](https://sonarcloud.io/api/project_badges/measure?project=Onoiro_sportmemo&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=Onoiro_sportmemo)
[![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=Onoiro_sportmemo&metric=security_rating)](https://sonarcloud.io/summary/new_code?id=Onoiro_sportmemo)
[![Maintainability Rating](https://sonarcloud.io/api/project_badges/measure?project=Onoiro_sportmemo&metric=sqale_rating)](https://sonarcloud.io/summary/new_code?id=Onoiro_sportmemo)
[![Reliability Rating](https://sonarcloud.io/api/project_badges/measure?project=Onoiro_sportmemo&metric=reliability_rating)](https://sonarcloud.io/summary/new_code?id=Onoiro_sportmemo)

Публичный архив спортивных фотографий. На старте — бейсбол в России: детские, юношеские и
ветеранские команды, личные бумажные архивы игроков, тренеров и болельщиков.

Пользователи оцифровывают свои архивы (бумажные фото, сканы, газетные вырезки) и публикуют их
в общий архив с атрибуцией: кто на фото, команда, событие, год, источник.

- Домен: [sportmemo.ru](https://sportmemo.ru)
- Репозиторий: [github.com/Onoiro/sportmemo](https://github.com/Onoiro/sportmemo)

## Состояние

**Этап 1 (фундамент) завершён:** схема данных, админка с модерацией и слиянием дубликатов,
тесты, CI, инфраструктура разработки.

**Этап 2 (публичный архив) завершён:** каркас UI и тема, списки команд, событий и годов,
галерея с пагинацией, страницы команды, события, человека и фото, метатеги и Open Graph,
карта сайта и Schema.org, поиск, регистрация и вход, профиль, создание команды и события,
комментарии и жалобы, фильтры каталога. Подэтапы 2.1–2.15 закрыты.

**Этап 3 (обработка фото) завершён.** Подэтап 3.1 (фундамент обработки): файл принимается
и превращается в нормализованную версию для показа — разбор EXIF по белому списку без GPS,
нормализация ориентации, поворот, кроп, `display` до 2048 px без метаданных, перцептивный
хеш, команда бэкфилла; превью и `og:image` строятся от `display`, а не от оригинала.
Подэтап 3.2 (загрузка фото пользователем): вошедший загружает снимок, видит его в кабинете
«Мои фото» со статусом «На проверке», а публикует фото модератор. Подэтап 3.3 (Celery-пайплайн
и двухшаговая загрузка): сначала сохраняется файл, потом заполняются данные, а обработка идёт
в фоновой задаче и не задерживает запрос. Подэтап 3.4 (коррекция кадра в браузере): человек
сам обрезает кадр и поворачивает снимок до загрузки, а оригинал остаётся целым — кроп хранится
инструкцией обработки. Подэтап 3.5 (перцептивный хеш и поиск похожих): модератор открывает
фото в админке и видит, что такой снимок уже есть в архиве, — с расстоянием и подписью
«вероятный дубликат» или «похоже»; хеш 256 бит, старые хеши пересчитываются
`uv run python manage.py photos_backfill --rehash`. Подэтап 3.6 (слияние дубликатов):
дубликат сливается в канон, старая ссылка отдаёт 301, а люди на фото, комментарии, жалобы
и просмотры переезжают в канон.

**Этап 4 (модерация в интерфейсе и доверенные авторы) завершён:** мастер-план —
[`moderation-ui.md`](.koda/plans/moderation-ui.md), решения согласованы с владельцем
2026-10-31. Модераторы проекта — ветераны бейсбола, у многих только телефон: очередь
черновиков `/moderation/queue/` и разбор жалоб `/moderation/reports/` работают
в публичном интерфейсе, а админка остаётся площадкой суперадмина для сложных случаев.
Область модератора задаётся видами спорта, доверенный автор публикует своё сразу,
решение принимает сервис `apps/moderation/services.py` и пишет журнал `ModerationAction`.

**Этап 5 (мобильный PWA, юридический контур, эксплуатация) в работе:** мастер-план —
[`mobile-legal-deploy.md`](.koda/plans/mobile-legal-deploy.md), решения согласованы
с владельцем 2026-11-02. Порядок подэтапов — условие, а не удобство: без почты не работает
регистрация (подтверждение адреса обязательно), стейдж репетирует деплой до боевого
сервера, а реальные данные пускаются только после проверенных бэкапов. Этап сдвинут
с номера 4 на номер 5 решением владельца 2026-10-31. Подэтапы 5.0–5.6 закрыты,
следующий — 5.7 (прод).

**Подэтап 5.1 (почта и домен) закрыт:** письма уходят от `SportMemo <info@sportmemo.ru>`
через Yandex Cloud Postbox, входящие приходят в VK WorkSpace, на любое письмо можно
ответить. Заявитель жалобы получает письмо с текстом решения, команда
`manage.py mail_check` проверяет почту одной командой, а решения по жалобам из админки
идут через тот же сервис, что и с сайта.

**Подэтап 5.2 (хранилище) закрыт:** оригиналы лежат в приватном бакете, `display`
и превью — в публичном, кеш переведён на Redis, стратегия превью — `Optimistic`.

**Подэтап 5.3 (стейдж) закрыт:** конфигурация стейджа (`docker-compose.stage.yml`,
nginx-эталон, `make stage-deploy`) готова и закрыта от индексации и от посторонних,
регистрация выключена. Браузерная проверка с телефона нашла шесть дефектов, их закрыл
[`stage-fixes.md`](.koda/plans/stage-fixes.md). Ворота пройдены: стейдж и текущий VPS
годятся для прода.

**Подэтап 5.4 (бэкапы и алерт) закрыт:** `scripts/backup.sh` делает `pg_dump -Fc`,
проверяет дамп через `pg_restore --list`, копирует его и медиа в бакет Cloud.ru,
ротирует копии и шлёт алерт в Telegram при сбое. Восстановление проверяет
`scripts/restore-check.sh` со сверкой счётчиков с живой базой; чек-лист аварии —
[`scripts/restore.md`](scripts/restore.md). Ворота 5.4 пройдены: дамп скачан из бакета
и развёрнут во временную базу, счётчики совпали. Подробности — раздел «Бэкапы».

**Подэтап 5.5 (юридический контур) закрыт:** страницы `/privacy/`, `/terms/`
и `/data-deletion/`, три согласия в форме регистрации со ссылками на тексты,
версии документов сохраняются при регистрации и видны в профиле. Пока
`LEGAL_DRAFT=True`, страницы помечены «черновик», закрыты от индексации,
а регистрация не открывается.

**Подэтап 5.6 (удаление аккаунта) закрыт:** человек удаляет аккаунт сам
на `/accounts/delete/`, данные стираются анонимизацией, фотографии и комментарии
остаются в архиве без указания имени автора, на прежний адрес уходит письмо.
Подробности — раздел «Удаление аккаунта».

**Подэтап 5.7 (прод) готов в коде:** `docker-compose.prod.yml` с лимитами памяти
и своим PostgreSQL без портов, nginx-эталон прода с HSTS и редиректом `www` → 301,
`scripts/deploy-prod.sh` и цель `make deploy`, `collectstatic` в образе и проверка
манифеста в деплое, тесты конфигурации. Раздел «Прод», чек-лист
[`scripts/deploy.md`](scripts/deploy.md); дальше — действия владельца (DNS, бакеты,
`.env`, swap, сертификат) и деплой. Сайт остаётся закрытым (этап A) до утверждения
текстов юристом и подачи уведомления в РКН.

**Этап 6 (дополнение архива сообществом) начат 2026-12-03 и идёт до прода:**
мастер-план — [`community-contribution.md`](.koda/plans/community-contribution.md).
Принцип — асимметрия: дополнить пустое поле опубликованного фото может любой вошедший
сразу, изменить заполненное — автор, модератор или доверенный. Подэтапы 6.1–6.12
закрыты: дополнение пустых полей и люди на фото сообществом, «Помогите опознать»,
уточнения автору и письма обратной связи, лимиты вклада, публичный список людей
`/people/`, правка карточки человека, заявка «это я», портретная рамка, поиск
и сортировка людей. Подэтап P6-17 (поиск и сортировка списка людей) закрыт в 0.68.0.

Версия: 0.68.3; тестов 3382.

## Стек

| Слой | Технология |
|---|---|
| Язык | Python 3.12 (проверяется также на 3.13) |
| Фреймворк | Django 5.2 LTS |
| Шаблоны / UI | Django templates + Bootstrap 5, htmx, Alpine.js |
| БД | PostgreSQL 17 |
| Файлы | S3-совместимое хранилище через `django-storages`: MinIO в разработке, российское S3 в бою |
| Обработка изображений | Pillow + `numpy` (DCT для перцептивного хеша), `pillow-heif` (HEIC) |
| Превью | `django-imagekit` (от `display`) |
| Аудит | `django-simple-history` |
| Аутентификация | `django-allauth` (email + пароль, обязательное подтверждение email) |
| Фоновые задачи | Celery + Redis |
| Пакеты | `uv` |
| Линтер | `ruff` |
| Тесты | `pytest` + `pytest-django` + `factory_boy` |
| Инфраструктура | Docker Compose, Nginx |

### Фронтенд-зависимости

Сторонние библиотеки лежат в репозитории (`static/vendor/`), CDN не используется: архив
должен открываться без интернета и не отдавать данные посетителей наружу. Версии, лицензии
и контрольные суммы — в [`static/vendor/README.md`](static/vendor/README.md).

## Структура

```
sportmemo/
├── config/                  # settings, urls, wsgi/asgi, celery
├── apps/
│   ├── core/                # абстрактные модели, Sport, миксины админки, healthcheck,
│   │                        # публичные выборки (shortcuts.py), представления
│   │                        # (главная, годы, robots.txt, /about/, /rules/, юр. страницы),
│   │                        # конвертер slug (converters.py), тег пагинации, SEO-метатеги
│   │                        # (seo.py), карта сайта (sitemaps.py), микроразметка
│   │                        # (schema.py, templatetags/jsonld.py), подпись автора
│   │                        # (authors.py), почта (emails.py), post_action (auth.py),
│   │                        # NoindexAllMiddleware (middleware.py), хранилища (storage.py)
│   ├── accounts/            # User (email), согласия, роли, формы (в том числе
│   │                        # Bootstrap-миксин), адаптер allauth, анонимизация (services.py),
│   │                        # письма и задачи удаления аккаунта, проверки (checks.py)
│   ├── catalog/             # Team, TeamMembership, Person, PersonName, Event, EventTeam,
│   │                        # представления (списки, страницы команды, события и человека),
│   │                        # фильтры (filters.py), список людей и поиск (person_list.py),
│   │                        # правила карточки (person_rules.py, person_forms.py,
│   │                        # person_teams.py, person_names.py), амплуа (positions.py),
│   │                        # состав по годам (roster.py), главное фото и портретная рамка
│   │                        # (person_hero.py, avatars.py)
│   ├── photos/              # Source, Photo, PhotoPerson, PhotoTeam, разбор EXIF (exif.py),
│   │                        # чистые функции обработки (processing.py), пайплайн
│   │                        # (services.py), Celery-задача и постановка в очередь
│   │                        # (tasks.py), поиск похожих по хешу (similar.py),
│   │                        # команда photos_backfill, представления
│   │                        # (загрузка, правка, дополнение, кабинет, страница фото,
│   │                        # «Помогите опознать», фрагмент галереи), люди и команды на
│   │                        # фото (people.py, teams.py), неполнота (completeness.py),
│   │                        # вклад кабинета (contributions.py, cabinet.py), источник
│   │                        # (source.py), подпись и «поделиться» (caption.py, share.py)
│   ├── search/              # поиск: расширение pg_trgm, сборка текста (indexing.py),
│   │                        # выдача и подсказки (services.py), страница результатов
│   │                        # (views.py), сигналы, команда search_reindex
│   ├── comments/            # Comment (generic FK, ответы), CommentSettings (премодерация),
│   │                        # белый список целей (targets.py), выборка видимых
│   │                        # (services.py), форма и представление добавления,
│   │                        # письмо о комментарии (emails.py, tasks.py)
│   └── moderation/          # Report, ModerationAction, PersonClaim, сервис решений
│                            # (services.py), очередь черновиков (queue.py), жалобы
│                            # (reports.py), люди (people.py), заявки «это я» (claims.py),
│                            # служебная страница аккаунта (users.py), дайджест (digest.py),
│                            # формы и представления очередей
├── templates/               # base.html, партиалы (навигация, пагинация, крошки, метатеги,
│                            # микроразметка, галерея, фильтры), robots.txt, страницы core,
│                            # catalog, photos, search, comments и moderation, страницы
│                            # аккаунта (account/, allauth/), ошибки
├── static/                  # css, js (тема, галерея, лайтбокс, комментарии, обрезка кадра,
│                            # портретная рамка, форма человека), img (hero-сцена, заглушка
│                            # og:image), vendor (Bootstrap, Icons, htmx, Alpine, Cropper.js)
├── locale/                  # переводы (ru, en)
├── tests/                   # conftest, фабрики, тесты по приложениям
├── .agents/skills/          # навыки агентов (semver-checker)
├── .github/workflows/       # CI
└── .koda/                   # планы и backlog проекта
```

## Модель данных

Ключевые решения (подробности — в [плане этапа 1](.koda/plans/foundation-and-data-model.md)):

- **Архитектура мультиспортная, продукт одномспортный.** В схеме есть `Sport`, в UI выбора
  вида спорта нет. Специфика вида спорта — в `attributes` (JSONB), а не в колонках.
- **`Person` ≠ `User`.** Человек на фото — публичная сущность без аккаунта. Пользователь —
  приватный аккаунт, опционально связанный с `Person` («это я»).
- **Оригинал фото не перезаписывается.** Обработанная версия — производная в отдельном поле.
- **Дубликаты сливаются, а не удаляются.** `merged_into` + `merge_into(target)`, операция
  идемпотентна, связи переносятся.
- **Команда отметки на фото.** `PhotoPerson.team` необязательна: пусто значит
  основную команду снимка (`Photo.team`), явное значение — выбранную команду
  из команд снимка. Основная всегда хранится как `NULL`, правило чтения —
  `effective_team` / `effective_team_id`, запись нормализует
  `normalize_person_team()`. В «Карьеру» команду дают только роли игрока
  и тренера (`PHOTO_ROLE_TO_MEMBERSHIP_ROLE`): судья и зритель за команду
  не играли.
- **Несколько команд на фото.** Основная — `Photo.team`, дополнительные — связь
  `PhotoTeam` (`Photo.extra_teams`), не больше четырёх (`MAX_PHOTO_TEAMS`).
  Правила добавления, снятия и смены основной живут в `apps/photos/teams.py`.
- **Происхождение снимка — два поля автора.** `Photo.source_origin` (пять вариантов,
  пустое значение — «не указано») и `Photo.source_note`. Справочник `Source` из
  введённого текста не создаётся никогда; подпись собирает `source_display()`.
- **Уборка из кабинета — не удаление.** Автор ставит `Photo.cabinet_removed_at`,
  а `Photo.deleted_at` — только решение модератора; уборка обратима и публичную
  выдачу не меняет.
- **Портрет карточки человека — отдельная рамка.** `Person.avatar_crop` (квадрат
  в координатах `display` главного фото) и производное `Person.avatar_preview`
  (JPEG 600×600); рамку правит `apps/catalog/avatars.py`, страница
  `/people/<slug>/avatar/`.
- **Владелец карточки — связь «это я» через заявку.** `User.person` ставит
  модератор по заявке `PersonClaim` (статусы `new` / `approved` / `rejected`);
  подтверждение черновика публикует его в той же транзакции.
- **Slug уникален в пределах вида спорта** для `Team`/`Event`; у `Person` — глобально, с
  числовым суффиксом при коллизии.
- **Фамилии несовершеннолетних не публикуются** — управляется `Person.name_visibility`,
  публичный контекст использует `Person.public_name` («Алексей С.» при `first_name_only`).
- **Soft-delete:** объект с `deleted_at` исчезает из публичных выборок (`Model.public`),
  но сохраняет связи и историю.
- **Всё значимое логируется:** `django-simple-history` на содержательных моделях плюс журнал
  решений модератора (`ModerationAction`).

## Запуск

### Локально (без Docker)

Нужны Python 3.12+ и PostgreSQL 17 (или поднимите только БД через Docker).

```bash
uv sync                       # установить зависимости
cp .env.example .env          # настроить окружение
make migrate                  # применить миграции (создаст вид спорта «Бейсбол»)
make superuser                # создать администратора
make run                      # сервер разработки на http://localhost:8000
```

- Сайт: http://localhost:8000
- Админка: http://localhost:8000/admin/
- Проверка работоспособности: http://localhost:8000/healthz/ → `{"app": "ok", "db": "ok"}`

### Docker Compose

```bash
cp .env.example .env
make up                       # db, redis, minio, web, worker
make ps                       # статус сервисов
make logs                     # логи
```

Консоль MinIO: http://localhost:9001 (`minioadmin` / `minioadmin` в dev).

> **Внимание.** MinIO закрыл публичную раздачу образов (сентябрь 2026), поэтому в
> `docker-compose.yml` используется переупаковка `elestio/minio` с зафиксированным digest.
> Для локальной разработки этого достаточно. **Для боевого сервера выбрано российское
> S3-хранилище** (решение владельца 2026-10-31, риск R-1 в [бэклоге](.koda/backlog.md)):
> конкретный провайдер выбирается на подэтапе деплоя. Код на `django-storages` менять
> не придётся — только настройки `AWS_*` в окружении.

## Хранилище

Файлы проекта живут в двух хранилищах. Правило «что где лежит» задаёт модель
(`storage=originals_storage` у поля), а не представление: второе место, выбирающее
бакет, разошлось бы с первым.

| Что | Алиас | Доступ | Почему |
|---|---|---|---|
| `Photo.original` | `originals` | приватный, ссылка подписана на час | оригинал хранит EXIF, отдаётся только пайплайну обработки |
| `Photo.processed` | `originals` | приватный | производная оригинала, публично не нужна |
| `Photo.display` | `default` | публичное чтение | источник превью, EXIF в нём уже вырезан |
| `Photo.thumbnail`, `Photo.preview` | `default` | публичное чтение | стабильный адрес для `og:image` и кеша браузера |
| `Team.logo` | `default` | публичное чтение | публичная картинка |

**Два бакета, а не папки.** Политика S3 задаётся на бакет, а не на префикс: префикс
с запретом пришлось бы описывать условием на ключ, и ошибка в условии открыла бы
оригиналы. Два бакета — две независимые политики, и приватность видна в консоли
провайдера одним взглядом.

Подпись ссылки задаётся `OPTIONS` алиаса: `default` — `querystring_auth=False`,
`originals` — `querystring_auth=True`, `querystring_expire=3600`. Глобальной
`AWS_QUERYSTRING_AUTH` больше нет: перепутанное значение сделало бы превью
подписанными (и вернуло бы дефект `og:image`), а оригиналы публичными.

**Бакеты в MinIO** (для проверки в Docker, консоль `mc`):

```bash
mc alias set local http://localhost:9000 minioadmin minioadmin
mc mb local/sportmemo local/sportmemo-private
mc anonymous set download local/sportmemo
```

Приватный бакет анонимного чтения не получает: `mc anonymous set download` для него
не выполняется.

**Для боя** (Yandex Object Storage, при деплое 5.7): публичный бакет получает
`bucket policy` на чтение (`GetObject` для всех), приватный — без анонимного доступа
вовсе. Имена переменных — `S3_BUCKET` и `S3_PRIVATE_BUCKET`.

**В dev приватности нет.** При `USE_S3=False` оба алиаса смотрят в `MEDIA_ROOT`,
оригинал лежит в `media/photos/original/` и отдаётся dev-сервером по прямой ссылке.
Защита оригинала — только политика бакета в бою; dev-режим защитой не считать.

**Оригинал не попадает ни в разметку, ни в `og:image`, ни в JSON-LD.** Публичные
версии (`thumbnail`, `preview`) строятся от `display`, а не от `original`; фото
без `display` показывает заглушку.

**Превью строятся при сохранении `display`** (стратегия `Optimistic`), а не
HEAD-запросом в S3 на каждом показе. Обратная сторона: потерянный файл превью сам
не восстановится — страница покажет битую картинку. Пересобирает
`uv run python manage.py photos_previews` (`make photos-previews`): по умолчанию
только отсутствующие, `--all` — все, `--dry-run` и `--limit N` — как у
`photos_backfill`. Запускать после ручной чистки `media/CACHE` или если в архиве
появились битые превью.

## Стейдж

Стейдж — репетиция деплоя на сервере, который не жалко, до того как трогать боевой.
На нём проверяется то, что нельзя проверить локально: сборка образа на чужой машине,
`collectstatic` при `DEBUG=False`, память и диск рядом с чужими проектами, загрузка
фото до превью.

| Что | Значение |
|---|---|
| Адрес | `https://stage.sportmemo.ru` |
| Сервер | `taskman-stage` (89.125.130.69, Нидерланды), общий с TaskMan stage, Lex stage и radio_andrews |
| Каталог | `~/sportmemo` на сервере |
| Проект compose | `sportmemo-stage` (контейнеры `sportmemo-stage-web-1` и т. д.) |
| Порт приложения | `127.0.0.1:8005` — только loopback, снаружи открывает nginx |
| Файл compose | `docker-compose.stage.yml`, самодостаточный (без `-f docker-compose.yml`) |
| Конфигурация nginx | `docker/nginx/sportmemo-stage.conf` — эталон; на сервере копия в `/etc/nginx/conf.d/` |

Файл compose не наследует dev-файл: override не умеет убрать сервис `minio`, а на
стейдже его нет (`USE_S3=False`) и он стоил бы ~100 МБ памяти. **При изменении
сервисов правьте оба файла** — `docker-compose.yml` и `docker-compose.stage.yml`.

### Basic auth

Сайт закрыт паролем целиком: стейдж стоит в интернете, и без пароля там за минуты
зарегистрировались бы посторонние со своими настоящими email — это ПДн на зарубежном
сервере. Логин `sportmemo`, файл паролей — `/etc/nginx/.htpasswd_sportmemo_stage`
на сервере. В репозиторий пароль не попадает никогда.

Сменить пароль (на сервере, `sudo` нужен):

```bash
read -rs NEW_PASS
printf 'sportmemo:%s\n' "$(openssl passwd -apr1 "$NEW_PASS")" \
  | sudo tee /etc/nginx/.htpasswd_sportmemo_stage >/dev/null
sudo nginx -t && sudo systemctl reload nginx
```

`htpasswd` на сервере нет, `openssl passwd -apr1` даёт тот же формат, который
понимает nginx.

### Сертификат: порядок из трёх шагов

Полный конфиг стейджа ссылается на сертификат, которого при первом деплое ещё нет.
Nginx читает `ssl_certificate` **во время проверки конфигурации**, поэтому
`nginx -t` падает:

```
nginx: [emerg] cannot load certificate
"/etc/letsencrypt/live/stage.sportmemo.ru/fullchain.pem":
BIO_new_file() failed (SSL: ... No such file or directory)
```

Пока конфиг на диске невалиден, `reload` и перезагрузка сервера **уронят все
сайты на нём**, хотя работающий процесс продолжает отвечать старой конфигурацией.
Поэтому порядок такой:

**1. Bootstrap-конфиг, только HTTP.**

```bash
sudo cp ~/sportmemo/docker/nginx/sportmemo-stage-bootstrap.conf \
         /etc/nginx/conf.d/stage.sportmemo.ru.conf
sudo nginx -t && sudo systemctl reload nginx
```

**2. Сертификат через `--webroot`.**

```bash
sudo certbot certonly --webroot -w /home/abo/sportmemo \
     -d stage.sportmemo.ru --non-interactive --agree-tos -m info@sportmemo.ru
sudo ls /etc/letsencrypt/live/stage.sportmemo.ru/
```

`--webroot`, а не `--nginx`: плагин nginx правит конфигурацию сам и завёл бы
второй `server` с тем же `server_name`, который потом конфликтовал бы с эталоном
из репозитория. Webroot только кладёт файл проверки в каталог.

**3. Полный конфиг с TLS.**

```bash
sudo cp ~/sportmemo/docker/nginx/sportmemo-stage.conf \
         /etc/nginx/conf.d/stage.sportmemo.ru.conf
sudo nginx -t && sudo systemctl reload nginx
```

Проверка: `curl -sI http://stage.sportmemo.ru` → `301` на `https://`.

Обновление сертификата дальше идёт само: пакет `certbot` ставит таймер
`certbot.timer`, и `certonly`-сертификаты он продлевает без правки конфигурации.

### Деплой

С рабочей машины: `make stage-deploy` — он заходит по ssh, переключает сервер
на `master`, делает `git fetch && git pull --ff-only` и запускает
`scripts/deploy-stage.sh`. Ветка задана явно: сервер один раз остался на
`feature/backups`, и `git pull` в текущей ветке подтягивал старый код. Скрипт
сам проверяет, что ветка — `master`, и падает на любой другой.

Скрипт выполняет шаги в обязательном порядке:

1. чистит кеш сборки, если свободного места меньше `DEPLOY_MIN_FREE_MB`
   (по умолчанию 3000 МБ): сборка занимает столько же, сколько образ, плюс кеш
   тех же слоёв, и упереться в диск посреди шага хуже, чем не начать его;
2. `docker compose -f docker-compose.stage.yml build` — образ собирается на сервере;
3. поднимает `db` и `redis`, ждёт healthcheck;
4. `migrate --noinput` — отдельным контейнером (`run --rm`), чтобы миграции не шли
   из двух воркеров gunicorn одновременно;
5. `collectstatic --noinput` — **обязательный шаг**, см. ниже;
6. правит домен сайта (`Site.objects.update`) на `stage.sportmemo.ru`: data-миграция
   ставит боевой домен, и без этой правки `canonical`, `og:url` и ссылки в письмах
   вели бы на прод;
7. `chmod -R o+rX staticfiles media` — nginx работает от `www-data` и читает файлы
   с хоста, а контейнер создаёт их от `appuser`. Права ставятся **до** запуска
   `web`: иначе между `up -d` и `chmod` nginx отдаёт 403 на CSS и JS;
8. поднимает `web` и `worker`;
9. ждёт ответа `/healthz/` на `127.0.0.1:8005` (до 30 секунд): «контейнер запущен»
   не значит «сайт работает», а healthcheck проверяет и БД. Запрос идёт с
   `Host: stage.sportmemo.ru` (`STAGE_HOST`), иначе `ALLOWED_HOSTS` отвечает 400.
   Нет ответа — деплой падает с кодом 1 и печатает хвост логов `web`;
10. удаляет висячий прошлый образ, печатает `df -h` и `docker compose ps`.

Кеш сборки удаляется на выходе всегда (`trap ... EXIT`), в том числе при падении
сборки. Без этого неудачная сборка оставляла 1.6 ГБ кеша, и каждая следующая
попытка начиналась в худшем положении — деплой падал по кругу.

### Почему в деплое нет `docker system prune -f`

На стейдже он бесполезен и опасен. `docker system df` после сборки показывает
`Build Cache 1.228GB, RECLAIMABLE 0B`: кеш помечен используемым, и `prune -f` его
не отдаёт (проверено, `Total: 0B`) — отдаёт только `builder prune -af`. Основной
потребитель места — tagged-образы, а `system prune` без `-a` их не трогает; с `-a`
он снесёт образы и остановленные контейнеры **соседних проектов** (TaskMan, Lex,
radio_andrews, tinyproxy на том же демоне). Поэтому в скрипте стоят две узкие
команды: `docker builder prune -af` (кеш, а не данные) и `docker image prune -f`
(только untagged-образы, которые не может запустить никто).

`image prune -a` на этом сервере уже один раз удалил `lex-lex:latest` у соседа:
образ был без контейнера, но нужен для следующего запуска. Повторять нельзя.

Код внутрь контейнера не монтируется: в образе лежит то, что задеплоено, и правка
файла на хосте не меняет работающий сайт. Изменения — только через `git pull` и деплой.

### Логи и статус стейджа

На сервере нужны цели с префиксом `stage-`, а не `make ps` и `make logs`:

```bash
make stage-ps       # статус контейнеров
make stage-logs     # логи (слежение, Ctrl+C для выхода)
make stage-shell    # Django shell внутри web
make stage-restart  # перезапустить web и worker
```

`make ps` и `make logs` относятся к локальной разработке: они вызывают
`docker compose` без `-f`, compose берёт `docker-compose.yml` и ищет проект
с именем каталога (`sportmemo`). Контейнеры стейджа принадлежат другому проекту
(`sportmemo-stage`, задан полем `name:` в `docker-compose.stage.yml`), поэтому
эти цели на сервере печатают пустую таблицу — это не сбой, а другой проект.

### Сжатие статики в nginx

`gzip_static` в конфиге сайта **обязателен**. `whitenoise` при `collectstatic`
кладёт рядом с каждым CSS и JS готовый `.gz` (вся статика 4.06 МБ против 1.05 МБ
в сжатом виде, 284 файла), но без директивы nginx отдаёт несжатый файл:
`bootstrap.min.css` уходил 232 066 Б вместо 30 813 Б. На мобильном канале это
разница в секунды, а не в миллисекунды: браузерная проверка с телефона показала
6.6 с на главную и «зависание» в Firefox.

`gzip_types` в системном `/etc/nginx/nginx.conf` закомментирован, поэтому типы
заданы в конфиге сайта — эталон из репозитория должен работать на чистой машине:

```nginx
gzip on;
gzip_vary on;
gzip_static on;
gzip_types text/css application/javascript application/json image/svg+xml;
```

Проверка (файл полным именем, а не через переменную: запрос каталога отдаёт 403):

```bash
curl -s -o /dev/null -D - -u sportmemo:$STAGE_PASS -H 'Accept-Encoding: gzip' \
  "https://stage.sportmemo.ru/static/vendor/bootstrap/css/bootstrap.min.<hash>.css" \
  | grep -iE 'content-encoding|content-length'
# ожидание: content-encoding: gzip, content-length: 30813
```

`http2` в `listen 443 ssl http2;` указан явно. Раньше протокол работал
«по наследству» от соседнего сайта на том же порту, и убрать соседний значило
молча потерять HTTP/2.

### `collectstatic` при `DEBUG=False`
`CompressedManifestStaticFilesStorage` отдаёт статику по адресам с отпечатком
содержимого (`sportmemo.<hash>.css`), а список «файл → адрес» создаёт `collectstatic`.
Без манифеста шаблон не может построить адрес CSS, и страница отвечает 500:

```
ValueError: Missing staticfiles manifest entry for 'css/sportmemo.css'
```

На стейдже манифест закрыт шагом скрипта деплоя, на проде — ещё и `RUN collectstatic`
в `Dockerfile` плюс проверкой `staticfiles/staticfiles.json` в `deploy-prod.sh`
(дефект `P5-14` закрыт в 5.7).

### Регистрация закрыта

Регистрация выключена через `AccountAdapter.is_open_for_signup`
(`apps/accounts/adapters.py`), значение берётся из `SIGNUP_OPEN` (`SPORTMEMO_SIGNUP_OPEN`).
Настройки `ACCOUNT_ALLOW_REGISTRATION`, которую называл мастер-план, **в allauth 65
нет**: если её написать, Django не упадёт, но и ничего не выключит. Закрытая
регистрация отдаёт страницу «Регистрация закрыта» (`templates/account/signup_closed.html`),
а ссылка «Зарегистрироваться» со страницы входа исчезает. Сброс пароля при этом
работает: он нужен и без регистрации.

### Noindex

При `NOINDEX_ALL=True` (`SPORTMEMO_NOINDEX_ALL`) работают два независимых механизма:

- middleware `NoindexAllMiddleware` (`apps/core/middleware.py`) ставит
  `X-Robots-Tag: noindex, nofollow` на **все** ответы приложения, включая статику
  и `/healthz/`;
- `robots.txt` отдаёт только `User-agent: *` и `Disallow: /`, без `Sitemap:` — карта
  стейджа поисковику не нужна.

Одна точка на все ответы выбрана вместо флага в каждом представлении: их больше
двадцати, и новое представление забыло бы флаг.

### Хранилище и приватность

`USE_S3=False`: оригиналы и производные лежат в локальном `media/`, который раздаёт
nginx по `/media/`. **Приватности оригиналов на стейдже нет** — она держится на
политике приватного бакета в бою, а здесь защита только basic auth и отсутствие
реальных данных. Так же, как в dev, этот режим защитой не считать.

### Только синтетические данные

На стейдже **никогда** не появляются реальные email, имена и фото из личного архива:
сервер в Нидерландах, а реальные ПДн россиян там нарушают 152-ФЗ. Архив создаётся
`seed_demo` — он прогоняет фото через настоящий `process_photo()`, поэтому проверяет
и пайплайн, а не только рендеринг:

```bash
docker compose -f docker-compose.stage.yml run --rm web python manage.py seed_demo
```

Демо-креды `demo@example.com` / `demo-password-12345` публично известны. За basic auth
это приемлемо: без пароля на сайт не войти, а данные синтетические.

### Почта

Почта на стейдже настоящая: при `DEBUG=False` выбирается SMTP-бэкенд Postbox, и письма
уходят с боевого домена. Источник писем — только ручной `mail_check` и тестовая жалоба:
регистрация закрыта, пользователей нет. Проверка `dmarc=pass` — открытый пункт 5.1:

```bash
docker compose -f docker-compose.stage.yml run --rm web \
  python manage.py mail_check <личный_адрес>
```

### Проверка после деплоя

| Что | Ожидание |
|---|---|
| `curl -sI http://stage.sportmemo.ru` | `301` на `https://` |
| `curl -sI https://stage.sportmemo.ru` | `401` (basic auth) |
| `curl -sI -u sportmemo:$STAGE_PASS https://stage.sportmemo.ru` | `200` и `X-Robots-Tag: noindex, nofollow` |
| `…/robots.txt` | `Disallow: /`, без `Sitemap:` |
| `…/healthz/` | `{"app": "ok", "db": "ok"}` |
| `…/accounts/signup/` | «Регистрация закрыта» |
| `/static/css/sportmemo.<hash>.css` | `200`, `text/css` |

## Прод

Прод живёт на том же сервере, что TaskMan, Lex и radio_andrews: на одном nginx
шесть сайтов и один системный PostgreSQL. Любая ошибка в нашем конфиге или
перерасход памяти может уронить соседей, поэтому всё, что касается сервера,
идёт осторожно: `nginx -t` до `reload`, лимиты памяти на каждый контейнер,
swap 2 ГБ, порт только на loopback.

| Что | Значение |
|---|---|
| Адрес | `https://sportmemo.ru` (`www.sportmemo.ru` → 301 на канон) |
| Сервер | `taskman-prod` (45.155.204.194, Cloud.ru), 2 vCPU, 3.9 ГБ RAM, общий с соседями |
| Каталог | `~/sportmemo` на сервере |
| Проект compose | `sportmemo` (контейнеры `sportmemo-web-1` и т. д.) |
| Порт приложения | `127.0.0.1:8005` — только loopback, снаружи открывает nginx |
| Файл compose | `docker-compose.prod.yml`, самодостаточный (без `-f docker-compose.yml`) |
| Конфигурация nginx | `docker/nginx/sportmemo.conf` — эталон; на сервере копия в `/etc/nginx/conf.d/sportmemo.ru.conf` |
| Чек-лист деплоя | [`scripts/deploy.md`](scripts/deploy.md) |

Как и на стейдже, прод-файл compose не наследует dev-файл: override не умеет
убрать `minio`, а на проде медиа живёт в S3. **При изменении сервисов правьте
три файла** — `docker-compose.yml`, `docker-compose.stage.yml` и
`docker-compose.prod.yml`.

Отличия прода от стейджа:

- `USE_S3=True`: публичный бакет для превью, приватный для оригиналов, MinIO нет;
- нет basic auth — сайт закрыт от индексации (`NOINDEX_ALL=True`) и от
  посторонних закрытой регистрацией, а не паролем на весь сайт;
- `db` и `redis` портов не публикуют, свой `postgres:17-alpine` в томе compose;
- `web` — `gunicorn -w 2 --max-requests 500`, `worker` — `--concurrency=1`
  и `--max-tasks-per-child=50`: Pillow течёт на больших снимках, и воркер
  перезапускается после пятидесяти задач;
- `mem_limit` у всех четырёх сервисов (`db` 256m, `redis` 96m, `web` 384m,
  `worker` 512m) и логи с ротацией `10m × 3`;
- swap 2 ГБ: без него при пике Pillow OOM-киллер выбирает самый крупный
  процесс на сервере, и им может оказаться соседний проект.

### DNS-записи

| Хост | Тип | Значение |
|---|---|---|
| корень зоны (в R01 поле пустое) | A | `45.155.204.194` |
| `www` | A | `45.155.204.194` |

`MX`, `TXT` (SPF, DMARC, DKIM) не трогаются: почта работает до деплоя и после
него. Проверка: `dig +short A sportmemo.ru @8.8.8.8` и то же для `www`.

### nginx и сертификат: порядок из трёх шагов

Полный конфиг ссылается на сертификат, которого при первом деплое ещё нет, и
`nginx -t` падает на `BIO_new_file() failed`. Невалидный конфиг на диске уронит
все шесть сайтов при следующей перезагрузке, поэтому порядок такой же, как на
стейдже:

```bash
# 1. Bootstrap: только HTTP и acme-challenge
sudo cp ~/sportmemo/docker/nginx/sportmemo-bootstrap.conf \
         /etc/nginx/conf.d/sportmemo.ru.conf
sudo nginx -t && sudo systemctl reload nginx

# 2. Сертификат на два имени через --webroot, не --nginx
sudo certbot certonly --webroot -w /home/abo/sportmemo \
     -d sportmemo.ru -d www.sportmemo.ru \
     --non-interactive --agree-tos -m info@sportmemo.ru

# 3. Полный конфиг с TLS
sudo cp ~/sportmemo/docker/nginx/sportmemo.conf \
         /etc/nginx/conf.d/sportmemo.ru.conf
sudo nginx -t && sudo systemctl reload nginx
```

`restart` nginx не используется: `reload` не рвёт соединения соседей. HSTS
короткий (`max-age=86400`), без `includeSubDomains` (стейдж живёт на другом
сервере) и без `preload`: при ошибке браузеры забудут заголовок через день.
Заголовок в nginx, а не в Django: статику отдаёт nginx, и `SecurityMiddleware`
до неё не доходит. Поэтому `check --deploy` на проде даёт ровно два
предупреждения — `security.W004` (HSTS) и `security.W008` (SSL-редирект), и
оба закрыты nginx-эталоном. Ошибка (например, `accounts.E001` — регистрация
открыта при черновике) останавливает деплой.

### Деплой

С рабочей машины: `make deploy` — заходит по ssh, переключает сервер на
`master`, делает `git fetch && git pull --ff-only` и запускает
`scripts/deploy-prod.sh`. Скрипт проверяет ветку `master`, чистит кеш сборки
(`docker builder prune -af` в `trap ... EXIT`) и место на диске, собирает
образ, поднимает `db` и `redis`, выполняет `migrate`, `check --deploy`,
`collectstatic`, проверяет `staticfiles/staticfiles.json`, ставит права
`o+rX` на статику, поднимает `web` и `worker`, ждёт `/healthz/` с
`Host: sportmemo.ru` и в конце печатает `df -h`, `free -h` и статус
контейнеров.

`collectstatic` выполняется дважды и намеренно: в `Dockerfile` (образ
самодостаточен) и в деплое — в смонтированный `./staticfiles`, откуда статику
читает nginx на хосте. Пустой манифест останавливает деплой до запуска `web`.

Домен `Site` на проде не правится: data-миграция ставит `sportmemo.ru`, это и
нужно. `media/` не создаётся и не монтируется: медиа в S3.

`docker system prune -a` на общем сервере запрещён — он сносит образы и
остановленные контейнеры соседей (на стейдже так пропал `lex-lex:latest`).
В скрипте стоят две узкие команды: `docker builder prune -af` и
`docker image prune -f`.

### Проверка после деплоя

| Что | Ожидание |
|---|---|
| `curl -sI https://sportmemo.ru` | `200`, `Strict-Transport-Security: max-age=86400` |
| `curl -sI https://www.sportmemo.ru` | `301` на `https://sportmemo.ru` |
| `curl -sI https://sportmemo.ru` (этап A) | `X-Robots-Tag: noindex, nofollow` |
| `curl -s https://sportmemo.ru/healthz/` | `{"app": "ok", "db": "ok"}` |
| `curl -s https://sportmemo.ru/robots.txt` (этап A) | `Disallow: /`, без `Sitemap:` |
| `/accounts/signup/` (этап A) | «Регистрация закрыта» |
| `/static/css/sportmemo.<hash>.css` с `Accept-Encoding: gzip` | `200`, `text/css`, `content-encoding: gzip` |
| `check --deploy` | без ошибок; W004 и W008 — норма |
| `Site` и `pg_trgm` | `sportmemo.ru`; строка `pg_trgm` в `pg_extension` |
| демо-данные | таблицы команд, событий и фото пусты до первой загрузки |
| `mail_check <адрес>` | письмо пришло, `spf=pass`, `dkim=pass`, `dmarc=pass` |
| загрузка снимка | `processed`; `display` открывается без подписи, оригинал — только подписанной ссылкой |
| поиск и страница фото | снимок находится, лайтбокс показывает `display` |

Демо-архив `seed_demo` на прод не переносится и не запускается: на проде
только настоящие данные владельца. Тестовый снимок после проверки скрывается
в админке, файлы удаляются из обоих бакетов.

### Бэкапы на проде

Медиа на проде в S3, поэтому бэкап идёт веткой `S3 → S3`: `rclone copy` из
`yandex:<S3_PRIVATE_BUCKET>` в `cloudru:sportmemo-backup/originals/` и из
`yandex:<S3_BUCKET>` в `cloudru:sportmemo-backup/public/`, дамп БД — в `db/`.
Для этого в `rclone.conf` два remote: `cloudru` (приёмник) и `yandex`
(источник медиа). `BACKUP_COMPOSE_FILE=docker-compose.prod.yml`,
`RCLONE_BIN=/home/abo/.local/bin/rclone`, `TELEGRAM_PROXY` — tinyproxy на
стейдже, потому что с прода Telegram закрыт ТСПУ. `BACKUP_ALLOW_RESTORE_CHECK`
на проде **не задаётся**: временную базу создавать и удалять можно только на
стейдже.

Первый прогон проверяется вручную: `./scripts/backup.sh --dry-run` показывает
два `rclone copy` и путь дампа, `./scripts/backup.sh` завершается `OK`, а в
Cloud.ru появляются `db/`, `originals/` и `public/`.

### Таймеры и cron

- `sportmemo-backup.timer` — ежедневно 03:30 UTC, `Persistent=true`;
- `sportmemo-digest.timer` — ежедневно 06:00 UTC (09:00 МСК);
- `/etc/cron.d/sportmemo-reports` — раз в сутки `reports_escalate` через
  `docker compose -f docker-compose.prod.yml exec -T web`, лог в
  `backups/reports-escalate.log`.

Для дайджеста и эскалации на хосте нужен `uv` в `~/.local/bin` (ставится без
sudo, затем `uv sync --frozen` в каталоге репозитория) и `rclone` там же.

### Два состояния прода

| | Этап A: закрытый деплой | Этап B: открытие сайта |
|---|---|---|
| `NOINDEX_ALL` | `True` — поисковики сайт не видят | `False` — robots и sitemap открыты |
| `SIGNUP_OPEN` | `False` — регистрация закрыта | `True` — регистрация открыта |
| `LEGAL_DRAFT` | `True` — баннер «черновик» | `False` — документы действующие |

Пока не утверждены тексты юристом и не подано уведомление в РКН, сайт остаётся
закрытым (этап A): согласие под документом с пометкой «черновик» не является
информированным, а первая реальная обработка ПДн требует уведомления.
Открытие — правка `.env` и `make prod-restart` (`up -d web worker`), а не
`restart`: `restart` не перечитывает `.env`. Проверка после открытия:
`robots.txt` содержит `Sitemap:`, заголовка `X-Robots-Tag: noindex` нет, на
`/privacy/` нет слова «черновик», тестовая регистрация проходит с письмом.

### Го́тчи

- **`Host` в проверке `/healthz/`.** `ALLOWED_HOSTS` содержит только домен,
  и запрос на `127.0.0.1` без `Host: sportmemo.ru` получает 400.
- **Порт 8005 мог занять сосед.** Проверять `sudo ss -tlnp | grep ':8005'`
  до деплоя; занят — взять следующий и поправить compose и nginx.
- **Имена бакетов S3 глобально уникальны.** Занято `sportmemo` — взять
  свободные и поменять `S3_BUCKET`, `S3_PRIVATE_BUCKET` в `.env` и имена
  в `rclone.conf`; код от имён не зависит.
- **Пароль БД без спецсимволов.** `POSTGRES_PASSWORD` генерируется
  `openssl rand -hex 16`: `@`, `/`, `#` сломали бы `DATABASE_URL`.
- **Каталог `staticfiles/` создаётся до первого деплоя.** Отсутствующий
  bind-mount Docker создаст от `root`, и `appuser` не смог бы писать туда
  `collectstatic`.
- **Права на статику ставятся до запуска `web`.** Между `up -d` и `chmod`
  nginx отдавал бы 403 на CSS и JS.
- **`check --deploy` до запуска `web`.** `accounts.E001` останавливает деплой
  до переключения сайта, а не после.
- **Ворота по соседям** после деплоя: `curl -sI` на `taskman.tech`, `lextr.ru`
  и `andrews.2-way.ru`, `free -h` (used < 3.0Gi), `df -h /` (свободно > 5Gi).
  Сосед не отвечает или память в красной зоне — `down` наши контейнеры.
- **Откат** — `docker compose -f docker-compose.prod.yml down` (порт
  освобождён, соседи не затронуты); сломанный nginx-конфиг —
  `sudo rm /etc/nginx/conf.d/sportmemo.ru.conf` и `nginx -t && reload`.

## Бэкапы

Потеря сервера не должна означать потерю архива, а о сбое бэкапа владелец узнаёт
сам, а не через полгода. Бэкап делает `scripts/backup.sh`, ставит его таймер
systemd, проверяет восстановление `scripts/restore-check.sh`. Чек-лист на случай
настоящей аварии — [`scripts/restore.md`](scripts/restore.md).

### Схема

| Что | Куда | Почему так |
|---|---|---|
| Дамп БД (`pg_dump -Fc`) | локально в `backups/` (7 последних) + бакет Cloud.ru, префикс `db/` | локальная копия — для быстрого доступа, бакет — для потери сервера |
| Медиа на стейдже (`USE_S3=False`) | локальный `./media` → бакет Cloud.ru, префикс `media/` | на стейдже S3 нет, проверяется путь «диск → бакет» |
| Медиа на проде (`USE_S3=True`) | бакет Yandex `originals` → `originals/`, бакет Yandex `default` → `public/` | оригиналы невозвратимы, производные пересчитываются |

**Второй провайдер обязателен.** Медиа на проде лежит в Yandex Object Storage,
бэкап уходит в Cloud.ru. Копия у того же провайдера не защищает ни от его сбоя,
ни от блокировки аккаунта — а именно это и есть самый вероятный сценарий потери.

**Чего нет.** Третьей копии в Telegram: это ПДн за границей и трафик через
зарубежный прокси. Шифрования дампов `gpg`: ключ пришлось бы хранить вне сервера,
иначе бэкап не восстановить, — вернуться, когда появятся реальные ПДн и отдельное
место для ключа. Бэкапа Redis: там кеш и брокер, уникальных данных нет.

**Ворота.** «Бэкап есть» и «восстановление проверено» — разные вещи. Реальные
данные на прод не пускаются, пока восстановление не проверено на стейдже.

### Переменные

Все значения живут только в `.env` на сервере и в git не попадают; имена
и объяснения — в `.env.example`. Скрипт читает **окружение первым**, файл
`.env` — запасной источник: разовый запуск и `Environment=` в юните systemd
перекрывают файл.

| Переменная | Откуда значение |
|---|---|
| `TELEGRAM_BOT_TOKEN` | `@BotFather` → `/newbot`, свой бот только для SportMemo |
| `TELEGRAM_CHAT_ID` | `https://api.telegram.org/bot<TOKEN>/getUpdates`, у группы id отрицательный |
| `TELEGRAM_PROXY` | только для прода: `http://89.125.130.69:8888` — tinyproxy на стейдже, с прода Telegram блокируется ТСПУ. На стейдже не задаётся: Telegram доступен напрямую, а tinyproxy пускает только прод-IP |
| `BACKUP_COMPOSE_FILE` | `docker-compose.stage.yml` на стейдже, `docker-compose.prod.yml` на проде |
| `BACKUP_RCLONE_REMOTE` | `cloudru` — имя remote из `~/.config/rclone/rclone.conf` |
| `BACKUP_BUCKET` | `sportmemo-backup` |
| `BACKUP_KEEP_LOCAL` | сколько дампов держать локально, по умолчанию `7` |
| `BACKUP_RETENTION_DAYS` | срок жизни дампа в бакете, по умолчанию `30` |
| `BACKUP_MIN_FREE_MB` | порог свободного места до старта дампа, по умолчанию `1024` |
| `BACKUP_ALLOW_RESTORE_CHECK` | `1` — **только на стейдже**: разрешает создать и удалить временную БД |
| `RCLONE_BIN` | путь к `rclone`, если его нет в `PATH` (например `~/.local/bin/rclone`) |

Токен бота и `Key Secret` Cloud.ru в план, README и сообщения коммитов не пишутся
никогда — только имена переменных.

### Cloud.ru: бакет и ключ

Порядок именно такой: сначала проект и роль, потом бакет, потом ключ. Ключ без
роли даёт `AccessDenied` и выглядит как неверный ключ.

1. **Войти** в личный кабинет `cloud.ru`.
2. **Выбрать проект** в выпадающем списке сверху и перейти на платформу
   **Evolution**.
3. **Проверить роль.** Учётной записи нужна роль не ниже **Пользователь проекта**
   / **Пользователь сервиса**. Роль ниже (`Пользователь`) с Object Storage
   не работает — запросить у администратора аккаунта.
4. **Открыть** **Хранение данных → Object Storage**. Если сервиса нет в списке —
   он не подключён, писать в поддержку.
5. **Создать бакет:** кнопка **Создать бакет** справа сверху.
   - Название: `sportmemo-backup`.
   - Класс хранения по умолчанию: **Стандартный**. COLD и ICE дешевле, но
     восстановление требует платного «разогрева» — для бэкапа это неправильный
     компромисс.
6. **Убедиться, что бакет приватный.** В дампе ПДн, в медиа — лица людей.
   Политику публичного чтения не задавать. **Версионирование не включать:**
   `rclone delete --min-age` создаёт delete-marker, старые версии остаются
   и занимают место — ротация перестаёт освобождать бакет.
7. **Записать `tenant_id`:** **Хранение данных → Object Storage → Параметры
   работы с API**. Он входит в Access Key, без него подключение не собрать.
8. **Создать ключ доступа.** Лучше через **сервисный аккаунт**, а не персональный
   ключ: у ключа сервисного аккаунта своя жизнь, его отзыв не трогает личный
   аккаунт человека.
9. **Сохранить `Key ID` и `Key Secret`.** `Key Secret` показывается один раз,
   второй раз его не восстановить — только выпустить новый ключ.
10. **Назначить роли сервисному аккаунту:** **Пользователи → сервисные аккаунты
    → (свой) → Изменить права**, блок **Evolution Object Storage → Роли
    на бакеты**, две строки на `sportmemo-backup`:
    - `s3e.editor` — запись (`PutObject`, `DeleteObject`);
    - `s3e.viewer` — чтение (`ListObjects`, `GetObject`).

    Нужны **обе**: `s3e.editor` не содержит чтения, и с одной этой ролью
    `restore-check.sh --from-bucket` не скачает дамп. Роль на весь тенант
    не выдавать: ключ на сервере не должен видеть чужие бакеты.
11. **Проверить права конкретным бакетом, а не по аккаунту:**

```bash
rclone lsd cloudru:sportmemo-backup
echo ok | rclone rcat cloudru:sportmemo-backup/_check.txt
rclone cat cloudru:sportmemo-backup/_check.txt   # печатает ok
rclone delete cloudru:sportmemo-backup/_check.txt
```

`rclone lsd cloudru:` для проверки **не годится**: это `ListBuckets` уровня
тенанта, и с ролью на один бакет он даёт 403 при полностью верной настройке.

**Диагностика 403:** `AccessDenied` — ключ верный, прав нет; `InvalidAccessKeyId`
или `SignatureDoesNotMatch` — проблема в самом ключе (`tenant_id`, `Key Secret`,
перевыпуск).

### Telegram: бот и чат

1. `@BotFather` → `/newbot` → имя и username (username кончается на `bot`).
2. Токен вида `123456789:AA...` — это `TELEGRAM_BOT_TOKEN`.
3. Создать **отдельный чат** для SportMemo. Личные «Избранное» не годятся: туда
   падают алерты соседних проектов, и сигнал перестаёт быть заметным. Для группы
   бот должен быть участником, для канала — админом.
4. Написать в чат сообщение (в группе — упомянуть бота), открыть
   `https://api.telegram.org/bot<TOKEN>/getUpdates` и взять `chat.id`.
5. Проверить отправку, иначе алерт молча не дойдёт. Со стейджа Telegram
   доступен напрямую; с прода — только через tinyproxy, иначе ТСПУ рвёт запрос:

```bash
# на стейдже
curl -sS --max-time 15 \
  "https://api.telegram.org/bot<TOKEN>/sendMessage" \
  -d chat_id=<CHAT_ID> -d text="SportMemo: проверка алерта"

# на проде
curl -sS --max-time 15 --proxy http://89.125.130.69:8888 \
  "https://api.telegram.org/bot<TOKEN>/sendMessage" \
  -d chat_id=<CHAT_ID> -d text="SportMemo: проверка алерта"
```

`TELEGRAM_PROXY` задаётся **только на проде**: tinyproxy разрешает один прод-IP,
и со стейджа тот же запрос получит `403` от прокси, а не от Telegram. Готча
найдена на воротах 5.4: на стейдже алерт «не доставлен» при живом боте.

### Установка `rclone` без sudo

На стейдже sudo требует пароль, а на проде его незачем давать ради распаковки
архива. Один бинарник в домашний каталог:

```bash
cd /tmp
curl -O https://downloads.rclone.org/rclone-current-linux-amd64.zip
unzip -o rclone-current-linux-amd64.zip
mkdir -p ~/.local/bin
cp rclone-*-linux-amd64/rclone ~/.local/bin/
chmod +x ~/.local/bin/rclone
~/.local/bin/rclone version
```

`~/.local/bin` попадает в `PATH` только в интерактивном шелле, неинтерактивная
ssh-сессия его не видит. Поэтому путь задаётся явно: `RCLONE_BIN` в `.env`
и `PATH` в юните systemd.

### Конфиг `rclone`

`~/.config/rclone/rclone.conf`, права `600`. Remote `cloudru` — приёмник бэкапа;
remote `yandex` нужен только на проде как источник медиа.

```ini
[cloudru]
type = s3
provider = Other
access_key_id = <tenant_id>:<key_id>
secret_access_key = <key_secret>
region = ru-central-1
endpoint = https://s3.cloud.ru
force_path_style = true
v2_auth = false

[yandex]
type = s3
provider = Yandex
access_key_id = <key_id сервисного аккаунта storage.editor>
secret_access_key = <secret того же ключа>
endpoint = https://storage.yandexcloud.net
region = ru-central1
```

Remote `yandex` нужен только на проде: на стейдже медиа лежит на диске.
Ветка бэкапа `S3 → S3` в `backup.sh` проверяется ручным прогоном на проде
(`./scripts/backup.sh --dry-run`, затем `./scripts/backup.sh`): в плане
`media` должно быть два `rclone copy` — из `yandex` в `cloudru`, в
`originals/` и `public/`.

### Таймер

`systemctl --user` не годится: бэкап должен идти и без входа человека на сервер.
Поэтому системный юнит с `User=abo`:

```bash
sudo cp scripts/systemd/sportmemo-backup.service /etc/systemd/system/
sudo cp scripts/systemd/sportmemo-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sportmemo-backup.timer
systemctl list-timers sportmemo-backup.timer
```

`list-timers` показывает `NEXT` (когда сработает в следующий раз) и `LAST` (когда
сработал). Пустой `NEXT` — таймер не включён. Юнит идёт в 03:30 с разбросом
до 10 минут и `Persistent=true`: пропущенный из-за выключенного сервера запуск
догоняется после загрузки.

Прогнать один раз руками и посмотреть журнал:

```bash
sudo systemctl start sportmemo-backup.service
journalctl -u sportmemo-backup -n 30 --no-pager
rclone lsf cloudru:sportmemo-backup/db/
```

### Команды

```bash
make backup                    # бэкап вручную
make backup BACKUP_DRY=1       # только показать план команд
make restore-check             # последний локальный дамп → временная БД
make restore-check ARGS=--from-bucket   # скачать последний из бакета и проверить
```

`restore-check` работает только при `BACKUP_ALLOW_RESTORE_CHECK=1`, то есть
на стейдже. Он создаёт базу `<имя>_restore_check`, разворачивает в неё дамп,
сверяет счётчики с живой базой и удаляет временную базу в любом исходе.

### Го́тчи

- **`.env` нельзя исполнять через `source`.** Строка
  `DEFAULT_FROM_EMAIL=SportMemo <info@sportmemo.ru>` — это редирект ввода
  для bash: остаток файла молча теряется. Скрипт читает нужные ключи построчно.
- **`copy`, а не `sync`.** `rclone sync` удаляет в приёмнике то, чего нет
  в источнике. Фото, пропавшее из `media/` из-за сбоя или ручной чистки, `sync`
  уничтожил бы и в единственной копии. Бэкап только дополняется; старые дампы
  в бакете удаляет отдельный `rclone delete --min-age`.
- **`--min-age` считает от даты объекта, а не от имени файла.** Имя
  `sportmemo_<ГГГГММДД_ЧЧММСС>.dump` нужно человеку, порядок задаёт провайдер.
- **Место на диске проверяется до дампа.** `BACKUP_MIN_FREE_MB` (1024) — порог:
  меньше — алерт и выход, дамп не начинается. На стейдже диск маленький, и дамп,
  забивший диск, сломал бы сайт.
- **Первый прогон долгий.** `rclone copy` поднимает весь архив медиа; следующие
  прогоны копируют только новое (сверка по размеру и времени, `--checksum`
  у медиа). Таймаут юнита — час.
- **Дамп и медиа не согласованы по времени.** Согласованный снимок потребовал бы
  остановки загрузки. Фото, загруженное между дампом и копированием, даёт
  файл-сироту (не мешает) или ссылку на отсутствующий файл (покажет заглушка).
- **`pg_restore` внутри контейнера требует `-U`.** `docker compose exec` запускает
  команду от `root`, и без `-U "$POSTGRES_USER"` libpq берёт роль `root`, которой
  в контейнере нет. Ошибка при этом выглядит как поломка дампа:
  `connection to server … failed: role "root" does not exist`. Найдено на воротах
  5.4, когда проверка восстановления упала на исправном дампе.
- **Алерт отправляет скрипт, а не приложение.** Алерт нужен именно тогда, когда
  приложение сломано: нет БД, нет диска, упал контейнер. Текст — только «бэкап
  не выполнен» и имя шага: канал чужой, путей и имён файлов в нём быть не должно.
  Токен передаётся через конфиг в stdin, а не аргументом — иначе он попадёт в `ps`.

## Эскалация уточнений

Уточнение сведений от вошедшего человека уходит автору объекта, а не модератору:
автор правит данные в знакомой форме за минуту. Если за неделю он не ответил,
жалоба возвращается в очередь — при открытии `/moderation/reports/` или командой:

```bash
uv run python manage.py reports_escalate
```

Ленивая эскалация закрывает обычный случай, но если страницу разбора никто
не открывает, уточнение осталось бы у автора навсегда. Расписание — cron или
systemd-таймер, рядом с бэкапом:

```cron
# /etc/cron.d/sportmemo-reports: раз в сутки, утром после бэкапа
30 4 * * * abo cd /home/abo/sportmemo && docker compose -f docker-compose.prod.yml exec -T web python manage.py reports_escalate >> /home/abo/sportmemo/backups/reports-escalate.log 2>&1
```

`-f docker-compose.prod.yml` обязателен: без него compose берёт
`docker-compose.yml` и ищет проект по имени каталога, а контейнеры прода
принадлежат проекту `sportmemo` с другим набором сервисов. Лог лежит в
`backups/`, потому что cron работает от `abo` и писать в `/var/log` не может.

Команда идемпотентна: второй запуск в тот же день ничего не находит
и печатает `Уточнений передано модераторам: 0`.

## Дайджест модераторов

О новых командах, событиях и повторной отправке фото мгновенных писем нет:
раз в день модератор получает одно письмо со сводкой — что нового за сутки,
что ждёт дольше суток и какие открыты жалобы. Жалобы при этом остаются
мгновенными: нарушение прав и приватность не могут ждать суток.

Дайджест — напоминание поверх страниц, а не второй список: строки берутся
из тех же функций, что и `/moderation/queue/`, `/moderation/people/`
и `/moderation/reports/`, поэтому письмо и интерфейс не расходятся.
Свой объект и чужая область модератора в письмо не попадают, а пустой
дайджест не отправляется вовсе.

Проверить без отправки и отправить одному человеку:

```bash
uv run python manage.py moderation_digest --dry-run
uv run python manage.py moderation_digest --user moderator@example.com
```

Расписание даёт systemd-таймер: 06:00 UTC — это 09:00 МСК. Сервис и таймер
лежат в репозитории рядом с бэкапом:

```bash
sudo cp scripts/systemd/sportmemo-digest.service /etc/systemd/system/
sudo cp scripts/systemd/sportmemo-digest.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sportmemo-digest.timer
systemctl list-timers sportmemo-digest.timer
```

`Persistent=true` догоняет пропущенный запуск после ребута. Прогнать один раз
руками и посмотреть журнал:

```bash
sudo systemctl start sportmemo-digest.service
journalctl -u sportmemo-digest.service -n 50
```

Сбой почты на одном получателе не мешает остальным: команда идёт по списку
до конца, пишет итог в stdout и завершается ненулевым кодом, если хоть одно
письмо не ушло. Так сбой виден в `systemctl status`, а не только в логе.

## Юридический контур

Три документа открыты анонимно, по прямой ссылке и из формы регистрации. Тексты —
черновик, написанный по формулировкам владельца; утверждает их юрист. Пока
утверждения нет, страницы помечены баннером «черновик» и закрыты от индексации.

| Адрес | Что внутри |
|---|---|
| `/privacy/` | Политика конфиденциальности: какие данные обрабатываются, зачем, сроки, права человека, cookie, несовершеннолетние. Раздел `#consent` — согласие на обработку персональных данных |
| `/terms/` | Пользовательское соглашение: регистрация, права на загруженные фото (лицензия), запрещённый контент, модерация, удаление аккаунта |
| `/data-deletion/` | Что удаляется вместе с аккаунтом, что остаётся в архиве и как потребовать удаления письмом |

**Согласия.** Подписи трёх чекбоксов в форме регистрации — ссылки на документы,
открываются в новой вкладке, чтобы заполненная форма не потерялась. Согласие
на обработку ПДн ведёт на `/privacy/#consent`: отдельной страницы у него нет,
иначе цели и состав данных разошлись бы в двух документах.

**Версии.** При регистрации сохраняются все три принятые версии
(`terms_accepted_version`, `privacy_accepted_version`, `consent_pd_version`).
Профиль показывает дату, принятую версию и ссылку на текст; если принятая версия
не равна текущей, рядом стоит строка «Документ обновлён, ознакомьтесь». Повторное
согласие пока не спрашивается — задача `P5-20` в бэклоге.

**Черновик.** Флаг `LEGAL_DRAFT` (по умолчанию `True`) включает баннер и `noindex`
на трёх страницах и убирает их из карты сайта. Ссылки работают и в черновике:
человек читает документ до того, как даёт согласие. Регистрация при этом закрыта
проверкой `manage.py check --deploy` (`accounts.E001`): согласие под
неутверждённым документом не является информированным.

### Переменные окружения

```dotenv
LEGAL_OPERATOR_NAME=<ФИО оператора>
LEGAL_DRAFT=True
PRIVACY_POLICY_VERSION=<дата утверждения>
TERMS_VERSION=<дата утверждения>
CONSENT_PD_VERSION=<дата утверждения>
```

Значения живут только в `.env` на сервере. `CONTACT_EMAIL` уже есть и служит
контактом оператора: второго адреса на ту же роль не заводим. ИНН и домашний
адрес на сайте не публикуются — для физического лица достаточно ФИО и email.

### Процесс: черновик → юрист → публикация

1. `LEGAL_DRAFT=True` в `.env` — документы с баннером, вне индекса, регистрация
   закрыта (на стейдже она и так закрыта, `SIGNUP_OPEN=False`).
2. Владелец отдаёт тексты юристу и правит шаблоны по замечаниям.
3. Дата утверждения выставляется в `PRIVACY_POLICY_VERSION`, `TERMS_VERSION`
   и `CONSENT_PD_VERSION` — это номер редакции документа.
4. `LEGAL_DRAFT=False` — баннер и `noindex` исчезают, адреса появляются в карте
   сайта, `check --deploy` перестаёт ругаться.
5. После подачи уведомления в РКН открывается регистрация на проде (`5.7`).

**Правка текста поднимает версию.** Версия — это дата утверждения, а не счётчик:
новый текст без нового согласия означает, что человек согласился на другое.
Шаблоны документов написаны обычным русским текстом без `{% trans %}`: машинный
перевод создал бы второй документ с другим смыслом. При английской локали над
документом стоит строка, что юридически действителен русский текст.

### Уведомление в РКН: что понадобится

- **Оператор:** ФИО, адрес (в уведомлении, не на сайте), `info@sportmemo.ru`.
- **Цели:** доступ к архиву; публикация фотографий и подписей; модерация;
  обратная связь и разбор жалоб; защита сервиса.
- **Правовые основания:** согласие субъекта; пользовательское соглашение;
  законные обязанности оператора; для архива снимков третьих лиц — п. 8 ч. 1
  ст. 6 152-ФЗ (обработка в целях научной, литературной или иной творческой
  деятельности при условии ненанесения вреда правам субъектов).
- **Категории данных:** email; имя или псевдоним; изображение; IP-адрес; cookie;
  сведения о действиях в сервисе.
- **Категории субъектов:** зарегистрированные пользователи; люди на фотографиях;
  заявители жалоб, включая анонимных (без email).
- **Способ обработки:** автоматизированная обработка с передачей по сети
  Интернет. Не «смешанный»: бумажных картотек проект не ведёт.
- **Лица, которым поручена обработка:** хостинг-провайдер, S3-хранилище,
  почтовые сервисы.
- **Трансграничная передача:** отсутствует — хранение и обработка идут
  с использованием баз данных на территории Российской Федерации (прод
  в России; на стейдже только синтетические данные, реальных ПДн там нет).
- **Дата начала обработки:** дата запуска беты на проде.

Форма подаётся через портал РКН, для физического лица — бесплатно.

### Связка с удалением аккаунта и 5.7

`/data-deletion/` ведёт на `/accounts/delete/` (подэтап 5.6, `P5-12`): человек
с доступом к аккаунту удаляет его сам, без переписки, и комментарии после этого
подписаны «Удалённый пользователь» (`P5-19`). Путь через письмо остался для тех,
у кого доступа нет: владелец проверяет личность и анонимизирует аккаунт действием
админки. В 5.7 чек-лист деплоя требует `LEGAL_DRAFT=False` и открытую
регистрацию только вместе с поданным уведомлением РКН.

## Публичный интерфейс

Публичный UI этапа 2: общий layout, навигация, тема оформления, главная страница, списки
команд, событий и годов, галерея фотографий со страницей фото, страницы команды, события
и человека, поиск по архиву.

| URL | Что это |
|---|---|
| `/` | Главная: hero-сцена, поиск, табло (команды, фото, люди, годы), последние 24 фото с пагинацией, «Вы недавно смотрели» |
| `/teams/` | Список команд: город, год основания, число фото. Фильтры `?city=`, `?decade=`, сортировка `?sort=name\|photos`. Пагинация по 24 |
| `/teams/<slug>/` | Страница команды: эмблема, факты, описание, атрибуты, фото, события, состав с фильтром по годам (`?year=1994`) |
| `/teams/new/` | Создание команды (только вошедшим): черновик, публикует модератор |
| `/teams/mine/` | «Мои команды»: свои команды со статусами и ссылкой на правку |
| `/teams/<slug>/edit/` | Правка своей команды; чужому пользователю — 404 |
| `/events/` | Список событий: фильтры `?year=`, `?type=`, `?city=`, сортировка `?sort=new\|old`. По умолчанию от новых к старым, события без года — в конце. Пагинация по 20 |
| `/events/new/` | Создание события (только вошедшим): черновик, публикует модератор |
| `/events/mine/` | «Мои события»: свои события со статусами и ссылкой на правку |
| `/events/<slug>/edit/` | Правка своего события (автор и модератор) |
| `/events/<slug>/` | Страница события: тип, даты, место, описание, атрибуты, команды-участники, фото |
| `/people/` | Список людей: поиск `?q=`, фильтры по команде, событию и году, сортировка (7 вариантов), пагинация по 24 |
| `/people/new/` | Создание человека без фото (только вошедшим): политика видимости как на фото |
| `/people/<slug>/` | Страница человека: главное фото, публичное имя, годы жизни, биография, «Карьера», «Фотографии», «Также известен как», комментарии, заявка «Это я» |
| `/people/<slug>/edit/` | Единая правка и дополнение карточки человека (автор, модератор, владелец, доверенный, вкладчик — по правам) |
| `/people/<slug>/contribute/` | Старый адрес дополнения — 302 на `/edit/` с сохранением query |
| `/people/<slug>/avatar/` | Портретная рамка: полоса миниатюр видимых снимков и Cropper.js; выбор главного фото |
| `/people/<slug>/claim/` | Заявка «Это я»: GET — объяснение и форма, POST — отправка на модерацию |
| `/years/` | Годы архива с числом фото; без пагинации |
| `/years/<год>/` | Фотографии одного года и события года: 24 фото на страницу и постраничная навигация; год без видимых фото — 404 |
| `/photos/<pk>/` | Страница фото: лайтбокс, метаданные, источник, команды, люди, просмотры, действия снимка |
| `/photos/upload/` | Загрузка фото (только вошедшим), первый шаг: файл, превью, коррекция кадра. Черновик, публикует модератор |
| `/photos/<pk>/edit/` | Второй шаг загрузки и правка данных фото: подпись, год, команда, событие, источник; блоки людей и команд. Автор и модератор; остальным 404 |
| `/photos/<pk>/contribute/` | Дополнение пустых полей опубликованного фото (любой вошедший), люди и команды |
| `/photos/identify/` | «Помогите опознать»: опубликованные неполные фото с фильтром по команде |
| `/photos/<pk>/resubmit/` | Повторная отправка отклонённого обработанного фото на проверку (только POST, автор) |
| `/photos/<pk>/people/add/`, `/photos/<pk>/people/new/`, `/photos/<pk>/people/<link>/remove/`, `/photos/<pk>/people/<link>/edit/` | Люди на фото: добавить существующего, создать нового, снять отметку, править роль и позицию |
| `/photos/<pk>/teams/add/`, `/photos/<pk>/teams/<link>/remove/`, `/photos/<pk>/teams/<link>/primary/` | Дополнительные команды на фото (до 4), снятие и смена основной |
| `/photos/mine/` | «Мои фото»: свои загрузки со статусами, включая удалённые, и вкладки `?tab=all\|published\|review\|unpublished\|removed` |
| `/photos/<pk>/remove/` | Убрать своё фото из списка кабинета (только POST, только автор): обратимо, архив не меняется |
| `/photos/<pk>/restore/` | Вернуть фото в список кабинета (только POST, только автор) |
| `/rules/` | Правила сервиса: что публикуем, чего не публикуем, как пожаловаться |
| `/about/` | «О проекте»: кто и зачем, как помочь, кнопка поддержки при заданном `DONATE_URL` |
| `/privacy/` | Политика конфиденциальности и раздел `#consent` — согласие на обработку ПДн |
| `/terms/` | Пользовательское соглашение: права на фото и правила сервиса |
| `/data-deletion/` | Удаление данных: что удаляется, что остаётся, как потребовать |
| `/search/` | Поиск по архиву: группы «Команды», «События», «Люди», «Фотографии» и подсказки при опечатке |
| `/comments/add/` | Добавление комментария или ответа (только вошедшим, POST) |
| `/reports/add/` | Жалоба на ошибку в данных: доступна анонимно |
| `/moderation/queue/` | Очередь черновиков модератора: свои виды спорта, старые сверху, порция 12 |
| `/moderation/queue/<kind>/<pk>/` | Решение по одному черновику (только POST): опубликовать или отклонить с причиной |
| `/moderation/people/` | Очередь черновиков людей (общая для всех модераторов), порция 12 |
| `/moderation/people/<pk>/` | Решение по человеку (только POST): публикация с выбором видимости имени или отклонение |
| `/moderation/claims/` | Очередь заявок «Это я»: открытые, старые сверху, порция 12 |
| `/moderation/claims/<pk>/` | Решение по заявке (только POST): подтвердить или отклонить с причиной |
| `/moderation/users/<pk>/` | Служебная страница аккаунта для модератора; POST `/trust/` меняет статус доверенного автора |
| `/moderation/reports/` | Разбор жалоб: открытые, свежие сверху, порция 20 |
| `/moderation/reports/<pk>/` | Решение по одной жалобе (только POST): взять в работу, решена, отклонена |
| `/accounts/login/` | Вход по email и паролю |
| `/accounts/profile/` | Профиль: имя, согласия и ссылки на смену пароля и адреса почты |
| `/accounts/signup/` | Регистрация: email, имя, пароль и три обязательных согласия |
| `/accounts/password/reset/` | Запрос ссылки для сброса пароля |
| `/accounts/password/change/` | Смена пароля вошедшему |
| `/accounts/delete/` | Удаление аккаунта: подтверждение паролем и чекбоксом, анонимизация |
| `/accounts/confirm-email/<key>/` | Подтверждение адреса из письма |
| `/accounts/logout/` | Выход (обычная ссылка, без формы подтверждения) |
| `/i18n/setlang/` | Переключение языка (POST из шапки, cookie языка) |
| `/admin/` | Админка |
| `/healthz/` | Проверка работоспособности |

**Тема.** Светлая сепия по умолчанию и тёмный вариант. Переключатель — в навигации, выбор
хранится в `localStorage`, при первом визите берётся системная схема. Инлайн-скрипт в `<head>`
ставит тему до отрисовки, поэтому при загрузке нет мигания. Третья тема — «Бейсбол»
(`theme-baseball`): отдельная ось на `<html>` и переключатель «Style: archive / baseball»
в меню. Верхний блок главной — «сцена» с фоновым фото стадиона (день и ночь) в бейсболе
и старинным кадром с трибуны в сепии; плотность и анимация табло общие для обеих тем.

**Язык.** Переключатель в шапке — POST на `set_language` со скрытым `next`; языковых
префиксов в адресах нет, названия языков не переводятся. В dev cookie языка имеет
префикс проекта (`sportmemo_language`).

**Лайтбокс.** На странице фото — нативный `<dialog>`: колесо, pinch, перетаскивание,
двойной клик, клавиши и кнопки; зум идёт к точке курсора, а ссылка вокруг фото ведёт
на `display`, поэтому без JavaScript снимок открывается файлом в новой вкладке.

**Публичные выборки.** Наружу отдаётся только опубликованное и не удалённое:
`Model.public.published()`.

Общие точки входа в это правило — `apps/core/shortcuts.py`:

- `visible_photos()` — видимые фото (цепочка `public.published()`);
- `archive_stats()` — счётчики архива: команды, фото, люди, годы (подписи склоняются
  через `ngettext`). Список `/years/` считает годы тем же способом, иначе числа
  на главной и в списке разошлись бы;
- `paginate(request, queryset, per_page)` — единая пагинация; нечисловой или выходящий
  за границы номер страницы отдаёт первую/последнюю, а не ошибку;
- `get_visible_or_404(model, *, request=None, **lookup)` — объект из `public` или 404.
  Неопубликованный объект показывается только автору (`created_by` / `uploaded_by`)
  и модератору: остальным — 404, чтобы черновик не утекал по прямой ссылке. Удалённые
  и слитые объекты не видит никто. Хелпер принимает модель параметром и не импортирует
  модели приложений, поэтому циклов между `core` и `catalog`/`photos` не возникает.

Черновики, скрытые, отклонённые, удалённые и слитые объекты не попадают ни в один список.

**Права на фото не проверяются сервером.** Отдельных полей заявленных прав и выбора лицензии
нет: ответственность за контент несёт автор, это записано в Пользовательском соглашении
(«Упрощённый UGC», решение 2.1 этапа 3). Поле `Photo.rights_confirmed` осталось историческим
флагом для админки и на видимость не влияет: опубликованное фото показывается независимо
от него. Претензия правообладателя и жалоба «это я» идут через механизм жалоб
(`COPYRIGHT` и `PRIVACY`). Метод `SoftDeleteQuerySet.visible()` удалён: после этого решения
он не фильтровал ничего, а пустая обёртка соврала бы читателю.

**Галерея.** Сетка фото собрана из одного компонента
(`templates/photos/partials/grid.html`): обёртка сетки и цикл карточек. Он используется
на главной, на странице года, команды, события и человека, а также на «Помогите опознать».
Страницы листаются по 24 фото через `{% pagination page_obj %}`: номер страницы живёт
в адресе (`?page=2`), ссылку можно сохранить и переслать, кнопка «назад» работает
ожидаемо, а высота страницы не скачет. htmx-подгрузки «показать ещё» больше нет.

Размер порции (24) и порядок карточек общие для всех страниц с галереей
(`PHOTO_PAGE_SIZE`, `PHOTO_ORDERING` в `apps/core/shortcuts.py`): разойдутся — вторая
страница начнёт пропускать или повторять фото.

**Фильтры каталога.** Списки команд и событий отбирают по query-параметрам: ссылку можно
сохранить и переслать, JavaScript не нужен. Состояние живёт только в адресе, в `session`
ничего не пишется.

| Список | Параметры | Сортировка |
|---|---|---|
| `/teams/` | `city` — город, `decade` — десятилетие основания (начало: `1980`) | `sort=name` (по умолчанию), `sort=photos` |
| `/events/` | `year` — год, `type` — тип события, `city` — город | `sort=new` (по умолчанию), `sort=old` |

Логика живёт в `apps/catalog/filters.py`, а не в шаблонах и не в представлениях: справочники
вариантов, разбор параметров и адрес `canonical` собираются в одном месте. Шаблон получает
готовую панель (`FilterPanel` с полями `SelectField`) и только выводит её — ни одного
сравнения с `request.GET` в разметке.

- **Справочники считаются по всей публичной выборке**, а не по отфильтрованной: иначе после
  выбора десятилетия из списка городов исчезли бы города, в которых в этом десятилетии команд
  нет, и снять фильтр было бы нечем. Варианты берутся только из опубликованных объектов.
- **Невалидное значение считается неприменённым фильтром.** Опечатка в ссылке (`?year=abc`)
  не должна выглядеть как «ничего не найдено». То же правило, что у фильтра состава команды.
- **Города склеиваются по регистру и пробелам**: «Москва» и «москва» — один вариант,
  подписью служит самое частое написание. Отбор идёт через `city__iexact`, поэтому
  `?city=москва` находит «Москва», а в `canonical` попадает написание из базы.
- **Сортировка не считается фильтром**: «Сбросить фильтры» сохраняет выбранный порядок
  выдачи, а пустое состояние определяется только отбором.
- **`canonical` собирается по нормализованным параметрам** (`page_meta(..., canonical_query=)`):
  мусорные параметры и номер страницы в него не попадают, иначе одна выдача получила бы
  бесконечное число «разных» адресов. Страницы пагинации по-прежнему закрыты `noindex`.
- **Два пустых состояния**: «В архиве пока нет команд» (архив пуст) и «По выбранным условиям
  ничего не найдено» с кнопкой сброса (фильтры активны). Смешать их значит соврать
  пользователю о причине пустоты.
- `django-filter` не подключаем: объём — пять селектов и две сортировки, своя функция проще
  и не тянет зависимость.

**Страница фото.** `/photos/<pk>/` открывается анонимно, если фото опубликовано.
Черновик видит только автор (`uploaded_by`) и модератор — отсев делает
`get_visible_or_404`. Ссылки на команду и событие появляются,
только если те опубликованы: неопубликованные названия выводятся текстом. В блоке «Люди
на фото» имя человека — ссылка на его страницу, если человек опубликован; имя черновика
выводится текстом. Счётчик просмотров растёт при каждом открытии атомарным
`update(views_count=F("views_count") + 1)` — без `save()`, поэтому записи в истории
`django-simple-history` не создаются.

**Команда отметки на многокомандном снимке.** Если у фото основная команда и
дополнительные, у каждого отмеченного человека есть своя команда (`PhotoPerson.team`):
по умолчанию основная команда снимка, другую выбирают при отметке и правке. В «Карьеру»
со снимков и в подтверждение команды идут только игрок и тренер — судья, зритель
и фотограф за команду не играли. Фильтр списка людей по команде смотрит на команду
отметки, а не на все команды снимка.

**Страницы команды и события.** Две «страницы-визитки», на которые ведут ссылки из списков,
галереи и мессенджеров.

- `/teams/<slug>/`: эмблема, название, город, год основания, вид спорта, описание,
  атрибуты, «Фотографии команды» (галерея с пагинацией), «События команды» и состав
  с фильтром по годам.
- `/events/<slug>/`: тип события бейджем, название, подпись дат, место, вид спорта,
  описание, «Итоги» (атрибуты), «Команды-участники» с результатами и «Фотографии события».

**Состав команды по годам.** Архив наполняется по чужим альбомам и газетным вырезкам,
поэтому состав за конкретный год заведомо неполный: известны один-два человека из пятнадцати.
Отдельной страницы «состав года» поэтому нет — она читалась бы как полный список. Вместо неё
на странице команды работает фильтр `?year=1994`: форма GET, состояние живёт в URL, работает
без JavaScript.

- Режим «все годы» — превью до 12 человек (`TEAM_ROSTER_PREVIEW`) и общее число известных
  людей; выбранный год показывается целиком, иначе фильтр был бы бессмыслен.
- Список годов — только те, в которые известен хотя бы один человек: пустой год выглядел бы
  обещанием данных, которых нет.
- Незакрытый период (`year_from` есть, `year_to` пуст) заканчивается последним годом,
  известным по команде (максимум по её членствам и событиям). Иначе человек «размазался» бы
  на все годы до сегодняшнего.
- Один `year_to` без `year_from` даёт единственный год: утверждать, что человек играл раньше,
  нельзя.
- Люди без годов видны в режиме «все годы» с подписью «год не указан» и не добавляют годов
  в фильтр.
- Формулировки не обещают полноты: «Люди в команде, 1994 год» и подпись «В архиве указаны
  не все, кто играл». Отдельная страница с группировкой по годам — идея I-8 в бэклоге:
  вернуться, когда составов наберётся достаточно.
- Логика периодов живёт в `apps/catalog/roster.py` и проверяется unit-тестами без запросов
  к базе; подпись годов (`TeamMembership.years_label`) — в модели, общая со страницей
  человека.

**Список людей.** `/people/` — поиск по имени и фамилии (`?q=`), фильтры по команде,
событию и году, один селект сортировки (`surname_asc` по умолчанию, `surname_desc`,
`birth_asc`, `birth_desc`, `photos_desc`, `photos_asc`, `recent`; старые значения `name`
и `photos` — алиасы и в URL не пишутся). Скрытые имена всегда в конце списка, пустой
`birth_year` — в конце при любой сортировке. Карточка показывает число видимых фото
(`photos_total`, «Пока нет снимков» при нуле) и инициалы вместо пустого квадрата: буква
имени и первая буква фамилии из публичного имени, тон из шести приглушённых оттенков
детерминированно по `pk`. Поиск идёт через `search_vector` и `build_search_query()`, как
общий поиск: регистр, «е/ё», порядок слов, частичные слова. При непустом `q` страница
получает `noindex, follow` и не выводит `canonical` (`page_meta(..., include_canonical=False)`),
а пустой экран предлагает сброс фильтров и ссылку на общий `/search/?q=…`. Мобильный
фильтр-бар показывает поиск и сортировку всегда, а команду, событие и год прячет
в `<details>` «Фильтры (N)»; на десктопе поля раскрыты CSS-правилом.

**Страница человека.** `/people/<slug>/` — главное фото, публичное имя, годы жизни,
биография, атрибуты, «Карьера», «Фотографии» и «Также известен как». Если видимых фото нет,
страница предлагает загрузить снимок в архив. В шапке — метка владельца карточки
(«Карточку ведёт сам человек» для читателя, «Это я — подтверждено модератором» для
владельца), действия «Редактировать» и «Дополнить сведения», блок «Чего не хватает»,
комментарии и обе ссылки обратной связи; на свободной карточке — ссылка «Это я» на
страницу подтверждения `/people/<slug>/claim/`.

- **Приватность имени.** Заголовок, `<title>`, крошки и блок вариантов имён строятся только
  из `public_name`: `display_name` (в нём лежит полная фамилия) в разметку не попадает.
  При `first_name_only` выводится имя и первая буква фамилии («Алексей С.»), при
  `hidden` — нейтральная подпись «Имя не указано». Страница `hidden`-человека при этом открывается: иначе фотографии и команды
  потеряли бы связь с человеком.
- **Варианты имён** (`PersonName`: прозвище, фамилия при рождении) показываются только
  при `name_visibility = full` и скрываются в представлении, а не в шаблоне: прозвище
  раскрыло бы скрытую фамилию.
- **Главное фото** — `Person.avatar`, если он видим (`Photo.is_public`); иначе первое
  видимое фото с одиночной отметкой человека, затем первое видимое (`person_hero.py`).
  Витрина режет из `display` квадрат по рамке `Person.avatar_crop` в производное
  `Person.avatar_preview` (JPEG 600×600); рамку правит страница `/people/<slug>/avatar/`.
  Фото нет — инициалы на тоне (`Person.initials`, `avatar_tone`). Свойство
  `Person.is_full_name_public` отвечает на вопрос «можно ли раскрывать полное имя» рядом
  с `public_name`, чтобы правило не жило в разметке.
- **Карьера**: подтверждённые членства и факты с опубликованных снимков без дублей;
  команда, роль, годы (склеенные диапазоном или перечислением), амплуа, номер.
  Команда-черновик остаётся в списке, но ссылкой не становится. В составе команды имена
  людей — ссылки на их страницы.

**Даты события.** `Event.date_label` собирает подпись только из месяцев и годов, без чисел
дня: «Июль 1980», «Июнь — Июль 1988», «Июль 1988 — Август 1989», «1980» (если есть только
год) или «дата не указана». Название месяца берёт `django.utils.formats.date_format` из
активной локали, поэтому отдельных строк для месяцев нет, а английская версия показывает
«July 1980». Свойство живёт в модели: им пользуются карточки событий и фильтры каталога.

**Ссылки на неопубликованное.** Ссылка на команду или событие создаётся, только если объект
опубликован (`is_published`); иначе название выводится текстом. Правило действует во всех
местах: в списках, на странице фото, на странице события (команда-черновик среди участников),
в блоке «События года». Так черновик не утекает по прямой ссылке и не попадает в индекс
поисковиков.

**Плашка «не опубликовано».** Автор и модератор видят черновик, скрытое и отклонённое
с плашкой (`templates/partials/moderation_notice.html`) и пояснением «Видно только вам
и модератору». Остальным тот же адрес отдаёт 404 — пропускает `get_visible_or_404`.

**Атрибуты.** `Team.attributes` и `Event.attributes` — JSONB без фиксированной схемы. Служебный
ключ `demo` не показывается; известные ключи (`stage`, `score`, `result`, `innings`, `teams`)
переводятся через `gettext`, неизвестные выводятся как есть. Списки склеиваются через запятую.
Пары «подпись, значение» готовит `attribute_items()` в `apps/catalog/views.py`.

**Слаг в адресе.** Slug'и хранятся с `allow_unicode=True`, поэтому стандартный конвертер
`<slug:...>` не подходит: он пропускает только ASCII. Свой конвертер `uslug`
(`apps/core/converters.py`) регистрируется в `CoreConfig.ready()`. Без него `reverse()`
падал бы на кириллических slug'ах с `NoReverseMatch`.

## Метатеги и Open Graph

Ссылка на любую страницу архива разворачивается в мессенджере карточкой с картинкой,
заголовком и подписью. Пересылка ссылок в чатах — основной канал, по которому такой архив
расходится, и без карточек его почти не открывают.

**Метатеги собираются в Python, а не в шаблонах.** Функция `page_meta()`
(`apps/core/seo.py`) отдаёт полный словарь `meta`, партиал
`templates/partials/meta.html` только выводит значения. Причина в том, что картинка карточки
зависит от данных страницы (у фото `preview`, у команды `logo`, у человека главное фото),
а правило приватности имени должно жить в одном месте: логика, размазанная по шаблонам,
рано или поздно дала бы утечку фамилии на одной из страниц.

- **Картинка.** Фото → превью 1280 px, команда → эмблема, человек → главное фото, остальные
  страницы → заглушка `static/img/og-default.png` (1200×630, сепия). Адрес заглушки стабилен,
  без хэша содержимого: мессенджеры держат карточку в кэше и ходят за картинкой
  по сохранённому адресу.
- **`og:type`** — `article` для страницы фото, `website` для остальных.
- **`canonical`** — абсолютный адрес без параметра `page`; значимые фильтры (`?year=1994`)
  сохраняются. Страница `?page>1` получает `canonical` на первую страницу и `noindex, follow`:
  иначе каждая страница пагинации объявила бы себя главной.
- **`noindex`** — черновики и неопубликованное, `?page>1`, `/search/`, страницы аккаунта
  (вход, регистрация, пароль, профиль, формы команды), 404 и 500.
- **Приватность имени.** `og:title` и описание строятся только из `Person.public_name`.
  При `first_name_only` полная фамилия не попадает ни в `<title>`, ни в `og:*` — в них
  есть только её первая буква; при `hidden` фамилии нет вовсе. Проверяется тестами. Фотография человека со скрытой фамилией в карточке показывается:
  она и так публичная.
- **Дефолт — закрыто.** Контекстный процессор `seo_meta` отдаёт `{"meta": {"noindex": True}}`
  для всего, что не задало свой `meta` явно. Новая страница без метатегов не попадёт
  в поисковики, пока автор не опишет её. Контекст представления перекрывает процессор
  (в `Context.dicts` он лежит выше вывода процессоров).

Страницы аккаунта allauth, 404 и 500 остаются на блоках `{% block title %}`: `head_title` —
блок шаблона, из Python его не видно, а `og:*` этим страницам не нужен. У 500 страницы
`noindex` стоит прямо в шаблоне: Django рендерит её без `request`, и процессор не работает.

## Карта сайта, `robots.txt` и микроразметка

Архив связан слабо: страницу человека видно только с фото или из состава команды, фото —
со страницы года. Без карты сайта половина архива просто не попадёт в индекс, поэтому
её отдаёт Django (`django.contrib.sitemaps`), а не nginx: список адресов должен собираться
из тех же выборок, что и страницы.

- **Карта сайта** — индекс `/sitemap.xml` и пять секций: `/sitemap-pages.xml` (главная,
  команды, события, годы — без `lastmod`), `/sitemap-teams.xml`, `/sitemap-events.xml`,
  `/sitemap-people.xml`, `/sitemap-photos.xml`. Секции берут выборки через
  `public.published()` и `visible_photos()` (`apps/core/shortcuts.py`), поэтому черновики,
  скрытое, отклонённое, удалённое и слитое в карту не попадают.
  `lastmod` — `updated_at` объекта. `i18n = False`: языковых префиксов в адресах нет,
  и `i18n = True` продублировал бы каждый адрес по числу языков.
- **Домен карты** — из `django.contrib.sites` (`sportmemo.ru`, data-миграция), схема —
  из запроса. Не `request.get_host()`: за сайтом стоит nginx, и адрес зависел бы от настроек
  прокси, а не от проекта. Имена маршрутов sitemap — штатные Django: `views.index` строит
  ссылки на секции по фиксированным именам.
- **`robots.txt`** отдаёт представление `robots_txt` (`apps/core/views.py`) с шаблоном
  `templates/robots.txt`, `content_type="text/plain"`. Закрыты `/admin/`, `/accounts/`,
  `/search/`, `/healthz/`, `/teams/new/`, `/teams/mine/`, `/events/new/`, `/events/mine/`.
  Это вежливая просьба, а не защита:
  черновики защищает `get_visible_or_404`, который отдаёт посторонним 404.
- **Микроразметка** (JSON-LD) собирается в Python (`apps/core/schema.py`) по тому же правилу,
  что метатеги: правило приватности имени и выбор картинки живут в одном месте. Тег
  `{% jsonld %}` (`apps/core/templatetags/jsonld.py`) сериализует словарь и экранирует `<`,
  `>`, `&`, U+2028 и U+2029 — название вида `</script>` не ломает страницу. Партиал
  `templates/partials/jsonld.html` подключён в `base.html`; страницы без разметки не задают
  `jsonld_blocks`, и партиал выводит пустоту.
- **Что размечено:** главная — `WebSite` с `SearchAction` (поисковая строка сайта в выдаче),
  команда — `SportsTeam`, событие — `SportsEvent`, человек — `Person`, фото — `ImageObject`.
  `BreadcrumbList` не делаем: крошки уже есть в HTML обычными ссылками, Google их читает.
- **Приватность.** `Person` попадает в разметку при `full` (полное имя) и `first_name_only`
  (имя и первая буква фамилии); при `hidden` блока нет вовсе. Полная фамилия в разметку
  не попадает ни при каком варианте — проверяется тестом. Годы жизни не выводим: в модели только год, а `birthDate`
  по стандарту — дата.

## Регистрация и вход

Вход — по email и паролю (`django-allauth`), подтверждение адреса обязательно: без него
пользователя уводит на страницу «Проверьте почту», а не в аккаунт. При регистрации
записываются три согласия (пользовательское соглашение, политика конфиденциальности,
обработка персональных данных) с датами и версией — это юридическая защита проекта,
поэтому галочки обязательные.

**Как посмотреть письма в dev.** Почта уходит в консоль `runserver` (console email backend):
после регистрации в терминале видно письмо с абсолютной ссылкой. В тестах те же письма
складываются в `mail.outbox`.

**Оформление страниц аккаунта.** Штатные шаблоны allauth не копируются: переопределены
layout (`templates/allauth/layouts/base.html`) и элементы (`templates/allauth/elements/*`),
поэтому и наши шаблоны, и штатные страницы пакета (например, список адресов email) получают
navbar, футер и тему сайта. Bootstrap-классы полям ставит миксин `BootstrapFormMixin`
(`apps/accounts/forms.py`) — шаблоны allauth рендерят виджеты как есть, из разметки класс
не добавить. Тексты писем лежат в `templates/account/email/`; строки интерфейса — только
через `gettext`, msgid наших шаблонов русские.

## Почта и домен

Сайт отправляет письма от `info@sportmemo.ru`, и на любое письмо можно ответить:
адрес отправителя и `Reply-To` совпадают, а входящие приходят в живой ящик.

### Два сервиса, две роли

| Направление | Сервис | Что настраивается |
|---|---|---|
| Приём писем | VK WorkSpace | MX на `emx.mail.ru`, ящик `info@sportmemo.ru` |
| Отправка писем | Yandex Cloud Postbox | SMTP `postbox.cloud.yandex.net:465`, DKIM домена |

Postbox **не принимает входящие**: MX-записей в его инструкции нет вовсе. Поэтому
роли разделены, а не свалены в один сервис. Ящика `noreply@` не существует
и не появится: в списке писем человек видит `SportMemo <info@sportmemo.ru>`,
а ответ уходит в VK WorkSpace.

Письма из приложения уходят только в фоновой задаче (`Celery`), а письмо
заявителю жалобы ставится после коммита транзакции: SMTP-соединение занимает
секунды, и держать блокировку строки всё это время нельзя.

### Какие письма получает человек

- **Решение по жалобе** — заявителю, с текстом решения модератора.
- **Уточнение сведений** — автору объекта, когда замечание адресовано ему.
- **Закрытие уточнения** — заявителю, когда правка автора закрыла замечание.
- **Новый комментарий** — автору фото, команды или события, когда кто-то
  другой оставил опубликованный комментарий.
- **Подтверждение удаления аккаунта** — на прежний адрес, после анонимизации.
- **Ежедневный дайджест** — модераторам и администраторам, одно письмо утром
  со сводкой очереди и открытых жалоб. Мгновенные письма о новых командах,
  событиях и повторной отправке фото отключены: очередь одна, и письмо
  на каждый объект её только дублировало.

Письмо о комментарии уходит, только если автор цели жив и не анонимизирован,
у него есть адрес и он не сам комментатор. Ошибка почты или очереди
не отменяет само действие: комментарий и правка уже сохранены.

### Записи DNS

Состояние зоны `sportmemo.ru`, проверено 2026-11-15; A-записи `sportmemo.ru`
и `www` добавлены на подэтапе 5.7:

| Запись | Значение | Состояние |
|---|---|---|
| MX | `10 emx.mail.ru.` | есть |
| TXT (SPF) | `v=spf1 include:_spf.mail.ru include:spf.postbox.yandexcloud.net ~all` | есть, ровно одна |
| TXT `_dmarc` | `v=DMARC1; p=none` | есть |
| TXT `mailru._domainkey` | `v=DKIM1; k=rsa; p=MIGf…` | есть, DKIM VK для ответов и пересылки |
| A `sportmemo.ru` | `45.155.204.194` | есть (подэтап 5.7) |
| A `www.sportmemo.ru` | `45.155.204.194` | есть (подэтап 5.7) |

Кроме SPF и DMARC, в корне зоны лежат служебные TXT (`_globalsign-domain-verification`,
`mailru-domain`) — это подтверждение владения доменом, на почту они не влияют.

Проверка:

```bash
dig +short MX sportmemo.ru @8.8.8.8
dig +short TXT sportmemo.ru @8.8.8.8
dig +short TXT _dmarc.sportmemo.ru @8.8.8.8
```

### Го́тчи

- **SPF на домен ровно одна.** Две TXT с `v=spf1` дают `PermError`, и почта
  перестаёт проходить SPF целиком. Перед правкой зоны смотрим существующую
  запись, и только потом добавляем новую: Postbox дописывается внутрь
  `include:`, а не отдельной строкой.
- **Имена DKIM-CNAME выдаёт только консоль Postbox** (блок «Настройка подписи
  писем (DKIM)»). Перебирать вероятные селекторы (`postbox`, `mail`, `s1`,
  `dkim1`, …) бессмысленно: они не угадываются. Проверять надо статусом
  `Success` на странице адреса в консоли и заголовками реального письма.
- **R01: поле «Хост» — только поддомен.** Для корня оно пустое, `@` не
  принимается. Значения MX и CNAME — с точкой на конце (`emx.mail.ru.`), иначе
  панель приклеит зону и получится `emx.mail.ru.sportmemo.ru.`. Имя
  DKIM-CNAME — без домена, значение — с точкой. `_dmarc` с подчёркиванием
  форма принимает.
- **Порт 587 требует `EMAIL_USE_TLS=True`,** а не `EMAIL_USE_SSL`. Проект
  работает на 465 с `EMAIL_USE_SSL=True`: это дефолт, и менять его без причины
  не надо. Переменная `EMAIL_USE_SSL` пробрасывается в контейнер явно, чтобы
  смена порта в `.env` не дала молчаливый сбой.

### Что чем является в окружении

| Переменная | Что это |
|---|---|
| `EMAIL_HOST` | `postbox.cloud.yandex.net` |
| `EMAIL_PORT` | `465` |
| `EMAIL_USE_SSL` | `True` |
| `EMAIL_HOST_USER` | **идентификатор API-ключа**, не адрес ящика |
| `EMAIL_HOST_PASSWORD` | **секретная часть API-ключа**, не пароль от ящика |
| `DEFAULT_FROM_EMAIL` | `SportMemo <info@sportmemo.ru>` |
| `CONTACT_EMAIL` | `info@sportmemo.ru`, адрес для обращений |
| `EMAIL_TIMEOUT` | `10` секунд |

Ключ принадлежит сервисному аккаунту `postbox-user` с ролью `postbox.sender`
и областью действия `yc.postbox.send` — только отправка. Значения живут
только в `.env` (он в `.gitignore`), в репозитории и в примере окружения
стоят лишь имена переменных. Две самые частые ошибки настройки — вписать
в `EMAIL_HOST_USER` адрес `info@sportmemo.ru`, а в `EMAIL_HOST_PASSWORD` пароль
от ящика VK. Обе дают `535 Authentication failed`, и текст ошибки не подсказывает,
что именно не так.

### Как проверить

```bash
uv run python manage.py mail_check                  # настройки, пароль не печатается
uv run python manage.py mail_check you@example.com  # живая отправка
```

**В dev нужен явный бэкенд.** При `DEBUG=True` бэкенд по умолчанию — console:
письмо печатается в терминал `runserver`, и `mail_check` покажет console, а не
SMTP. Это правильно для разработки, но живую отправку так не проверить.
Для проверки добавьте в `.env` одну строку:

```dotenv
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
```

`mail_check` в этом режиме покажет `django.core.mail.backends.smtp.EmailBackend`
и реально подключится к Postbox. На стейдже и на проде строка не нужна:
при `DEBUG=False` SMTP выбирается сам.

Пароль не выводится ни целиком, ни частью: команду запускают на сервере, и её
вывод попадает в логи. Ошибка отправки печатается сообщением и завершает
команду с ненулевым кодом, чтобы скрипт деплоя это заметил.

Доставку подтверждают заголовки полученного письма: `Authentication-Results`
должен содержать `spf=pass`, `dkim=pass header.d=sportmemo.ru` и `dmarc=pass`.
Ответ на письмо должен открыться в VK WorkSpace — иначе `Reply-To` или MX
настроены неверно.

## Профиль

`/accounts/profile/` — своя страница, а не шаблон allauth, поэтому наследуется от `base.html`
и получает крошки. В профиле меняется только `display_name` («как к вам обращаться»);
email и пароль — на своих страницах allauth, рядом с ними стоят ссылки. Сохранение идёт
по схеме POST-redirect-GET: обновление страницы не повторяет отправку формы. Роль показывается
только модератору и администратору. В блоке «Мой профиль в архиве» ссылка на страницу человека
появляется лишь при существующей связи `User.person`, иначе выводится нейтральный текст.
Заявки «это я» нет: без модерации любой мог бы «присвоить» чужую страницу, сценарий отложен
в бэклог.

В шапке у вошедшего — выпадающее меню с «Мои команды», профилем, сменой пароля и выходом;
имя обрезается CSS, чтобы длинное значение не растягивало navbar.

## Удаление аккаунта

`/accounts/delete/` — страница удаления. Ссылка на неё стоит последним блоком профиля
(«Удаление аккаунта») и в `/data-deletion/`. Человек ставит чекбокс «Я понимаю, что аккаунт
нельзя восстановить» и вводит текущий пароль, если пароль у аккаунта есть; у суперадмина
над формой стоит предупреждение о потере доступа в админку. После подтверждения сессия
гасится, человек попадает на главную.

- **Удаление — это анонимизация, а не `DELETE`.** `Comment.author` и
  `ModerationAction.moderator` объявлены `PROTECT`, поэтому строку `User` удалить нельзя,
  и это инвариант проекта: журнал решений важнее аккаунта. Стираются email (заменяется
  на `deleted-<uuid>@invalid`), имя, пароль, связь «это я», права и область модератора;
  `is_active=False` закрывает вход, `anonymized_at` отмечает факт удаления.
- **Адреса `allauth` удаляются отдельно.** `EmailAddress` — своя таблица, и смена
  `User.email` её не трогает: без явного удаления прежний адрес оставался бы в базе.
- **Архив остаётся.** Фотографии, команды, события и комментарии живут дальше; в комментарии
  автор подписан «Удалённый пользователь», личный архив — «Из личного архива автора».
  Согласия (даты и версии документов) сохраняются: это доказательство законности обработки
  до отзыва.
- **Письмо-подтверждение уходит на прежний адрес** фоновой задачей после анонимизации.
  Сбой Redis или SMTP удаление не отменяет: человек видит сообщение с контактным адресом
  вместо обещания, которое может не выполниться.
- **Удаление по письму** (доступа к аккаунту нет) — ручное действие админки
  «Анонимизировать аккаунт»: владелец проверяет личность. Автоматического удаления
  по входящей почте нет — отправителя можно подделать, а анонимизация необратима.
  Физическое удаление пользователя в админке запрещено.

## Создание команды

Первая «пишущая» возможность для зарегистрированных: завести команду. Форма — `/teams/new/`,
свои команды со статусами — `/teams/mine/`, правка — `/teams/<slug>/edit/`.

- Команда создаётся **черновиком** (`status=draft`) с автором в `created_by`. Публикует её
  модератор: до публикации команду видят только автор и модератор, остальным страница отдаёт
  404 (правило `get_visible_or_404`).
- Правит команду автор и модератор, остальным — 404, а не 403: не раскрываем существование
  чужого черновика.
- Правка **опубликованной** команды не сбрасывает статус: изменения автора не должны ждать
  модератора, но всё пишется в историю (`django-simple-history`). Вернуться к повторной
  модерации можно, если появится вандализм.
- **Вид спорта в форме не показывается** — продукт односпортный. Он берётся из
  `default_sport()` (`apps/core/shortcuts.py`): первый активный вид спорта по порядку
  сортировки. Активных нет — форма недоступна с понятным сообщением, а не 500-й ошибкой.
- **Дубликаты названий не блокируются.** «Соколы» есть в разных городах, и решение «дубликат
  или одноимённая команда» принимает человек. Форма ищет команды с тем же названием
  в том же виде спорта (включая чужие черновики — иначе за время модерации появятся три
  одинаковые) и требует чекбокс «Я проверил(а), это другая команда». Настоящие дубликаты
  сливает модератор — механизм слияния уже есть.
- **Slug уникален в пределах вида спорта.** Вторая команда с тем же названием получает
  числовой суффикс (`динамо`, `динамо-2`): иначе страница упала бы на `IntegrityError`.
  Правка названия существующий slug не меняет — URL не должен ломаться.
- **О клубе с несколькими командами.** Если у клуба несколько команд (высшая лига, любительская,
  детские разных возрастов), заводите их отдельными записями: «Русстар», «Русстар-2»,
  «Русстар (юноши 1992 г. р.)». Подсказка об этом есть в форме. Отдельная сущность «клуб»
  с полем `parent` отложена — идея I-9 в бэклоге: навигация в архиве идёт по годам и людям,
  а «все фото клуба» соберёт поиск.
- Мгновенного письма о новой команде нет: объект попадает в ежедневный дайджест
  модераторам (см. «Дайджест модераторов»). Создание команды не зависит от почты,
  а отсутствие модераторов — нормальное состояние на старте проекта.

## Создание события

Событие устроено как команда: форма `/events/new/`, свои события со статусами —
`/events/mine/`, правка — `/events/<slug>/edit/`. Без этой формы пользователь не мог завести
событие вообще: поле «Событие» в форме загрузки фото требует существующей записи, а создавать
её умела только админка. Теперь в форме фото рядом с полем стоит ссылка «Создать событие»,
и после создания человек возвращается туда же с подставленным названием (`?event=<pk>`).

- Событие создаётся **черновиком** и публикуется модератором: до публикации его видят
  только автор и модератор, остальным 404. Правит автор и модератор; правка опубликованного
  события статус не сбрасывает — всё пишется в историю.
- **Дубликат — то же название и тот же год.** «Кубок России» проводится каждый год,
  и это нормальные разные записи; одинаковые название и год — повод показать список
  найденного и попросить подтверждение.
- **Год** можно указать отдельно, а если оставить пустым — он подставится из даты начала
  (то же правило, что в `Event.save()`). Числа и месяцы в архиве известны редко, а год —
  почти всегда.
- **Slug уникален в пределах вида спорта** и получает числовой суффикс (`кубок-россии`,
  `кубок-россии-2`). До 0.19.0 slug генерировался без проверки: это работало только потому,
  что события заводила админка, где slug правили руками.
- Проверка права на правку общая с командой (`can_edit()`, `get_editable_or_404()` принимают
  модель): правила для двух сущностей не должны расходиться.
- Письмо модераторам уходит так же, как о команде, и так же не отменяет создание при ошибке
  SMTP.

## Комментарии и жалобы

Архив наполняется по чужим альбомам и газетным вырезкам, поэтому ошибки в данных
неизбежны: кто-то на фото назван неверно, у команды перепутан город, у события — год.
Две возможности закрывают это: комментарий с уточнением и жалоба на ошибку.

**Комментарии** — под фото, командой и событием (`/comments/add/`, только вошедшим).
Блок собирается одним партиалом (`templates/comments/partials/list.html`), контекст готовит
`comments_context()` (`apps/comments/services.py`): три страницы лежат в разных приложениях,
и собирать список в каждой по-своему — верный способ получить разные правила видимости.

- **Публикуется сразу.** Премодерация всех комментариев — редкость, её держат
  на чувствительных ресурсах; для архива спортивных фото правильнее реактивная модерация.
  Плохой комментарий модератор убирает в админке (скрыть / отклонить / мягко удалить).
- **Премодерация включается переключателем.** `CommentSettings` — singleton-настройка
  (одна строка, создаётся data-миграцией), страница «Настройки комментариев» в админке.
  Добавлять и удалять записи нельзя, список сразу ведёт на форму правки: две строки настроек
  означали бы, что неизвестно, какая действует. Настройка кешируется и сбрасывает кеш
  при сохранении — переключатель действует сразу.
- **Что кто видит.** Аноним и вошедший — опубликованное; автор — дополнительно свой
  комментарий в `draft` с плашкой «на проверке». Скрытое, отклонённое и удалённое не видит
  никто, включая автора: это решение модератора, а не черновик. Ответ скрытого корневого
  комментария не показывается — он висел бы без контекста.
- **Ответы одноуровневые.** Ответ на ответ прикрепляется к корневому комментарию: дерево
  требует рекурсии в шаблоне и в разметке читается хуже плоского списка.
- **Белый список целей** (`apps/comments/targets.py`): фото, команда, событие. Generic FK
  сам по себе цель не ограничивает — без списка через форму можно было бы создать
  комментарий к пользователю или к жалобе. Объект берётся через `get_visible_or_404`:
  к тому, чего пользователь не видит, комментарий не «прицепится».
- **Защита от дублей.** Тот же автор, та же цель и тот же текст в пределах 10 минут —
  второй комментарий не создаётся. Двойной клик и «отправил, обновил страницу» — частый
  случай, а не спам. Троттлинг по IP отложен (P2-17).
- **Работает без JavaScript.** Форма отправляется обычным POST с редиректом назад; с htmx
  блок комментариев перерисовывается целиком (`hx-swap="outerHTML"`), а `comments.js`
  добавляет только `aria-busy` и сообщение в `aria-live`.

**Жалоба на ошибку** — отдельная страница `/reports/add/`, доступная анонимно. Отдельная
страница, а не модальное окно: работает без JavaScript, и ссылку можно переслать. Ссылка
«Сообщить об ошибке» стоит на тех же трёх страницах, что и комментарии.

- Форма: причина (из `ReportReason`), необязательное пояснение и поле-приманка `website`
  (honeypot). Заполнена приманка — показываем благодарность и ничего не записываем: отвечать
  боту отказом значит подсказывать, что его раскусили.
- Повторная жалоба того же вошедшего пользователя на тот же объект с той же причиной
  в пределах суток не создаётся. Анонимов не проверяем — их не за что зацепить.
- Мгновенное письмо модераторам уходит только о жалобах. О новых командах, событиях
  и повторной отправке фото сообщает ежедневный дайджест, о новых комментариях не пишем:
  при выключенной премодерации это поток писем. Ошибка SMTP логируется и не отменяет
  жалобу — она уже записана.
- Страница закрыта от индексации (`noindex`), `/reports/add/` добавлен в `robots.txt`.

**Общая часть писем модераторам** живёт в `apps/core/emails.py`: адресаты нужны и каталогу,
и модерации. `apps/moderation/emails.py` — тонкие обёртки с текстом письма;
`notify_moderators()` никогда не поднимает исключение.

**Кнопок модерации на страницах объектов нет.** Решения принимаются в двух служебных
местах — админке и страницах модератора (`/moderation/queue/`, `/moderation/reports/`),
и каждое попадает в `ModerationAction` и в историю. Правка текста комментария модератором
происходит в админке и записывается в `django-simple-history`.

## Модерация в интерфейсе

Этап 4: рутинные решения принимает модератор с телефона, без админки. Обе страницы закрыты
входом и ролью модератора, помечены `noindex`, `/moderation/` закрыт в `robots.txt`.

- **Очередь черновиков** `/moderation/queue/`: черновики видов спорта модератора, старые
  сверху, порция 12. «Ждёт решения» — это `status=draft`, не удалённое, не слитое, а для
  фото ещё и `processing_status=processed`: судить по заглушке нельзя. Свой черновик
  модератор не решает — его публикует другой человек. Пустая область даёт плашку
  «Вам не назначены виды спорта», а не пустой список.
- **Разбор жалоб** `/moderation/reports/`: открытые (`new`, `in_review`), свежие сверху,
  порция 20. Жалоба без вида спорта видна всем модераторам. Свою жалобу модератор
  не разбирает. Действия — «Взять в работу», «Решена», «Отклонена»; текст решения
  обязателен, его читает человек.
- **Правила живут в коде, а не в представлениях:** `apps/moderation/queue.py`
  (`pending_queryset()`, `is_pending()`, `is_own()`), `apps/moderation/reports.py`
  (`open_reports()`, `is_open()`, `is_own_report()`), `apps/moderation/people.py`
  (очередь черновиков людей, общая для всех модераторов) и `apps/moderation/claims.py`
  (заявки «это я»). Одно правило на список и на один объект: иначе черновик виден
  в списке, но не решается.
- **Ежедневный дайджест** (`apps/moderation/digest.py`, таймер systemd
  `moderation_digest`) собирает сводку из тех же выборок, что страницы: новое за сутки,
  ждут дольше суток, открытые жалобы и заявки. Мгновенные письма о новых объектах
  отключены — о жалобах письмо осталось.
- **Служебная страница аккаунта** `/moderation/users/<pk>/` и смена доверенного
  автора (`apps/moderation/users.py`): право `can_change_trust()`, модератор не меняет
  доверие себе, анонимизированный аккаунт не трогается.
- **Решение берёт блокировку строки** (`select_for_update` внутри `transaction.atomic()`):
  два модератора могут нажать кнопки одновременно. «Всё ещё черновик» проверяет
  представление, ответ `False` от сервиса даёт «Уже обработано».
- Формы работают без JavaScript: «Отклонить» раскрывает `<details>` с полем причины,
  а не модальное окно.

## Дополнение архива сообществом

Этап 6 (мастер-план [`community-contribution.md`](.koda/plans/community-contribution.md)):
архив наполняется по чужим альбомам, поэтому полнота подписи — цель, а не условие
публикации. Принцип — **асимметрия**: дополнить пустое поле опубликованного фото может
любой вошедший сразу, изменить заполненное — автор, модератор или доверенный.

- **Дополнение сведений** `/photos/<pk>/contribute/`: форма показывает и принимает только
  пустые поля; заполненное не перезаписывается даже подделанным POST. Правило «что пусто» —
  `apps/photos/completeness.py` (`missing_items()`, `empty_fields_q()`, `incomplete_q()`),
  право — `can_contribute_photo()`.
- **Люди на фото** сообществом: существующего человека добавляет любой вошедший, нового
  создаёт черновиком с именем без фамилии (`first_name_only`); политику решает
  `person_creation_policy()`. Снять отметку может автор, модератор или доверенный.
- **«Помогите опознать»** `/photos/identify/`: опубликованные неполные фото с фильтром
  по команде; в карточке галереи — плашка «Помогите опознать» (нет отмеченных людей),
  на странице фото — блок «Чего не хватает».
- **Уточнение сведений** уходит автору объекта, а не модератору; через 7 дней оно
  эскалируется (`escalate_overdue_reports()`), правка или дополнение объекта закрывает
  уточнение через `resolve_author_reports()`. «Сообщить о нарушении» — сразу модераторам.
- **Лимиты вклада**: обычный аккаунт может дополнить 30 полей и добавить 20 людей
  за скользящие 24 часа (`apps/photos/contributions.py`); автор, доверенный и модератор
  без предела. Блок «Подпись дополнили» показывает, кто дописал поля и отметил людей.
- **Несколько команд на фото**: основная — `Photo.team`, дополнительные — `PhotoTeam`
  (до 4, `apps/photos/teams.py`); публичные выборки по команде идут по обеим связям.
- **Письма обратной связи**: автор цели узнаёт о новом комментарии, заявитель — о закрытии
  уточнения; ошибка почты или брокера не отменяет действие.

## Люди на фото и карточка человека

- **Список людей** `/people/` — поиск `?q=`, фильтры по команде, событию и году, сортировка
  из семи вариантов, пагинация 24; мобильный фильтр-бар прячет фильтры в `<details>`.
- **Создание человека** `/people/new/` — та же форма, политика и сервис, что на фото;
  обычный аккаунт получает `draft` и `first_name_only` без доказуемо совершеннолетнего
  года, суточный предел 20.
- **Единая правка** `/people/<slug>/edit/` — один POST для автора, модератора, владельца,
  доверенного и вкладчика; набор полей решает роль. Старый `/contribute/` — редирект 302.
- **Заявка «Это я»** `/people/<slug>/claim/`: вошедший объясняет, почему это его карточка;
  модератор подтверждает или отклоняет в `/moderation/claims/`. Подтверждение ставит
  `User.person`, метку владельца и публикует черновик в той же транзакции. Заявитель
  получает письмо о решении.
- **Очередь людей** `/moderation/people/` — общая для всех модераторов (у `Person` нет вида
  спорта); своего человека решает другой модератор. Видимость имени («только имя» или
  полное) выбирает модератор при публикации.
- **Портретная рамка** `/people/<slug>/avatar/`: полоса миниатюр видимых снимков и Cropper.js
  (квадрат 1:1); результат — `Person.avatar_preview` 600×600. Главное фото выбирает автор,
  модератор или доверенный.
- **Служебная страница аккаунта** `/moderation/users/<pk>/`: данные аккаунта, заявки, фото,
  комментарии, жалобы; модератор меняет статус доверенного автора (не себе).

## Демо-данные

Наполнить базу вымышленным архивом можно management-командой `seed_demo`: команды, люди,
события, источники и фотографии с сгенерированными изображениями.

```bash
make seed-demo               # создать демо-архив (по умолчанию 40 фото)
make seed-demo-flush         # удалить демо-объекты вместе с их файлами
uv run python manage.py seed_demo --photos 10   # меньше фото — быстрее
```

Что создаётся: 5 команд, 30 человек, 8 событий, 6 источников и 40 фото. Данные намеренно
«неудобные» — так UI проверяется сразу на крайних случаях:

- команда «Степные орлы» и часть людей и событий — в статусе `draft`;
- у людей встречаются все три значения `name_visibility`, включая несовершеннолетних
  (`first_name_only`) и скрытые имена (`hidden`);
- у трёх фото `rights_confirmed=False` — они остаются черновиками: правило «без прав
  не публикуется» отменено, а показывать в демо-архиве опубликованное фото без прав
  бессмысленно;
- у двух событий нет дат (только год), у одного нет ни года, ни даты;
- часть фото без команды и события, у событий заполнены `attributes` (счёт, этап).

Изображения генерируются Pillow: сепийный градиент с зернистостью, рамка, название и год
текстом. Размеры разные (ландшафт, портрет, квадрат). Генерация воспроизводима — повторный
запуск даёт те же файлы.

**Идемпотентность.** Повторный запуск обновляет демо-объекты, а не создаёт дубли: ключи —
`(sport, slug)` у команд и событий, `slug` у людей, `(kind, title)` у источников,
`(title, uploaded_by)` у фото.

**Демо-пользователи.** `demo@example.com` (автор контента) и `demo-moderator@example.com`
(публикует объекты), пароль `demo-password-12345`. Домен `example.com` заведомо ненастоящий —
письма наружу не уйдут.

**Только для разработки.** Команда отказывается работать при `DEBUG=False` без явного
`--force`, потому что `--flush` физически удаляет данные. Демо-объекты помечены
`attributes={"demo": true}`, поэтому их легко найти и не переносить на боевую базу.

**Известное поведение.** `--flush` удаляет оригиналы фото, но кэш превью `django-imagekit`
(`media/CACHE/`) остаётся — он безвреден, а чистить весь `CACHE/` нельзя: там превью обычных
фото.

## Поиск

Поиск по архиву двухкомпонентный, и оба компонента живут в базе, а не в приложении:

1. **Полнотекстовый поиск** (`tsvector`, конфигурация `russian`) — «нашёл по части слова»:
   запрос «гром» находит и «Громов», и «Громовцы».
2. **Триграммы** (`pg_trgm`) — устойчивость к опечаткам и «возможно, вы искали»:
   `TrigramSimilarity` выдаёт похожие названия, когда точных совпадений нет. Этим же
   механизмом на этапе 3 будет пользоваться слияние дубликатов.

**Расширение и поля.** Миграция `apps/search/0001_pg_trgm.py` включает `CREATE EXTENSION
pg_trgm`, миграции `catalog/0003` и `photos/0002` добавляют поле `search_vector`
(`SearchVectorField`) и GIN-индексы: по `search_vector` — для полнотекстового поиска,
`gin_trgm_ops` — по «сырым» текстовым полям (`Team.name`, `Team.city`, `Event.name`,
`Event.city`, `Person.first_name`, `Person.last_name`, `PersonName.value`, `Photo.title`).

> **Требуется PostgreSQL.** `tsvector` и `pg_trgm` есть только там. Тесты поиска помечены
> `skipif` по вендору базы: на SQLite они пропускаются с понятной причиной.
> `CREATE EXTENSION` требует прав суперпользователя — на боевом сервере это отдельный
> пункт чек-листа деплоя (этап 5).

**Что попадает в индекс.** Текст собирает `build_search_text()` (`apps/search/indexing.py`):

| Модель | Состав текста |
|---|---|
| `Team` | название, город, описание, значения `attributes` (кроме служебного `demo`) |
| `Event` | название, город, страна, тип, описание, значения `attributes` |
| `Person` | `public_name`, имя, биография; при полной видимости имени — ещё отчество, фамилия и варианты имён (`PersonName`) |
| `Photo` | заголовок и подпись |

**Приватность индекса.** При `name_visibility = first_name_only` отчество, фамилия
и варианты имён в текст не попадают, при `hidden` текст пустой: индексировать подпись
«Имя не указано» значит находить всех скрытых людей по слову «Имя». Инициал фамилии
в индексе не работает: PostgreSQL отбрасывает однобуквенные токены, поэтому при
`first_name_only` находится только имя. `display_name` (в нём лежит полная
фамилия) в индекс не входит никогда — правило живёт в одной функции и проверяется тестами.
Триграммный индекс хранит «сырую» фамилию, и скрытие там обеспечивает фильтр запроса:
выдача идёт через `public.published()` и учитывает `name_visibility`.

**Индекс не влияет на публичность.** Черновики индексируются как обычно: отсев делает
выборка (`public.published()`), а не индекс. Иначе пересчёт индекса пришлось бы делать
при каждом изменении статуса.

**Пересчёт.** Индекс — производное поле, и обновляет его код:

- сигналы (`apps/search/signals.py`) пересчитывают объект при сохранении; сохранение
  или удаление варианта имени (`PersonName`) пересчитывает индекс человека;
- `make search-reindex` (`python manage.py search_reindex [--model team|person|event|photo]`)
  пересчитывает всё — нужен после появления поля, после массовых правок мимо сигналов
  и после изменения правил сборки текста. Команда идемпотентна.

Запись идёт через `queryset.update()`, а не `save()`: `save()` писал бы запись
в `django-simple-history` и сдвигал `updated_at` при каждом пересчёте, а `updated_at`
попадает в `lastmod` карты сайта. «Объект изменился» и «индекс пересчитан» — разные события.

**Запрос.** Ввод пользователя превращает `build_search_query()`: слова чистятся регулярным
выражением (символы `&`, `|`, `!`, `:` — часть языка `tsquery`, и сырой ввод с ними уронил бы
страницу), а к каждому слову добавляется префикс `:*`. Без префикса частичное слово
не находится: русский словарь приводит «Громовцы» к «громовц», а запрос «гром» — к «гром».
Ввод обрезается до 100 символов (`MAX_QUERY_LENGTH`): длинный запрос иначе породил бы
гигантский `tsquery`.

### Страница результатов

`/search/?q=...` (`search:index`, код в `apps/search/views.py` и `apps/search/services.py`)
показывает выдачу четырьмя группами в фиксированном порядке: **Команды**, **События**,
**Люди**, **Фотографии**. В каждой группе — до 20 карточек (`GROUP_LIMIT`) и общий счётчик;
если нашлось больше, под сеткой стоит подпись «Показаны первые 20 из M». Пагинации нет:
страница результатов — обзорная, а не список.

Карточки переиспользуются как есть: команды и события — из списков каталога, фото —
из галереи. Для людей добавлен `templates/catalog/partials/person_card.html` со стилем
общей `.entity-card`; `display_name` в него не попадает никогда — только `public_name`.
Шаблон карточки лежит в самой группе (`SearchGroup.template`), поэтому партиал группы
не ветвится по типу объекта.

**Состояния страницы.** Пустой запрос поиск не выполняет: страница показывает форму
и подсказку, что можно искать. Непустой ввод, в котором не осталось слов (`!!!`), даёт
«ничего не найдено» **без** блока подсказок — сравнивать триграммами мусор нечего.

**«Возможно, вы искали».** До 5 подсказок (`SUGGESTION_LIMIT`) и только при полностью
пустой выдаче: триграммные запросы дороже полнотекстовых, а при результатах бесполезны.
Порог похожести — 0.3 (`SIMILARITY_THRESHOLD`), регистр приводится к нижнему с двух сторон
(`pg_trgm` регистрозависима). Кандидаты дедуплицируются по объекту: у человека подсказка
может прийти и по имени, и по варианту имени — остаётся наиболее похожий вариант.

**Приватность подсказок.** Сравниваются только безопасные поля: у команды и события —
название и город, у человека — `first_name` всегда, `last_name` и варианты имён
(`PersonName.value`) только при `name_visibility = full` (условие `Case/When`, а не фильтр:
человек с `first_name_only` должен остаться в подсказках по имени). Люди со скрытым именем
исключены вовсе. Триграммный индекс хранит «сырую» фамилию, поэтому правило живёт
в `services.py` и проверяется тестами.

**Публичность выдачи.** Поиск — публичная выдача: черновик не показывается никому, включая
автора и модератора. `get_visible_or_404` здесь не применяется: автор увидел бы свой
черновик по случайному запросу и не понял бы, почему у остальных его нет. Люди берутся
из `Person.public.published()` без `hidden`, фото — из `visible_photos()`.

**`noindex`.** Страница результатов закрыта от индексации (`noindex, follow`): адресов
с произвольным запросом в поиске быть не должно. Ссылки при этом обходятся — найденные
карточки ведут на настоящие страницы архива. `/search/` уже закрыт в `robots.txt`.

## Обработка фото

Подэтапы 3.1 (фундамент обработки) и 3.3 (Celery-пайплайн): файл принимается
и превращается в нормализованную версию для показа. Публичные страницы берут превью
из `display`, а не из оригинала; пайплайн идёт фоновой задачей и не задерживает запрос.

**Порядок операций фиксирован** (`apps/photos/services.py`):

```
оригинал (storage)
   │ extract_exif()                 # до транспонирования
   │ exif_transpose()               # Orientation из EXIF
   │ thumbnail до 2500 px           # рабочая копия против OOM
   │ apply_rotation(0/90/180/270)
   │ apply_crop(crop_data)
   │ make_display() → JPEG ≤2048, без EXIF
   ▼
display в storage, width/height, phash, exif, processing_status=processed
```

Нарушение порядка даёт сдвиг кадра на телефонах: координаты кропа приходят в системе
«как видит пользователь», то есть после EXIF-ориентации, и применённые к «сырым» пикселям
они вырежут не тот участок.

**Три слоя.** Разбор EXIF — `apps/photos/exif.py`, чистые функции (PIL in → PIL out) —
`apps/photos/processing.py`, пайплайн и работа с моделью — `apps/photos/services.py`.
`processing.py` не импортирует модели и настройки хранилища: это даёт быстрые unit-тесты
без базы и одну реализацию для команды, воркера и формы.

**`display` — единственный источник превью.** `thumbnail` (400 px) и `preview` (1280 px) —
это `ImageSpecField(source="display")`. Пользователь кроит и поворачивает кадр, и в галерее
он должен видеть результат, а не исходный файл. Фото без `display` показывает заглушку,
а не падает: `{% if photo.thumbnail %}` в карточке. `og:image` и JSON-LD тоже строятся
только от `preview` — откат на оригинал отправил бы в мессенджер файл с EXIF и GPS.

**Кроп — инструкция, а не новый оригинал.** `Photo.crop_data` — `JSONField`:
`{"version": 1, "x", "y", "width", "height", "rotate"}`. Пустой словарь — «без кропа»,
это нормальный путь, а не ошибка. Мусор в данных (не словарь, чужая версия, отсутствующие
координаты, кроп меньше 100 px) обрабатывается как «без кропа» с предупреждением в лог:
сервис обязан не падать на вводе из браузера. Координаты клампятся по границам изображения.

**EXIF по белому списку.** Хранятся только `Make`, `Model`, `Software`, `Artist`,
`Copyright`, `ImageDescription`, `XResolution`, `YResolution`, `ResolutionUnit`,
`Orientation` и параметры съёмки (`DateTimeOriginal`, `DateTimeDigitized`, `ExposureTime`,
`FNumber`, `ISOSpeedRatings`, `FocalLength`). **GPS IFD не читается вовсе** — домашний
адрес ветерана в JSONB был бы реальной утечкой. `Artist` и `Copyright` остаются: это
бесплатная подсказка модератору, а не проверка прав. Год берётся только из
`DateTimeOriginal` и только в диапазоне 1850 — текущий год (`taken_year()`); значение
идёт в поле формы, а не в базу: у скана бумажного снимка EXIF принадлежит сканеру.

**Лимиты** (в `apps/photos/processing.py`, кроме Django-специфичных):

| Параметр | Значение | Почему |
|---|---|---|
| `MAX_UPLOAD_BYTES` | 25 МБ | Скан A4 600 dpi в JPEG q90 — 12–18 МБ |
| `Image.MAX_IMAGE_PIXELS` | 60 Мпикс | 48 МП телефон + запас; скан A4 600 dpi — 35 Мпикс |
| `MIN_SIDE_PX` | 300 px | Меньше — не архивный снимок |
| `MAX_SIDE_PX` | 10 000 px | Защита от панорам 20000×100 |
| `WORK_COPY_MAX_SIDE` | 2500 px | Рабочая копия: 48 Мпикс в RGB — ~144 МБ на декодирование |
| `DISPLAY_MAX_SIDE` | 2048 px | Размер версии для показа (рабочая копия 2500 px) |
| `DATA_UPLOAD_MAX_NUMBER_FILES` | 12 | Задел под пакетную загрузку (10 + запас) |
| `CELERY_WORKER_CONCURRENCY` | 2 | Воркер по числу ядер падал бы по OOM на VPS с 4 ГБ |

**Имена файлов — UUID.** `photos/original/2026/10/<uuid>.jpg`, так же для `display`
и `processed`. Исходное имя не используется: оно бывает кириллическим, повторяется у разных
людей и раскрывает содержимое альбома. Имя автора хранится отдельно —
`Photo.original_filename` (для поиска в админке; при бэкфилле не восстанавливается).

**Перцептивный хеш.** DCT-II на `numpy` (без `scipy` и `imagehash`): 256 бит в hex,
64 символа (`PHASH_HEX_LENGTH`). Считается от `display`, потому что дубликаты ищутся
по тому, что видит человек. Битность поднята с 64 до 256 в 3.5: медиана расстояния
между разными фото выросла с 37 % до 41 %. `hamming_distance()` в Python; хеши разной
длины (старый 16-символьный и новый 64-символьный) считаются максимально далёкими —
XOR по ним дал бы случайное число бит. После смены алгоритма нужен
`uv run python manage.py photos_backfill --rehash`.

**Известное ограничение хеша:** монотонные цветовые заливки он не различает. У однотонной
картинки энергия DCT есть только в нулевой частоте, остальные биты получаются из шума
округления, и красная с синей заливкой дают 16 из 256 — меньше порога «вероятный
дубликат» (32). Порог не снижаем: пережатый JPEG того же снимка даёт до 40 из 256
и перестал бы находиться. Для архива ограничение не важно — заливок в нём нет,
а решение всё равно принимает человек.

**Ложные срабатывания на демо-базе — артефакт генератора.** Команда `seed_demo`
рисует все картинки по одному шаблону (сепийный градиент + рамка + подпись),
seed меняет только 500 точек зернистости. На демо-архиве 40 файлов
~4 % разных пар попадают в «вероятный дубликат» (расстояние ≤ 32 из 256);
пиксельная корреляция ближайших пар — 0,997–1,000. Это свойство генератора,
а не порога: между реальными разными снимками расстояние не меньше ~122.
Командные фотографии (одинаковая форма, одинаковый стадион) не дают ложных
срабатываний — разница в силуэтах, позах и количестве людей даёт расстояние
значительно больше 48 бит. «Похоже» — подсказка, а не приговор,
решение всегда принимает человек.

**Ошибка не выходит наружу.** Любое исключение (битый файл, отсутствующий оригинал,
превышение лимита пикселей) даёт `processing_status=failed` и короткий текст
в `processing_error`; стек уходит в лог через `logger.exception`. Иначе один битый файл
уронил бы проход бэкфилла.

**Бэкфилл.** `make photos-backfill` (или `manage.py photos_backfill`): по умолчанию берёт
фото с пустым `display` или пустым `phash`, флаги `--only-missing`, `--limit N`,
`--dry-run`. Флаг `--rehash` берёт все фото с `display`, включая те, у кого хеш уже есть:
он нужен после смены алгоритма или битности хеша, потому что старый хеш с новым несравним
(см. «Похожие фото»). Ошибка одного фото не прерывает проход, в конце — сводка «обработано /
пропущено / ошибок». Команда вызывает тот же `services.process_photo()`, что и обычная
обработка: второй реализации пайплайна быть не должно.

**Зависимости подэтапа.** `numpy` (BSD-3-Clause) — DCT для хеша; `pillow-heif`
(BSD-3-Clause) — регистрация HEIC в Pillow, иначе iPhone-снимки не открывались бы. HEIC
регистрируется в `PhotosConfig.ready()` под `try/except ImportError`: отсутствие пакета
не должно ломать проект. `opencv-python-headless` в 3.1 не ставится — ни одной операции,
которой он нужен, здесь нет (поворот, кроп, ресайз и DCT-хеш делаются на Pillow + numpy).
Вернётся вместе с автоуровнями/CLAHE после 3.6.

### Celery-пайплайн (3.3)

Обработка идёт фоновой задачей: запрос загрузки не ждёт, пока посчитается `display`
и перцептивный хеш. Человек сразу видит фото в кабинете со статусом «Обрабатывается»,
а результат появляется сам — кабинет закрыт `@never_cache`, и «Обновить» показывает
новое состояние.

```
браузер                    Django                    Celery worker
  │ шаг 1: файл             │                            │
  ├────────────────────────►│ PhotoFileForm              │
  │                         │  проверки файла, EXIF      │
  │                         │ Photo(draft, uploaded)     │
  │                         │ enqueue_photo_processing ──┼──► process_photo_task
  │ ◄── 302 на шаг 2        │                            │    processing
  │                         │                            │    exif_transpose →
  │ шаг 2: данные           │                            │    поворот → кроп → display
  ├────────────────────────►│ PhotoDetailsForm           │    width/height/phash
  │ ◄── 302 в кабинет       │                            │    processed | failed
```

**Одна точка постановки задачи.** `enqueue_photo_processing(photo)`
(`apps/photos/tasks.py`) вызывают только представление первого шага и действие админки
«Обработать заново». Представление не знает, как ставится задача: иначе один путь
обработки стал бы синхронным, а другой фоновым, и поведение зависело бы от того, откуда
пришёл запрос.

**Статусы `processing_status`.** `uploaded` (файл сохранён, задача поставлена) →
`processing` (задача начала работу) → `processed` (готово) или `failed` с коротким
текстом в `processing_error`. `processing` ставится в начале задачи, иначе фото
«залипло» бы в «Обрабатывается» навсегда после падения воркера, и никто не отличил бы
работающую обработку от брошенной. Запись идёт через `update()`, а не `save()`: служебная
пометка не должна попадать в историю и сдвигать `updated_at` (он идёт в `lastmod` карты
сайта).

**Ретраи — только на `StorageUnavailable`.** Временная недоступность хранилища
(MinIO/S3) — единственный случай, который повтор что-то исправит: битый файл и превышение
пикселей от повтора не изменятся. `max_retries=3`, пауза 60, 120, 240 секунд. После
исчерпания попыток задача пишет `failed` с понятным текстом, а не уходит в
`MaxRetriesExceededError`. Прочие исключения сразу дают `failed`: исключение наружу
не выходит, иначе задача повторялась бы бесконечно.

**Повторный запуск.** Задача молча выходит, если фото нет или оно удалено (за время
ожидания в очереди его могли убрать). Повторный `process_photo()` на живом фото
пересчитывает `display` — это нормальный путь для действия админки.

**Действие админки «Обработать заново».** Ставит задачу на выбранные фото и пишет,
сколько поставлено; удалённые пропускает. Это единственный способ починить фото, у
которого обработка упала или «залипла» после падения воркера: кнопки в кабинете автора
нет осознанно — автору достаточно правки данных, а пайплайн чинит модератор.

**Eager-режим.** При `CELERY_TASK_ALWAYS_EAGER` (dev и тесты) задача выполняется сразу
в текущем процессе: Redis для разработки не обязателен, а поведение остаётся тем же.
Тесты не требуют запущенного брокера — это закреплено в `tests/conftest.py`.

**Воркер в Docker Compose.** Сервис `worker` ждёт `minio` (`depends_on`): без хранилища
задача не может прочитать оригинал, и ретраи уходили бы впустую.

## Загрузка фото

Подэтапы 3.2 и 3.3: человек с бумажным альбомом загружает снимок, заполняет данные и видит
его в личном кабинете. Публикует фото модератор — как и команды.

**Загрузка в два шага.** Пока обе роли играла одна форма, выбранный файл терялся при ошибке
валидации, при уходе на создание команды и при возврате: `File` не переживает переход
на другую страницу. Теперь сначала сохраняется файл, потом заполняются данные — файл
в объекте, и второй шаг его уже не касается.

- `/photos/upload/` — первый шаг (только вошедшим): одно поле файла, превью и кнопка
  «Продолжить». Проверяется и сохраняется сразу, задача обработки ставится в очередь,
  человек получает 302 на второй шаг и сообщение «файл сохранён, фотография
  обрабатывается». В кабинет он не попадает: без данных о снимке фото в архиве
  бесполезно, а человек уже настроен их заполнить.
- `/photos/<pk>/edit/` — второй шаг и одновременно правка: подпись, год, команда
  и событие. Все поля необязательные — черновик нельзя блокировать,
  человек вернётся и дополнит позже. Одна страница на обе роли, потому что два маршрута
  с одинаковой формой разошлись бы в правилах доступа.
- **У фото один текст для человека — подпись.** «Заголовок» и «Дата съёмки» остались
  в модели и админке, но из пользовательских форм убраны: два текстовых поля об одном
  и том же ставили человека в тупик, а точная дата не влияла ни на фильтры, ни на
  навигацию (решение владельца 2026-12-06). Публичный текст строит
  `Photo.display_caption`: подпись, а если она пуста — прежний заголовок, поэтому старые
  снимки не теряют описание. Правило одно на страницу, карточку, SEO и микроразметку.
  «Дата съёмки» по-прежнему выводится на странице фото, если модератор внёс её
  в админке.
- Команда и событие вводятся **текстом** с подсказкой из нативного `<datalist>`, сервер
  резолвит введённое в объект: без JavaScript поле работает как обычный текст.
  Неоднозначное название (два «Соколы» в разных городах) не угадывается, а просит
  уточнить — фото не на той команде хуже пустого поля. `help_text` полей говорит прямо,
  что список берётся из архива, а рядом с ошибкой «не удалось найти» стоит ссылка
  «Создать команду «…»» с уже подставленным названием (`?name=` в форме команды).
  Та же ссылка есть для события; после создания человек возвращается на второй шаг
  с подставленным названием (`?team=<pk>` или `?event=<pk>`).
- **Выбранный файл можно снять.** У поля файла нет нативной очистки, поэтому под превью
  стоит кнопка «Убрать фото»: она обнуляет поле и отзывает `objectURL`. Кнопку показывает
  `photo-crop.js` вместе с кропером — без JavaScript её нет. Если браузер не умеет показать
  HEIC, картинка скрывается, но контейнер с кнопкой остаётся: иначе человек не понял бы,
  что файл выбран, и не смог бы его заменить.
- `/photos/mine/` — кабинет автора: свои фото с любым статусом, включая мягко удалённые,
  по 24 на страницу, со ссылкой «Изменить данные» на каждой карточке (кроме удалённых).
  Кнопка «Обновить» — обычная ссылка, страница закрыта `@never_cache`: статус меняют
  модератор и воркер, и устаревшая копия показывала бы «Обрабатывается» после публикации.
- `/rules/` — Правила сервиса: что публикуем, чего не публикуем, как пожаловаться.
  Отдельными пунктами — авторское право (жалоба `COPYRIGHT`) и право на изображение
  (жалоба `PRIVACY`). Ссылка стоит под кнопкой загрузки и в футере.

**Вкладки кабинета и уборка из списка (0.29.0, P3-23).** Список «Мои фото» рос без
фильтра: черновики, отклонённое, удалённое модератором и слитые дубликаты лежали вперемешку.
Пять вкладок `?tab=` делят список, ничего не скрывая по статусу, а автор может убрать
из списка то, что считает ошибочной загрузкой.

| Вкладка | Что показывает |
|---|---|
| Все | всё, кроме убранного автором |
| Опубликованы | `status=published`, `deleted_at` пусто, `processing_status=processed` |
| На проверке | черновик или ещё не обработанное фото |
| Не опубликованы | `rejected`, `hidden`, `deleted`, `failed` |
| Убранные | убранное автором |

«Не опубликованы» — не «Не прошли»: скрытое модератором и сломанное фото тоже не
опубликованы, а «не прошли» для них неточно. Раскладка согласована с `Photo.upload_state`,
«Не опубликованы» считается дополнением к двум другим вкладкам, поэтому их сумма равна
«Все» — это держит тест паритета на всех семи состояниях плашки. Правило отбора, счётчики
(один `aggregate` на пять вкладок) и право живут в `apps/photos/cabinet.py`; шаблон
получает готовую панель и не сравнивает статусы. Невалидный `?tab=` считается «Все»:
опечатка в ссылке не должна давать пустую страницу.

**Слово «архив» в кабинете не используется (0.29.2).** Вкладка «В архиве» читалась как
«заархивировано, не выложено» — то есть наоборот, а сообщение «Фото осталось в архиве»
для отклонённого фото прямо врало. Теперь три слова значат разное: **опубликовано** —
видно всем, **в списке** — про кабинет автора, **архив** — только проект целиком
(«Публичный архив SportMemo», «лет в архиве»).

**Уборка из списка — личное действие, а не решение модерации.** Признак живёт в отдельном
поле `Photo.cabinet_removed_at`, а не в `deleted_at` и не в `status`: на `deleted_at`
держатся `Photo.public`, `can_edit_photo`, `get_visible_or_404` и журнал `ModerationAction`,
и авторский флаг сделал бы уборку неотличимой от скрытия. Убирает и возвращает только
автор (`POST /photos/<pk>/remove/` и `POST /photos/<pk>/restore/`, через `post_action`),
посторонним — 404. Действие обратимо и архив не меняет: опубликованное фото остаётся
в публичной выдаче и открывается по ссылке, квота `uploads_today()` не возвращается.
Ссылка на карточке ставится только при `photo.is_page_available`: удалённое модератором
фото отдаёт 404 даже автору, а слитый дубликат — 301 на канон.

**Правило статуса — одна точка.** `initial_status_for(user)`
(`apps/moderation/services.py`) отдаёт `published` доверенному автору (`is_trusted`)
и `draft` остальным. Функцию вызывают три точки создания — фото, команда и событие, —
поэтому она живёт в `moderation`, а не в `photos`: разойдись правило по представлениям,
один путь публиковал бы сразу, а другой нет. Объект, опубликованный так, имеет пустые
`moderated_by` и `moderated_at`: решения модератора не было, и `publish()` не вызывается.
Признак «опубликовано без проверки» — свойство `StatusModel.is_auto_published`
(`status=published` и пустой `moderated_by`), по нему ветвятся письма модераторам
и будущий фильтр очереди. `is_trusted` не даёт прав модератора и наоборот.

**Право на правку — `can_edit_photo(user, photo)`.** Правит автор (`uploaded_by`) и
модератор. Объект берётся из `Photo.public`, поэтому удалённое фото не правит никто,
включая автора. Посторонним — **404, а не 403**: не раскрываем существование чужого
черновика (то же правило, что `can_edit` в каталоге). Правка **опубликованного** фото
статус не сбрасывает: аудит ведёт `django-simple-history`, а модератор проверяет
релевантность и качество заполнения, а не текст (P3-14). `display` при правке данных
не пересчитывается — заголовок, год и привязки не влияют на картинку. Кроп правится
только на первом шаге: перекроп загруженного фото отложен до P3-18.

**Плашки кабинета — семь состояний.** `Photo.upload_state` живёт в модели и возвращает
ключ, `upload_state_label` — переведённую подпись; шаблон ничего не сравнивает. Порядок
проверок идёт от самого сильного признака:

| Условие | Плашка |
|---|---|
| `deleted_at` заполнено | Удалено |
| `processing_status = failed` | Ошибка обработки |
| `processing_status` ∈ {`uploaded`, `processing`} | Обрабатывается |
| `status = published` | Опубликовано |
| `status = hidden` | Скрыто модератором |
| `status = rejected` | Отклонено |
| иначе (`draft`) | На проверке |

Удаление — признак, а не статус публикации, поэтому фото не исчезает из кабинета молча.
Рядом с плашками «Скрыто», «Отклонено» и «Удалено» выводится причина решения модератора,
рядом с «Ошибка обработки» — текст ошибки.

**Лимиты файла** (константы в `apps/photos/processing.py`, проверка —
`PhotoFileForm`):

| Параметр | Значение |
|---|---|
| `MAX_UPLOAD_BYTES` | 25 МБ |
| Форматы | JPEG, PNG, WebP, HEIC — по содержимому, расширение игнорируется |
| `MIN_SIDE_PX` | 300 px |
| `MAX_SIDE_PX` | 10 000 px |
| `Image.MAX_IMAGE_PIXELS` | 60 Мпикс (`DecompressionBombWarning` — отказ формы) |
| `DAILY_UPLOAD_LIMIT` | 50 фото за скользящие 24 часа |

Файл проверяется по порядку: размер, открытие через Pillow, формат по содержимому,
стороны, пиксели, полное декодирование (`load()`) — у обрезанного файла заголовок цел,
и без `load()` он упал бы уже после сохранения. Квота считается по менеджеру `objects`,
а не `public`: удалённое фото квоту не возвращает, иначе лимит обходился бы удалением.

**Год из EXIF — подсказка с сервера.** `PhotoFileForm` и так открывает и декодирует файл,
поэтому `extract_exif()` вызывается там же и результат пишется в `Photo.exif` при создании:
второго парсера EXIF в браузере нет (`exifr` из vendor удалён — 76 КБ ради одного поля
не нужны). Второй шаг берёт `taken_year(photo.exif)` как `initial` поля года, только если
год пуст, и рядом появляется подпись «Год взят из файла — проверьте, пожалуйста».
В базу без подтверждения человеком значение не попадает: у скана бумажного снимка EXIF
принадлежит сканеру. Предпросмотр кадра — `URL.createObjectURL` с обязательным
`revokeObjectURL` при замене файла. Без JavaScript форма работает целиком, только без
превью.

**Публичность.** Загруженное фото — черновик: его нет в галереях, карте сайта и поиске,
прямая ссылка отдаёт 404 всем, кроме автора и модератора. Формы шагов и кабинет закрыты
`noindex`; маршрут правки объявлен **до** `photos/<int:pk>/`, иначе страница фото
перехватила бы адрес.

## Коррекция кадра

Подэтап 3.4: человек сам решает, что попадёт в архив. Обрезка и поворот делаются
**до** загрузки, на первом шаге. Оригинал при этом не меняется ни на байт.

**Кроп — инструкция, а не файл.** В `Photo.crop_data` (JSONB) лежит рамка, а не картинка.
`display` вырезается из оригинала при каждом пересчёте, поэтому «Обработать заново»
в админке даёт другой кадр, не трогая исходник (инвариант № 4). Поле правится только
на первом шаге: перекроп загруженного фото требует отдать браузеру оригинал, а он сейчас
не отдаётся никому — это отдельная задача P3-18.

**Формат.** Версия 1:

```json
{
  "version": 1,
  "x": 1200, "y": 300, "width": 3600, "height": 2400,
  "rotate": 90,
  "source_width": 6000, "source_height": 4000
}
```

- координаты — в системе «как видит человек» (после EXIF-ориентации) и в **полном**
  размере кадра, не в размере холста и не в размере рабочей копии;
- `rotate` — только 0/90/180/270: произвольный угол оставил бы пустые треугольники;
- `source_width`/`source_height` — размер повёрнутого кадра. Сервер их не использует
  для расчётов (берёт реальный размер файла), они нужны рамке в админке;
- пустой словарь `{}` — «без кропа», обычный путь, а не ошибка.

**Правила живут в `normalize_crop_data()`** (`apps/photos/processing.py`): проверка типа
и версии, приведение к `int`, нормализация угла, клампинг по границам, отказ при стороне
меньше `MIN_CROP_SIDE` (100 px). Форма отдаёт её результат в `cleaned_data`, сервис
применяет к тому, что лежит в базе: данные могли прийти из админки или из старой версии.
Мусор — «без кропа» с предупреждением в лог, а не исключение: координаты приходят
из браузера.

**Почему координаты хранятся в полном размере.** `process_photo()` уменьшает копию
до `WORK_COPY_MAX_SIDE` (2500 px) до кропа, иначе 60 Мпикс не влезут в память. Браузер
присылает координаты оригинала, поэтому сервер пересчитывает их на рабочую копию
(`scale_crop_data()`, `factor = рабочая_ширина / source_width`). Если бы `crop_data`
хранил координаты копии, смена `WORK_COPY_MAX_SIDE` сдвинула бы все сохранённые кропы.

**Порядок операций фиксирован:** `exif_transpose` → поворот пользователя → кроп →
`display`. Координаты приходят в системе повёрнутого кадра, поэтому сервер поворачивает
до того, как резать. Нарушение порядка даёт сдвиг кадра на телефонах.

**EXIF нормализует браузер.** `createImageBitmap(file, {imageOrientation: "from-image"})`
разворачивает картинку по тегу, холст ужимается до `CROP_CANVAS_MAX_SIDE` (2000 px) ради
памяти мобильного браузера, координаты пересчитываются обратно в полный размер.
У Cropper `checkOrientation: false`: он не должен поворачивать кадр второй раз — иначе
координаты уедут на 90°.

**Без JavaScript.** Скрытое поле `crop_data` остаётся пустым, форма отправляется как
раньше, фото загружается целиком. `<noscript>`-подпись объясняет, что обрезать кадр можно
только с JavaScript, — иначе человек искал бы кнопку. HEIC, который браузер не декодирует,
показывается прежним превью с пояснением: отправку это не блокирует.

**Рамка в админке.** Readonly-поле `crop_overlay` рисует оригинал с затемнением вокруг
рамки (`format_html` с инлайн-стилями, без отдельного шаблона). Браузер применяет
EXIF-ориентацию к `<img>` сам, поэтому проценты считаются от транспонированного кадра;
рамка повёрнутого фото пересчитывается обратно. При зеркальной ориентации (2/4/5/7)
появляется приписка о неточности: отражение по процентам не выразить. Фото без кропа
и запись без `source_width` дают подпись, а не пустой блок.

**Проверки на трёх сторонах.** Браузер ограничивает рамку кадром (Cropper), форма даёт
понятное сообщение (`MIN_CROP_SIDE`, клампинг), сервис — страховка для данных из админки.


**Возврат после создания команды.** Рядом с полем команды стоит ссылка «Создать команду»
с `next` на второй шаг; `team_create` проверяет `next` через
`url_has_allowed_host_and_scheme` (только свой хост), поэтому открытого редиректа нет.

## Похожие фото

Подэтап 3.5: модератор открывает фото в админке и видит, что такой снимок в архиве уже
есть. Автоматического слияния нет — только подсказка с расстоянием Хэмминга: дубликат
это или два разных кадра, решает человек (инвариант № 5).

**Где это в интерфейсе.** На карточке фото в админке, в блоке «Производные», стоит ссылка
«Показать похожие фото» (`/admin/photos/photo/<pk>/similar/`). Счётчика «найдено N» рядом
нет осознанно: он стоил бы прохода по пулу кандидатов при каждом открытии карточки, а
карточку модератор открывает часто. В строке каждого кандидата стоит кнопка «Слить в это
фото» (см. «Слияние дубликатов»).

**256 бит, а не 64.** Хеш считается на DCT 64×64 с блоком низких частот 16×16 — это
64 hex-символа (`PHASH_HEX_LENGTH`). На 64 битах замеры показали, что разные фото
расходятся в среднем на 24 бита (37 %), а однотонная красная и однотонная синяя заливки —
всего на 6 из 64, то есть попадают в «вероятный дубликат». На 256 битах медиана «разных»
стала 104 (41 %), доля ложных пар упала с 3 из 15 до 1 из 66. Цена — DCT 64×64 вместо
32×32 (доли миллисекунды на фото) и 64 символа в поле вместо 16. Поле в базе уже было
`CharField(max_length=64)`, поэтому миграции не понадобилось.

**Пороги — подсказка, а не приговор** (`apps/photos/similar.py`):

| Константа | Значение | Доля от 256 | Подпись |
|---|---|---|---|
| `LIKELY_DUPLICATE_DISTANCE` | 32 | 12,5 % | «вероятный дубликат» |
| `SIMILAR_DISTANCE_MAX` | 48 | 18,8 % | «похоже» |
| `SIMILAR_LIMIT` | 20 | — | сколько кандидатов показываем |
| `CANDIDATE_POOL_LIMIT` | 5000 | — | сколько фото просматриваем в Python |

Откуда числа: то же фото в другом масштабе, после повторного JPEG, с другой яркостью
или контрастом укладывается в 40 бит из 256, кроп 1 % по краям — в 16. Порог 48 накрывает
все варианты «того же снимка», кроме заметного перекропа, а разные фото начинаются
с медианы 104 — запас почти двукратный. Функция `similarity_label(distance)` живёт рядом
с порогами: шаблон не сравнивает числа, он печатает готовую подпись. Страница всегда
показывает расстояние числом — модератор видит, насколько подсказка близка к порогу.

**Отбор кандидатов до расчёта.** Расстояние Хэмминга не выразить в SQL: хеш лежит
hex-строкой, XOR считается в Python. Поэтому выборка сужается заранее: тот же вид спорта,
не удалённые, не само фото, только хеши нужной длины, при известном годе — окно ±5 лет
плюс фото без года (год заполнен далеко не у всех, и дубликат без года иначе не нашёлся бы).
`Photo.public` не используется: черновик и скрытое фото — законные кандидаты, дубликат
могли загрузить дважды и оба оставить черновиками. Статус кандидата показывается на
странице плашкой.

Пул ограничен `CANDIDATE_POOL_LIMIT` последних по `created_at`; при превышении в лог
пишется предупреждение — часть архива осталась непроверенной, и это лучше, чем страница,
которая тянет весь архив в память. Замер на 10 000 строк: `similar_photos()` — 0,16 с,
страница — 0,28 с.

**`similar_photos()` — единственная точка входа** (`apps/photos/similar.py`). Ей пользуются
страница админки и будущая проверка при загрузке: второй реализации отбора быть не должно,
иначе страница и загрузка отвечали бы по-разному. Страница ничего не меняет и не пишет
в `ModerationAction`: просмотр — не решение модератора.

**`--rehash` после смены алгоритма обязателен.** `hamming_distance()` при разной длине
хешей возвращает «бесконечно далеко» (длину большего хеша в битах), а не случайное число:
XOR по 16-символьному и 64-символьному хешам дал бы мусор. Поэтому старые хеши сами
в кандидаты не попадут, и без пересчёта ни одно загруженное раньше фото не найдёт себе
дубликат. Для демо-архива это одна команда, для боевой базы — пункт чек-листа деплоя:

```bash
uv run python manage.py photos_backfill --rehash
```

Флаг пересчитывает хеши у всех фото с `display`, включая те, у кого `phash` уже есть;
без флага поведение команды не меняется. `--dry-run` работает и с `--rehash`.

**Ограничение, которое порогом не лечится.** Монотонные цветовые заливки хеш не различает
(см. выше): красная и синяя дают 16 из 256 при любом размере и сжатии. Для фотоархива это
не дефект — заливок в нём нет, а подпись остаётся подсказкой. Повороты на 90/180/270
тоже не находятся: понадобятся четыре хеша на фото — это P3-19 в бэклоге. EXIF-ориентацию
телефонных снимков это не заменяет: она уже нормализуется в пайплайне.

## Слияние дубликатов

Подэтап 3.6: дубликат не удаляется, а сливается в канон. Фотографиями делятся
в мессенджерах, и старая ссылка не должна вести на мёртвую страницу — она отдаёт **301**
на канон (`RedirectToCanonical` в `apps/core/shortcuts.py`, флаг `follow_merged`
у `get_visible_or_404`). Канон-черновик, удалённый канон и битая цепочка дают 404:
редиректить некуда. Команды, события и люди по-прежнему отдают 404 — флаг выключен
по умолчанию.

**Цепочки запрещены.** `MergeableModel.get_canonical()` резолвит цель до канона,
`merge_into()` делает это до всех проверок: слияние в уже слитое перенесло бы связи
туда, откуда их никто не достанет. Цикл и превышение глубины дают `None` и
предупреждение в лог, страница — 404, без зависания. Кандидатов в админке отдаёт
хук `merge_candidates()`: не слитые и не удалённые, у фото — ещё и только того же вида
спорта. Тем же queryset проверяется POST, поэтому подделанный запрос фильтр не обойдёт.

**Что переезжает в канон:**

| Объект | Как |
|---|---|
| `PhotoPerson` | по одной с проверкой `(photo, person)`: массовый `update()` уронил бы `UniqueConstraint` и потерял бы остальные отметки; команда отметки переносится, а отметки без команды закрепляются за основной командой источника, если у канона основная другая |
| `Comment`, `Report` | одним `update()` по `content_type`/`object_id` |
| `views_count` | складывается через `update()`, без записи в историю |
| `Person.avatar` | переводится на канон, иначе главное фото человека стало бы битой ссылкой |
| `source`, `year`, `team`, `event`, `taken_date` | заполняются только пустые у канона |
| `title`, `caption` | не трогаются: текст дубликата остаётся в истории |

**Команда отметки при слиянии.** Отметка переносится вместе со своей командой
(`PhotoPerson.team`). Если у отметки канона на том же фото команда пуста, а у дубля
указана, команда переходит к канону; ручное значение у канона важнее. Отметки без
команды значат основную команду снимка, поэтому при разных основных командах они
закрепляются за основной источника до переноса дополнительных команд. После переноса
отметка с командой, которой у канона нет или которая стала его основной, получает
`NULL`: эффективная команда всегда остаётся среди команд снимка.

**Что не переезжает и почему.** `ModerationAction` — журнал фиксирует решение
по конкретному объекту, и переписывать его значит терять аудит (у команд так же).
Производные поля (`display`, `phash`, ширина и высота, `crop_data`, `exif`) описывают
свой оригинал: подставить чужой `display` под свой `original` значит соврать и в админке
(рамка кропа), и в публичной карточке. Нет `display` у канона — модератор жмёт
«Обработать заново». Файлы слитого фото остаются на месте: сборка мусора — P3-11.

**Где это в интерфейсе.** Действие «Слить дубликаты в один объект» в списке фото
открывает страницу выбора цели; на странице похожих в строке каждого кандидата стоит
кнопка «Слить в это фото» — обычная POST-форма, работающая без JavaScript. Решение
записывается в `ModerationAction(MERGE)`, как и слияние команд, людей и событий.
Кабинет автора показывает слитое фото как «Удалено»: `upload_state` уже так работает.

## Команды

```bash
make help          # список всех команд
make install       # установить зависимости (uv sync)
make lint          # проверка кода и форматирования (ruff)
make format        # форматирование (ruff format)
make test          # тесты (pytest, параллельно, с переиспользованием БД)
make test-fresh    # тесты со свежей тестовой БД (после новых миграций)
make test-cov      # тесты с покрытием (coverage.xml для SonarCloud)
make run           # сервер разработки
make migrate       # применить миграции
make migrations    # создать миграции
make shell         # Django shell
make superuser     # создать суперпользователя
make collectstatic # собрать статику
make seed-demo     # создать демо-данные для разработки
make seed-demo-flush # удалить демо-данные и их файлы
make search-reindex  # пересчитать поисковый индекс архива
make photos-backfill # обработать фото без версии для показа и хеша
make photos-previews # пересобрать отсутствующие превью (--all — все)
make messages / compile / i18n  # извлечь и скомпилировать переводы
make up / down / restart / build / rebuild  # Docker Compose
make logs / ps     # логи и статус локальных сервисов
make backup        # сделать бэкап вручную
make restore-check # проверить восстановление из последнего дампа (только стейдж)
make stage-deploy / stage-ps / stage-logs / stage-shell / stage-restart
make plan-list / plan-dry / plan-step / plan-from / plan-all  # шаги плана
```

`make` не пробрасывает флаги цели, поэтому `--rehash` вызывается напрямую:
`uv run python manage.py photos_backfill --rehash`.

## Тесты

```bash
make test
```

Покрытие считает `pytest-cov`: `make test-cov` пишет `coverage.xml`, а CI
отправляет его в SonarCloud. Настройки покрытия живут в `[tool.coverage.*]`
в `pyproject.toml`, область анализа и путь к отчёту — в `sonar-project.properties`.

3358 тестов. Тесты лежат в `tests/` по областям: схема и инварианты, публичные выборки,
аккаунты и согласия, фото и обработка (EXIF, ориентация, кроп, `display`, перцептивный
хеш, слияние дубликатов), загрузка и кабинет, комментарии и жалобы, модерация (очереди,
область, доверие, дайджест, заявки «это я»), каталог (фильтры, состав, люди), поиск,
SEO и микроразметка, этап 6 (дополнение сведений, люди и команды на фото, «Помогите
опознать», правка и портрет человека, список людей), инфраструктура (стейдж, бэкапы,
почта, юридический контур). Тесты поиска и PostgreSQL-специфичные помечены `skipif`
по вендору базы.

Тесты используют PostgreSQL (в CI — сервис `postgres:17`), файловое хранилище вместо MinIO
и временный каталог для медиа.

**Локализация в тестах.** Каталоги `locale/*/django.mo` компилируются `make i18n`
и лежат в репозитории — иначе тесты и деплой остались бы без переводов.

## Разработка

Стиль кода задаёт `ruff` (конфигурация в `pyproject.toml`): **88 символов** для кода и **79** для
комментариев и docstrings — как в Django, с соблюдением PEP 8 для документации. `make lint`
проверяет и правила, и форматирование; `make format` приводит код к стилю.

Перед коммитом: `make lint && make test`. Перед коммитом также применяется навык
[semver-checker](.agents/skills/semver-checker/SKILL.md) — версия живёт в `pyproject.toml`,
после её изменения нужно выполнить `uv lock`.

Сообщения коммитов пишутся **на простом английском**, понятном не носителю языка: короткие
предложения, простые слова, без идиом. Тело коммита объясняет, **почему** сделано изменение.
Подробнее — в [KODA.md](KODA.md) (раздел «Язык общения»).

### Пошаговое выполнение плана

Подэтап из 10–14 шагов не влезает в одну сессию агента: история растёт, и в какой-то момент
сессия встаёт с сообщением о лимите запросов. Скрипт `.koda/scripts/run-plan.sh` выполняет
план **по одному шагу на сессию**: каждый шаг — отдельный процесс `koda -p`, поэтому контекст
начинается с чистого листа, а после шага остаётся коммит — точка отката.

```bash
make plan-list PLAN=.koda/plans/photo-processing-3.2-photo-upload.md   # что в плане
make plan-dry  PLAN=.koda/plans/photo-processing-3.2-photo-upload.md   # что будет выполнено
make plan-step PLAN=.koda/plans/photo-processing-3.2-photo-upload.md STEP=1
make plan-all  PLAN=.koda/plans/photo-processing-3.2-photo-upload.md BRANCH=feature/photo-upload
```

Модель задаётся переменной `PLAN_MODEL` (по умолчанию `koda-pro`); уровень рассуждений
берётся из `settings.json` — `low` для `koda-pro`, `medium` для `koda-base`. Исключение:
`PLAN_MODEL=koda-base make plan-all PLAN=...`.

Правила, которые скрипт проверяет сам:

- работа идёт только в ветке, отличной от `master` (`--branch` создаёт её от `master`);
- рабочее дерево перед стартом чистое, а правки, похожие на оборванный шаг, скрипт
  сохраняет сам (см. ниже); `ALLOW_DIRTY=1` (`--allow-dirty`) отключает эту проверку
  и работает поверх незакоммиченных правок;
- шаг без коммита считается провалом, цикл останавливается — план не разойдётся с кодом;
- коммит, в котором изменён только файл плана, считается провалом — кроме шагов,
  у которых в плане написано «Файлы: —»: организационному шагу (создать ветку,
  прогнать проверки) менять нечего, и отметка `[x]` — его законный результат;
- `[x]` в плане ставится только после коммита; если агент забыл, скрипт отметит сам;
- переписанная история (`git reset` внутри сессии) ловится проверкой предка;
- `git push` скрипт не делает никогда.

**Если сессия оборвалась.** Случай из практики: сессия завершилась с кодом 0, `[x]` в план
уже поставлен, а коммита нет — сработал лимит запросов модели. Второй случай: квота кончилась
до отметки, и в дереве остались правки шага без коммита.

Оба разбираются автоматически. При следующем запуске скрипт находит оборванный шаг — по
отметке `[x]` без коммита или по списку файлов шага из плана — сохраняет его правки
отдельным коммитом `step N: keep the work left by the interrupted session` и снимает `[x]`.
Шаг остаётся невыполненным и берётся заново. Файлы, которых нет в списке шага (миграция,
перевод), тоже попадают в этот коммит — сессия часто не успевает дописать план, — но
скрипт печатает их списком, чтобы было видно, что сохранено.

Так же разбирается хвост успешного шага: если агент закоммитил основную работу и забыл
часть правок, они уходят в коммит `step N: keep the work left after the step`, и следующий
шаг начинается с чистого дерева.

Отключить автоспасение — `NO_RESCUE=1` (`--no-rescue`): тогда скрипт печатает правки
и останавливается, а решение остаётся за человеком. Флаг `RESCUE=1` (`--rescue`) сохранён
для старых команд: автоспасение теперь поведение по умолчанию.

```bash
make plan-all PLAN=.koda/plans/photo-processing-3.6-photo-merge.md \
              BRANCH=feature/photo-merge
```

Если единственной правкой была отметка `[x]`, снимать нечего и коммита не будет — шаг просто
возвращается в очередь.

**Два лимита, которые легко перепутать.** `maxTurnRequests` в `~/.kodacli/settings.json` —
это предел запросов к модели **на один ход агента** (по умолчанию 100). Его повышение делает
один ход длиннее, но не спасает от лимита провайдера: обрыв по квоте приходит ответом `403`
и завершает процесс с кодом 0, поэтому скрипт видел «успех» без коммита. `maxSessionTurns` —
сколько ходов хранить в сессии, к обрыву отношения не имеет.

Надёжнее ограничивать не запросы, а ходы: скрипт передаёт `--max-turns` (по умолчанию 200,
меняется через `MAX_TURNS=`). Агент останавливается сам, успевает закоммитить и отчитаться,
а не обрывается на середине. `--show-usage` печатает расход в лог прогона.

Ревью — **после всего подэтапа**, а не после каждого шага: `git log --oneline master..HEAD`
и `git diff master...HEAD --stat`. Откат к любому шагу — `git reset --hard <sha>`.
Логи прогонов пишутся в `.koda/logs/` (в git не попадают).

## Документация

- [`KODA.md`](KODA.md) — правила проекта (русский), для сессий Koda CLI
- [`AGENTS.md`](AGENTS.md) — те же правила (английский), для внешних агентов и контрибьюторов
- [`.koda/plans/`](.koda/plans/) — планы этапов: мастер-планы
  [`foundation-and-data-model.md`](.koda/plans/foundation-and-data-model.md) (1),
  [`public-archive.md`](.koda/plans/public-archive.md) (2),
  [`photo-processing.md`](.koda/plans/photo-processing.md) (3),
  [`moderation-ui.md`](.koda/plans/moderation-ui.md) (4),
  [`mobile-legal-deploy.md`](.koda/plans/mobile-legal-deploy.md) (5),
  [`community-contribution.md`](.koda/plans/community-contribution.md) (6) и планы подэтапов
- [`.koda/backlog.md`](.koda/backlog.md) — бэклог задач и инфраструктурные риски

## Лицензия

Все права защищены. Материалы архива принадлежат их правообладателям.
