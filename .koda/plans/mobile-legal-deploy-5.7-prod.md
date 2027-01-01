# SportMemo — подэтап 5.7: прод

**Статус:** план составлен 2027-01-02; код готов в ветке `feature/prod-deploy`
(шаги 1–9), впереди шаг 10 (проверки и коммит версии) и действия владельца.
**Место в этапе 5:** последний блокирующий подэтап перед публичным запуском.
Идёт после 5.6; улучшения 5.8–5.13 его не блокируют.
**Связанные документы:** [`mobile-legal-deploy.md`](mobile-legal-deploy.md) (мастер-план),
[`mobile-legal-deploy-5.3-stage.md`](mobile-legal-deploy-5.3-stage.md) (стейдж, репетиция деплоя),
[`mobile-legal-deploy-5.4-backups.md`](mobile-legal-deploy-5.4-backups.md) (бэкапы и алерт),
[`mobile-legal-deploy-5.5-legal.md`](mobile-legal-deploy-5.5-legal.md) (юридический контур),
[`mobile-legal-deploy-5.6-account-deletion.md`](mobile-legal-deploy-5.6-account-deletion.md),
[`../backlog.md`](../backlog.md), [`../../KODA.md`](../../KODA.md).

> **Для новой сессии.** Прод поднимается на общем сервере `taskman-prod`
> (45.155.204.194) рядом с TaskMan, Lex и radio_andrews. Там уже работает nginx
> на 80/443 с шестью сайтами и системный PostgreSQL на `127.0.0.1:5432`.
> Любая ошибка в нашем конфиге nginx или перерасход памяти может уронить чужие
> проекты, поэтому все операции с сервером идут осторожно: `nginx -t` до `reload`,
> лимиты памяти на каждый контейнер, swap 2 ГБ.
>
> **Секретов в план и в git не попадает.** Значения, помеченные `<…>`,
> владелец берёт из своих консолей; команды подставляют их переменными.
>
> **Порядок такой:** сначала код и документация (шаги 1–10, ветка
> `feature/prod-deploy`), потом действия владельца (раздел 4), потом деплой.
> Действия владельца без кода бессмысленны, а код без них не поднимется.

---

## 1. Цель и границы

**Цель.** Сайт на `https://sportmemo.ru` под HTTPS, в российском облаке,
рядом с чужими проектами и без угрозы для них: свои контейнеры с лимитами
памяти, свой PostgreSQL без публикации портов, статика с манифестом,
бэкапы в бакет Cloud.ru и расписание таймеров.

**Что входит:**

- **swap 2 ГБ** на прод-сервере (сейчас 0): Pillow на 60 Мпикс даёт пик
  памяти, и без swap OOM-киллер убьёт соседний контейнер;
- `docker-compose.prod.yml`: `gunicorn -w 2 --max-requests 500` вместо
  `runserver`, `mem_limit` для каждого сервиса, `CELERY_WORKER_CONCURRENCY=1`,
  `--max-tasks-per-child=50` (утечки Pillow), свой `postgres:17-alpine` без
  публикации портов, порт `127.0.0.1:8005`;
- `USE_S3=True`: два бакета Yandex Object Storage (публичный для превью,
  приватный для оригиналов), настройка в `.env` и в `rclone` (P5-13);
- nginx-эталон прода в репозитории: `client_max_body_size 30m`,
  `X-Forwarded-Proto`, `gzip_static`, раздача статики, редирект `www` →
  `sportmemo.ru`, HSTS `max-age=86400` без `includeSubDomains` и `preload`;
- сертификат Let's Encrypt на `sportmemo.ru` и `www.sportmemo.ru`;
- `collectstatic` в сборке образа плюс проверка манифеста в деплое (P5-14);
- скрипт `scripts/deploy-prod.sh` и цель `make deploy` с рабочей машины;
- бэкапы на проде: `rclone` с remote `yandex` (источник медиа) и `cloudru`
  (приёмник), systemd-таймеры `backup` и `digest`, cron `reports_escalate`;
- чек-лист деплоя `scripts/deploy.md` и раздел «Прод» в README;
- два состояния прода: **закрытый** (сайт поднят, но `NOINDEX_ALL=True`,
  `SIGNUP_OPEN=False`, `LEGAL_DRAFT=True`) и **открытый** (после юриста
  и подачи уведомления в РКН).

**Что не входит:**

- PWA, иконки, service worker — это 5.8; мониторинг и алерты — 5.10;
  форма обратной связи — 5.11; Telegram-бот — 5.12;
- **перенос данных со стейджа и демо-архив на проде**: на прод попадают только
  настоящие данные владельца, демо-данные не переносятся;
- выделенный сервер, второй VPS, k8s — решение владельца: прод остаётся
  на текущем VPS;
- автообновление образа, CI-деплой — деплой запускается руками;
- проверка восстановления на живой прод-базе (`BACKUP_ALLOW_RESTORE_CHECK`
  на проде не ставится); восстановление проверено на стейдже в 5.4;
- перевод юридических текстов и утверждение их юристом — это 5.5 и владелец.

**Два состояния прода (это важно для чек-листа и для кода):**

| | Этап A: закрытый деплой | Этап B: открытие сайта |
|---|---|---|
| Когда | сразу после реализации 5.7 | после юриста и уведомления РКН |
| `NOINDEX_ALL` | `True` — поисковики сайт не видят | `False` — robots и sitemap открыты |
| `SIGNUP_OPEN` | `False` — регистрация закрыта | `True` — регистрация открыта |
| `LEGAL_DRAFT` | `True` — баннер «черновик» | `False` — документы действующие |
| Кто переключает | владелец, правка `.env` | владелец, после ворот 5.5 |

Пока не выполнены оба условия этапа B (утверждённые тексты и поданное
уведомление РКН), сайт остаётся закрытым. Это не осторожность, а требование
152-ФЗ: согласие под документом с пометкой «черновик» не является
информированным, а первая реальная обработка ПДн требует уведомления.

---

## 2. Решения

### 2.1 Прод — на `taskman-prod`, отдельный проект compose `sportmemo`

Сервер `taskman-prod` (45.155.204.194, Cloud.ru): 2 vCPU, 3.9 ГБ RAM,
диск 29 ГБ (свободно 16 ГБ на 2026-11-02), nginx 80/443, системный
PostgreSQL на `127.0.0.1:5432`, занятые порты 8000, 8001, 8002, 8004, 5001.
SportMemo берёт **8005**, каталог `~/sportmemo`, имя проекта compose
`sportmemo` (контейнеры `sportmemo-web-1` и т. д.). Изоляция от соседей:
своя сеть compose, свои тома, `mem_limit`, порт только на loopback.

### 2.2 `docker-compose.prod.yml` — самодостаточный, без `-f docker-compose.yml`

Как у стейджа: наследование не умеет убрать `minio`, а на проде `USE_S3=True`
и MinIO не нужен. Цена — дублирование блоков; при изменении сервисов
правьте и `docker-compose.yml`, и `docker-compose.prod.yml`
(и `docker-compose.stage.yml`).

### 2.3 `USE_S3=True`, два бакета Yandex Object Storage

- публичный бакет (по умолчанию `sportmemo`) — `display`, `preview`,
  `thumbnail`, логотипы, `avatar_preview`: чтение без подписи, адрес стабильный;
- приватный бакет (по умолчанию `sportmemo-private`) — `original` и
  `processed`: только подписанная ссылка на час.

Имена бакетов в Yandex Object Storage глобально уникальны. Если `sportmemo`
занято — взять свободные (`sportmemo-media`, `sportmemo-originals`) и
поменять `S3_BUCKET`, `S3_PRIVATE_BUCKET` в `.env` и имена в `rclone.conf`.
Код от имён не зависит.

### 2.4 Swap 2 ГБ — обязательно

Pillow на снимке 48–60 Мпикс занимает ~150–300 МБ пиком. Без swap на 3.9 ГБ
памяти ядро при нехватке убьёт самый крупный процесс — им может оказаться
соседний проект. С swap наш контейнер упрётся в `mem_limit` и перезапустится
сам, а соседи останутся живы. Файл `/swapfile` 2 ГБ, строка в `/etc/fstab`,
`swappiness` не меняем (минимум вмешательства в чужой сервер).

### 2.5 HSTS — в nginx, короткий срок

`add_header Strict-Transport-Security "max-age=86400" always;` в основном
server-блоке. Без `includeSubDomains` (поддомен `stage.sportmemo.ru` живёт
на другом сервере) и без `preload` (из списка preload домен вынимается
месяцами). Срок сутки: при ошибке браузеры забудут HSTS через день, а не
через год. Заголовок в nginx, а не в Django: статику отдаёт nginx напрямую,
и `SecurityMiddleware` до неё не доходит. Расширять срок — отдельным решением,
когда сайт поработает.

### 2.6 `collectstatic` — в образе, в деплое и с проверкой манифеста (P5-14)

`CompressedManifestStaticFilesStorage` при `DEBUG=False` без манифеста отдаёт
500 на любом `{% static %}`. Закрываем дыру в трёх местах:

1. `RUN python manage.py collectstatic --noinput` в `Dockerfile` после
   `COPY . .` — образ самодостаточен, манифест есть в образе;
2. шаг `collectstatic --noinput` в `scripts/deploy-prod.sh` пишет статику
   в смонтированный `./staticfiles` на хост (nginx читает её с хоста);
3. проверка `test -s staticfiles/staticfiles.json` в скрипте деплоя:
   пустой или отсутствующий манифест останавливает деплой до запуска `web`.

Сборка образа при этом идёт с дефолтами (`DEBUG=False`, `USE_S3=False`,
`.env` в контекст не попадает — `.dockerignore`), а `collectstatic` не
обращается ни к БД, ни к S3.

### 2.7 Деплой-скрипт `scripts/deploy-prod.sh`, цель `make deploy`

По образцу `deploy-stage.sh`, отличия:

- не правит домен `Site` (data-миграция ставит `sportmemo.ru`, так и нужно);
- не монтирует и не чистит `media/` (медиа в S3), создаёт только `staticfiles/`;
- вызывает `manage.py check --deploy` **до** запуска `web`: ошибка проверки
  (например, `accounts.E001` — открытая регистрация с черновиком) останавливает
  деплой, а два ожидаемых предупреждения (`security.W004` — HSTS,
  `security.W008` — SSL-редирект) код возврата не меняют, потому что оба
  живут в nginx;
- в конце печатает `free -h` и `df -h` — для ворот по соседям.

### 2.8 `Makefile`: `deploy` и цели прода

`deploy` — с рабочей машины: `ssh taskman-prod 'cd ~/sportmemo && git fetch
origin && git switch master && git pull --ff-only && ./scripts/deploy-prod.sh'`.
Плюс `prod-ps`, `prod-logs`, `prod-shell`, `prod-restart` (с `PROD_DC :=
docker compose -f docker-compose.prod.yml`). `prod-restart` делает `up -d
web worker`, а не `restart`: `restart` не перечитывает `.env`, и смена
`LEGAL_DRAFT`/`SIGNUP_OPEN`/`NOINDEX_ALL` не подхватилась бы.

### 2.9 `CELERY_WORKER_CONCURRENCY` читается из env

Сейчас в `config/settings.py` это константа `2`, а `docker-compose.stage.yml`
передаёт env `CELERY_WORKER_CONCURRENCY: "1"` — переменная мёртвая (на стейдже
её спасает флаг `--concurrency=1` в команде). В 5.7 ставим
`env.int("CELERY_WORKER_CONCURRENCY", default=2)`: env работает, флаг в команде
остаётся как явная настройка воркера.

### 2.10 Ротация логов и очистка — узкими командами, не `system prune`

`docker-compose.prod.yml`: `json-file`, `max-size: "10m"`, `max-file: "3"`.
В деплое — `docker builder prune -af` (в `trap ... EXIT`, как на стейдже)
и `docker image prune -f` (только untagged). `docker system prune -a` на
общем сервере **запрещён**: он сносит образы и остановленные контейнеры
соседей — на стейдже так уже пропал `lex-lex:latest`. Чек-лист деплоя
мастер-плана говорит «docker system prune» — в плане это заменено на две
узкие команды с объяснением.

### 2.11 Два таймера и один cron на проде

- `sportmemo-backup.service` + `.timer` — ежедневно 03:30 UTC, `Persistent=true`;
- `sportmemo-digest.service` + `.timer` — ежедневно 06:00 UTC (09:00 МСК);
- `/etc/cron.d/sportmemo-reports` — раз в сутки `reports_escalate` через
  `docker compose -f docker-compose.prod.yml exec -T web` (в README сейчас
  строка без `-f` — она бы искала проект `sportmemo-stage` и печатала ошибку;
  исправляется в шаге 8). Лог — в `~/sportmemo/backups/reports-escalate.log`:
  cron работает от `abo` и в `/var/log` писать не может.

Для `digest` и `reports_escalate` на хосте нужен `uv` (в `~/.local/bin`),
поэтому владелец ставит его без sudo и делает `uv sync --frozen`.

### 2.12 Бэкапы на проде — ветка S3 → S3, уже написанная в `backup.sh`

В `scripts/backup.sh` уже есть ветка `USE_S3=True`: оригиналы копируются
из `yandex:<S3_PRIVATE_BUCKET>` в `cloudru:<BACKUP_BUCKET>/originals/`,
публичные — в `public/`. На момент 5.4 бакетов Yandex не было, ветка не
проверялась — проверяется здесь. На проде:

```
BACKUP_COMPOSE_FILE=docker-compose.prod.yml
BACKUP_RCLONE_REMOTE=cloudru
BACKUP_BUCKET=sportmemo-backup
RCLONE_BIN=/home/abo/.local/bin/rclone
TELEGRAM_PROXY=http://89.125.130.69:8888
```

`BACKUP_ALLOW_RESTORE_CHECK` на проде **не задаётся**. В `rclone.conf` два
remote: `cloudru` (приёмник) и `yandex` (источник медиа).

### 2.13 `www` → `sportmemo.ru` — 301 в nginx

Канонический адрес один: `https://sportmemo.ru`. Сертификат выпускается на
два имени (`sportmemo.ru`, `www.sportmemo.ru`), оба прописаны в
`ALLOWED_HOSTS` и `CSRF_TRUSTED_ORIGINS`, а `www` отдаёт 301 на канон.
Так `canonical`, `og:url` и ссылки в письмах не раздваиваются.

### 2.14 `check --deploy` — в деплое, два предупреждения ожидаемы

Проверено локально при `DEBUG=False`: `manage.py check --deploy` даёт ровно
два предупреждения — `security.W004` (не задан `SECURE_HSTS_SECONDS`) и
`security.W008` (не задан `SECURE_SSL_REDIRECT`). Оба закрыты nginx-эталоном
(заголовок HSTS и редирект http → https), поэтому оставляем их
предупреждениями и не глушим. Ошибок быть не должно; `accounts.E001`
(регистрация открыта при черновике) — как раз та ошибка, которая должна
остановить деплой.

---

## 3. Что выяснено при планировании

### 3.1 Состояние прода (из мастер-плана, перепроверить в шаге 1)

Замерено 2026-11-02; с тех пор могло измениться (соседи обновлялись):

- Ubuntu 22.04.5, **2 vCPU, 3.9 ГБ RAM, swap 0**, диск 29 ГБ, свободно 16 ГБ;
- 8 контейнеров, занято ~1.3 ГБ, load 0.36;
- nginx 80/443 (6 сайтов), certbot есть, HSTS у соседей не настроен;
- системный PostgreSQL слушает `127.0.0.1:5432` — наш `db` порт не публикует;
- заняты 8000, 8001, 8002, 8004, 5001; **8005** — наш (перепроверить!);
- `pg_dump` и `gpg` есть, `rclone` и `age` нет; `uv` на хосте, скорее всего,
  нет (для таймеров ставим);
- SSH: алиас `taskman-prod`, порт 22222, `sudo` без пароля.

### 3.2 Что уже готово в коде (не делать заново)

| Что | Где | Статус |
|---|---|---|
| `SECURE_PROXY_SSL_HEADER`, secure-cookie при `DEBUG=False` | `config/settings.py` | есть |
| `CACHES` на Redis при `DEBUG=False`, `KEY_PREFIX`, `TIMEOUT=None` | `config/settings.py` | есть |
| Два хранилища S3 (`default` без подписи, `originals` подписанный) | `config/settings.py` | есть (5.2) |
| `SPORTMEMO_SIGNUP_OPEN`, `SPORTMEMO_NOINDEX_ALL`, `LEGAL_DRAFT`, `accounts.E001` | settings + `apps/accounts/checks.py` | есть (5.3, 5.5) |
| `NoindexAllMiddleware`, `robots.txt` без `Sitemap` при `NOINDEX_ALL` | `apps/core` | есть (5.3) |
| Домен `sportmemo.ru` в `Site` data-миграцией | `apps/core/migrations/0003_site_domain.py` | есть |
| Расширение `pg_trgm` миграцией | `apps/search/migrations/0001_pg_trgm.py` | есть (выполняется от суперпользователя кластера) |
| `/healthz/` (приложение + БД) | `apps/core/views.py` | есть |
| `scripts/deploy-stage.sh` — образец деплоя | `scripts/` | есть (5.3) |
| Прод-ветка бэкапа медиа S3 → S3 | `scripts/backup.sh` | написана, не проверена на проде |
| `systemd`-юниты backup и digest | `scripts/systemd/` | есть (5.4, 5.13) |
| `manage.py moderation_digest`, `reports_escalate` | `apps/moderation/management/commands/` | есть |
| Дайджест и мгновенные письма только о жалобах | `apps/moderation/digest.py` | есть (5.13) |
| `collectstatic` в образе | `Dockerfile` | **нет — P5-14** |
| `docker-compose.prod.yml`, nginx прода, `deploy-prod.sh`, цель `deploy` | — | **нет — это 5.7** |

### 3.3 Го́тчи и ловушки

- **`ports: 5432:5432` в dev-файле** конфликтует с системным PostgreSQL.
  В прод-файле портов у `db` и `redis` нет вовсе.
- **Порт 8005** мог быть занят соседом за два месяца. Шаг 1 проверяет
  `sudo ss -tlnp | grep :8005`; если занят — взять следующий свободный
  (8006) и поправить `docker-compose.prod.yml` и nginx.
- **`nginx -t` до `reload`.** Невалидный конфиг на диске уронит все сайты
  при перезагрузке; `reload` не уронит работающий процесс, но если
  `nginx -t` красный — не делать `reload` вовсе. `restart` не использовать.
- **`certbot --webroot`, не `--nginx`.** Плагин правит конфигурацию сам и
  завёл бы второй server-блок с тем же `server_name`.
- **Сертификат ссылается на файл, которого нет.** Сначала bootstrap-конфиг
  (только HTTP + `acme-challenge`), потом `certbot certonly`, потом полный
  конфиг. Иначе `nginx -t` падает на `BIO_new_file() failed`.
- **`Host` в проверке `/healthz/`.** `ALLOWED_HOSTS` содержит только домен;
  запрос на `127.0.0.1` без `Host: sportmemo.ru` получает 400.
- **`X-Forwarded-Proto` обязателен.** При `DEBUG=False` включён
  `SECURE_PROXY_SSL_HEADER`; без заголовка Django считает запрос http,
  и `SESSION_COOKIE_SECURE`/`CSRF_COOKIE_SECURE` ломают вход и формы.
- **`client_max_body_size 30m`.** Дефолт 1 МБ при лимите файла 25 МБ —
  первая же загрузка с телефона получила бы 413.
- **`gzip_static on` и `gzip_types` в конфиге сайта.** В системном
  `nginx.conf` типы закомментированы; без них статика уходит несжатой
  (232 КБ вместо 31 КБ).
- **`http2` в `listen` явно.** Протокол работает «по наследству» от соседей
  на том же порту и исчезнет молча, когда соседа уберут.
- **`chmod -R o+rX staticfiles` до запуска `web`.** nginx работает от
  `www-data` и читает файлы с хоста; контейнер создаёт их от `appuser`.
- **Bind-mount создаётся от root, если каталога нет.** `mkdir -p staticfiles`
  до первого запуска (владелец, раздел 4.4).
- **`.env` нельзя исполнять через `source`** (`DEFAULT_FROM_EMAIL=SportMemo
  <info@…>` — редирект ввода). Скрипты читают построчно.
- **`restart` не перечитывает `.env`.** После правки `.env` — `up -d web
  worker` (или `make prod-restart`).
- **`~/.local/bin` не в PATH неинтерактивной ssh-сессии.** В `.env` —
  `RCLONE_BIN=/home/abo/.local/bin/rclone`; в юнитах PATH задан явно.
- **`TELEGRAM_PROXY` только на проде.** Tinyproxy на стейдже пускает один
  прод-IP; со стейджа он отвечает 403.
- **`image prune -a` и `system prune -a` запрещены** — снесут образы соседей.
- **`S3_ENDPOINT` обязателен при `USE_S3=True`** — `settings.py` читает его
  без дефолта; compose подставляет `https://storage.yandexcloud.net`.
- **Имена бакетов глобально уникальны** — проверить занятость `sportmemo`
  и `sportmemo-private` в консоли Yandex; при занятости взять свободные.
- **Пароль БД в URL.** `POSTGRES_PASSWORD` генерировать `openssl rand -hex 16`:
  hex-символы не ломают `DATABASE_URL`, а `@`, `/`, `#` в пароле сломали бы.
- **Демо-данные не переносить.** На проде не запускать `seed_demo`; проверка
  в чек-листе — до первой загрузки таблицы команд, событий и фото пусты.
- **`CREATE EXTENSION pg_trgm`** выполняется миграцией `search/0001` от
  `POSTGRES_USER` (он суперпользователь своего кластера). Проверка —
  `SELECT extname FROM pg_extension`; ручной шаг не нужен, но проверить надо.
- **Cron пишет от `abo`** — в `/var/log` прав нет, лог в `backups/`.
- **`collectstatic` в образе** выполняется без `.env` (`.dockerignore`),
  поэтому `USE_S3=False` и `DEBUG=False` — это нормально: команда не ходит
  ни в БД, ни в S3.

### 3.4 Yandex Object Storage: что нужно знать

- Endpoint S3 API: `https://storage.yandexcloud.net`, регион `ru-central1`.
- Два бакета: публичный (чтение объектов всем) и приватный (никакого
  публичного доступа).
- Доступ — сервисный аккаунт в каталоге Yandex Cloud с ролью `storage.editor`
  (чтение, запись, удаление объектов; управление бакетами не нужно) и его
  **статический ключ** (`key_id`, `secret`). Секрет показывается один раз.
- Для `rclone` — remote `yandex` с тем же ключом: `type = s3`,
  `provider = Yandex`, `endpoint`, `region`.
- Политика публичного бакета включается в консоли (права доступа →
  публичный доступ на чтение объектов); приватный — не включается никогда.
- Приложение пишет в бакеты само: `display`/`preview`/`thumbnail`/логотипы —
  в публичный, `original`/`processed` — в приватный. Политику не задаём
  в коде: она на бакете (решение 5.2).

### 3.5 Чего нельзя проверить на стейдже (проверяется только на проде)

- **S3-ветку бэкапа** (источник `yandex` → приёмник `cloudru`);
- **доставку алерта через tinyproxy с прод-IP** (на стейдже прямой путь);
- **`dmarc=pass` для письма, отправленного с прода** (открытый пункт 5.1);
- **соседство по памяти и диску** под реальной нагрузкой;
- **регистрацию с реальным адресом** (только на этапе B, после РКН).

---

## 4. Действия владельца — пошагово и простыми словами

Всё, что требует пароля, консоли провайдера или DNS-панели. Агент эти шаги
не выполняет и не может. Каждый шаг устроен одинаково: **зачем** (простыми
словами), **что делать** (команды), **как убедиться**, что получилось.

### 4.0 Кто что делает

| Этап | Агент | Владелец |
|---|---|---|
| Код и тесты | шаги 1–10, ветка, коммит | утвердить план |
| DNS | — | A-записи `sportmemo.ru` и `www` (§4.1) |
| Яндекс Облако | — | сервисный аккаунт, бакеты, ключ (§4.2) |
| Сервер | шаг 1 — замеры | клон, `uv`, `rclone`, `.env`, swap (§4.4) |
| nginx и сертификат | эталоны в репозитории | `sudo cp`, `certbot`, `reload` (§4.5) |
| Деплой | `scripts/deploy-prod.sh` | `make deploy` (§4.6) |
| Проверки | команды из §4.7 | загрузка тестового фото, письмо (§4.7) |
| Бэкапы и расписания | скрипты и юниты | `sudo cp`, `enable --now`, cron (§4.8) |
| Открытие сайта | — | `.env` + перезапуск (§4.9) |
| Ворота | — | проверить соседей (§4.10) |

### 4.1 DNS: направить домен на сервер

**Зачем.** A-запись — это как строка в адресной книге интернета: браузер
спрашивает у DNS, где живёт `sportmemo.ru`, и получает IP сервера. Пока
записи нет, домен ведёт в никуда, и сертификат выпустить нельзя: Let's
Encrypt стучится на домен и должен попасть именно на наш сервер.

**Что делать.** В панели регистратора (R01, NS `ns1/ns2.r01.ru`) добавить
две A-записи:

| Хост | Тип | Значение |
|---|---|---|
| пустое поле (корень зоны; `@` R01 не принимает) | A | `45.155.204.194` |
| `www` | A | `45.155.204.194` |

TTL — по умолчанию. Записи `MX`, `TXT` (SPF, DMARC, DKIM) **не трогать**:
почта уже работает, и менять её в этом шаге не нужно.

**Как убедиться** (с рабочей машины, через 5–30 минут):

```bash
dig +short A sportmemo.ru @8.8.8.8      # 45.155.204.194
dig +short A www.sportmemo.ru @8.8.8.8  # 45.155.204.194
```

Если пусто — подождать (TTL) и повторить. Сертификат без этого не
выпустится.

### 4.2 Яндекс Облако: два бакета и ключ

**Зачем.** Бакет — это папка в облачном хранилище. В **публичном** лежат
картинки для страниц: их должен видеть любой посетитель, и адрес должен
быть постоянным (без подписи, иначе `og:image` в мессенджерах ломается).
В **приватном** лежат оригиналы снимков: их не должен получить никто, кроме
нашего сервера, поэтому ссылка на них подписывается на час. Если перепутать
бакеты, оригиналы с EXIF (и, возможно, GPS) окажутся в открытом доступе.

**Что делать.**

1. Войти в консоль Yandex Cloud, создать (или выбрать) каталог `sportmemo`.
2. **Сервисный аккаунт:** «Identity and Access Management → Сервисные
   аккаунты → Создать». Имя `sportmemo-storage`, роль — **`storage.editor`**
   на каталог. Это право читать, писать и удалять объекты; управлять
   бакетами и правами аккаунт не сможет.
3. **Бакеты:** «Object Storage → Бакеты → Создать».
   - `sportmemo` — публичный. В настройках доступа включить **публичный
     доступ на чтение объектов** (политика `public-read` на `GetObject`).
   - `sportmemo-private` — приватный. Публичный доступ **не включать**
     (никаких политик чтения).
   - Если имя `sportmemo` занято другим пользователем Yandex Cloud, взять
     свободные (например, `sportmemo-media` и `sportmemo-originals`) и
     записать их в `.env` и `rclone.conf`.
4. **Статический ключ:** «Сервисные аккаунты → `sportmemo-storage` →
   Создать новый ключ → Статический ключ доступа». Сохранить `key_id` и
   `secret` — секрет показывается один раз, второй раз его не восстановить.
5. Записать значения в `.env` прода (шаблон — §4.4): `S3_ACCESS_KEY`,
   `S3_SECRET_KEY`, `S3_BUCKET`, `S3_PRIVATE_BUCKET`.
6. Настроить `rclone` на сервере (шаг §4.4): remote `yandex` с тем же ключом.

**Как убедиться** (на сервере, после §4.4):

```bash
rclone lsf yandex:sportmemo-private   # пусто, без ошибки — доступ есть
rclone lsf yandex:sportmemo           # пусто, без ошибки
curl -sI https://storage.yandexcloud.net/sportmemo/   # 403/404 — норма:
# публичный доступ на чтение объектов не значит, что можно листать список
```

После первого деплоя и загрузки фото проверить, что превью открывается по
обычной ссылке, а оригинал — только по подписанной (это в §4.7).

### 4.3 Telegram-алерт: проверить отправку с прода

**Зачем.** Если бэкап не сделается, владелец должен узнать в тот же день,
а не через полгода. Бот и чат SportMemo уже заведены в 5.4; на проде нужны
те же значения, но с прод-сервера `api.telegram.org` закрыт ТСПУ, поэтому
запрос идёт через tinyproxy на стейдже (он пускает только прод-IP).

**Что делать.** В `.env` прода (§4.4) записать `TELEGRAM_BOT_TOKEN`,
`TELEGRAM_CHAT_ID` и `TELEGRAM_PROXY=http://89.125.130.69:8888`. Проверить
отправку с сервера:

```bash
curl -sS --max-time 15 --proxy http://89.125.130.69:8888 \
  "https://api.telegram.org/bot<TOKEN>/sendMessage" \
  -d chat_id=<CHAT_ID> -d text="SportMemo прод: проверка алерта"
```

Ожидание: `{"ok":true,...}` и сообщение в чате. Без прокси с прода запрос
не пройдёт — это нормально.

### 4.4 Подготовка сервера: код, `.env`, swap

**Зачем.** Сервер пока не знает про SportMemo: нет каталога, нет
зависимостей, нет секретов. Swap — страховочный диск для памяти (решение 2.4).
`uv` нужен таймерам дайджеста и эскалации, `rclone` — бэкапам.

Выполнять по SSH от `abo` (`ssh taskman-prod`); где нужен `sudo` — он без
пароля.

**1. Проверить, что порт 8005 свободен:**

```bash
sudo ss -tlnp | grep ':8005' || echo "8005 свободен"
```

Если занят — взять следующий свободный (например, 8006), сообщить агенту:
порт правится в `docker-compose.prod.yml` и nginx-эталоне.

**2. Клонировать репозиторий:**

```bash
ls ~/sportmemo 2>/dev/null && echo "УЖЕ ЕСТЬ — проверить!" || \
  git clone https://github.com/Onoiro/sportmemo.git ~/sportmemo
cd ~/sportmemo && git branch --show-current   # master
```

**3. Поставить `uv` без sudo** (ставит один бинарник в `~/.local/bin`):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
~/.local/bin/uv --version
cd ~/sportmemo && ~/.local/bin/uv sync --frozen
```

`uv` сам скачает нужный Python 3.12 (в `.python-version`), это нормально.
`uv sync` нужен для таймеров, которые запускают `manage.py` на хосте.

**4. Поставить `rclone` без sudo** (как в 5.4, §4.3):

```bash
cd /tmp
curl -O https://downloads.rclone.org/rclone-current-linux-amd64.zip
unzip -o rclone-current-linux-amd64.zip
mkdir -p ~/.local/bin
cp rclone-*-linux-amd64/rclone ~/.local/bin/
chmod +x ~/.local/bin/rclone
~/.local/bin/rclone version
```

**5. Создать `~/.config/rclone/rclone.conf`** (права `600`): два remote —
`cloudru` (бэкап, параметры из 5.4 §4.4) и новый `yandex`:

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
access_key_id = <key_id из §4.2>
secret_access_key = <secret из §4.2>
endpoint = https://storage.yandexcloud.net
region = ru-central1
```

```bash
chmod 600 ~/.config/rclone/rclone.conf
~/.local/bin/rclone lsf cloudru:sportmemo-backup
~/.local/bin/rclone lsf yandex:sportmemo-private
```

**6. Создать `.env`** в `~/sportmemo/.env`, права `600`. Значения в `<…>`
владелец подставляет свои; секреты генерируются командами:

```bash
cd ~/sportmemo
touch .env && chmod 600 .env
openssl rand -hex 32   # SECRET_KEY
openssl rand -hex 16   # POSTGRES_PASSWORD
```

Не копировать `.env.example`: там `DEBUG=True` и dev-значения, и
забытая строка дала бы отладочный режим на проде.

```dotenv
# --- Django ---
DEBUG=False
# openssl rand -hex 32
SECRET_KEY=<сгенерировать>
ALLOWED_HOSTS=sportmemo.ru,www.sportmemo.ru
CSRF_TRUSTED_ORIGINS=https://sportmemo.ru,https://www.sportmemo.ru
DJANGO_LANGUAGE_CODE=ru

# --- Режимы до открытия сайта (этап A) ---
# Регистрация закрыта: до подачи уведомления в РКН и утверждения текстов.
SIGNUP_OPEN=False
# Пока сайт не открыт, закрыт от индексации: X-Robots-Tag и Disallow: /.
NOINDEX_ALL=True
# Тексты у юриста: страницы помечены «черновик» и закрыты от индексации.
LEGAL_DRAFT=True
LEGAL_OPERATOR_NAME=<ФИО оператора ПДн>

# --- База данных (имена сервисов compose: db, redis) ---
POSTGRES_DB=sportmemo
POSTGRES_USER=sportmemo
# openssl rand -hex 16
POSTGRES_PASSWORD=<пароль_бд>
REDIS_URL=redis://redis:6379/0
CACHE_URL=redis://redis:6379/1

# --- Хранилище: Yandex Object Storage, два бакета ---
USE_S3=True
S3_ENDPOINT=https://storage.yandexcloud.net
S3_REGION=ru-central1
S3_USE_SSL=True
S3_ACCESS_KEY=<key_id>
S3_SECRET_KEY=<secret>
S3_BUCKET=sportmemo
S3_PRIVATE_BUCKET=sportmemo-private

# --- Почта (Yandex Cloud Postbox) ---
EMAIL_HOST=postbox.cloud.yandex.net
EMAIL_PORT=465
EMAIL_USE_SSL=True
EMAIL_TIMEOUT=10
# Идентификатор API-ключа сервисного аккаунта postbox-user, НЕ адрес ящика.
EMAIL_HOST_USER=<идентификатор ключа>
# Секретная часть API-ключа, НЕ пароль от ящика.
EMAIL_HOST_PASSWORD=<секрет ключа>
DEFAULT_FROM_EMAIL=SportMemo <info@sportmemo.ru>
CONTACT_EMAIL=info@sportmemo.ru

# --- Логи ---
LOG_LEVEL=INFO

# --- Бэкапы ---
TELEGRAM_BOT_TOKEN=<токен>
TELEGRAM_CHAT_ID=<чат>
# С прода api.telegram.org закрыт ТСПУ: алерт идёт через tinyproxy на стейдже.
TELEGRAM_PROXY=http://89.125.130.69:8888
BACKUP_COMPOSE_FILE=docker-compose.prod.yml
BACKUP_RCLONE_REMOTE=cloudru
BACKUP_BUCKET=sportmemo-backup
BACKUP_KEEP_LOCAL=7
BACKUP_RETENTION_DAYS=30
RCLONE_BIN=/home/abo/.local/bin/rclone
```

Проверка: `grep -c "=" ~/sportmemo/.env` (много строк), `ls -l .env`
(`-rw-------`), `grep '^SECRET_KEY=' .env | cut -d= -f2 | wc -c` (длина
больше 50 — иначе `check --deploy` ругнётся `security.W009`).

**7. Создать swap 2 ГБ:**

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h        # в строке Swap должно быть 2.0Gi
cat /proc/swaps  # /swapfile ... 2097148
```

**8. Создать каталог статики до первого деплоя:**

```bash
mkdir -p ~/sportmemo/staticfiles
```

Зачем: отсутствующий bind-mount Docker создаст от `root`, и `appuser`
(uid 1000) не смог бы писать туда `collectstatic`.

### 4.5 nginx и сертификат

**Зачем.** Nginx — «входная дверь» сервера: он принимает HTTPS на 443 и
передаёт запросы нашему приложению на `127.0.0.1:8005`. Сертификат
Let's Encrypt — бесплатный; certbot кладёт в каталог сайта файл-проверку,
Let's Encrypt читает его по HTTP и убеждается, что домен наш. На сервере
уже шесть сайтов, поэтому порядок «сначала проверка конфига, потом reload»
обязателен: `restart` уронил бы соседей на секунду, а невалидный конфиг
на диске — насовсем при следующей перезагрузке.

**Шаг 1. Bootstrap-конфиг (только HTTP, пока нет сертификата):**

```bash
sudo cp ~/sportmemo/docker/nginx/sportmemo-bootstrap.conf \
         /etc/nginx/conf.d/sportmemo.ru.conf
sudo nginx -t && sudo systemctl reload nginx
```

**Шаг 2. Выпустить сертификат на два имени:**

```bash
sudo certbot certonly --webroot -w /home/abo/sportmemo \
     -d sportmemo.ru -d www.sportmemo.ru \
     --non-interactive --agree-tos -m info@sportmemo.ru
sudo ls /etc/letsencrypt/live/sportmemo.ru/
```

Ожидание: `fullchain.pem`, `privkey.pem`. Если `certbot` ругается, что не
может скачать проверку, — проверить §4.1 (DNS ещё не разошёлся) и что
`www-data` может пройти по пути `/home/abo` (на стейдже это работало:
`/home/abo` — 711).

**Шаг 3. Полный конфиг с TLS:**

```bash
sudo cp ~/sportmemo/docker/nginx/sportmemo.conf \
         /etc/nginx/conf.d/sportmemo.ru.conf
sudo nginx -t && sudo systemctl reload nginx
```

**Как убедиться** (с рабочей машины, до деплоя сайта):

```bash
curl -sI http://sportmemo.ru | head -3         # 301 на https://sportmemo.ru
curl -sI http://www.sportmemo.ru | head -3     # 301 на https://sportmemo.ru
curl -sI https://www.sportmemo.ru | head -3    # 301 на https://sportmemo.ru
curl -sI https://sportmemo.ru | head -3        # 502 — сайт ещё не поднят, это норма
curl -sI https://sportmemo.ru | grep -i strict # Strict-Transport-Security: max-age=86400
```

После деплоя `https://sportmemo.ru` должен отвечать 200.

### 4.6 Первый деплой

**Зачем.** Скрипт собирает образ на сервере, применяет миграции, собирает
статику, поднимает контейнеры и проверяет, что приложение и БД отвечают.
Запускать сборку лучше в спокойное время: она на пару минут нагружает
2 vCPU и делит их с соседями.

**Что делать** (с рабочей машины, из репозитория):

```bash
make deploy
```

Скрипт делает: проверка ветки `master` → чистка кеша сборки → проверка
места → `build` → `db`/`redis` → `migrate` → `check --deploy` →
`collectstatic` → проверка `staticfiles.json` → права → `web`/`worker` →
ожидание `/healthz/` до 30 с → `image prune -f` → `free -h`, `df -h`, `ps`.

**Ожидание:** в конце четыре контейнера в состоянии `Up`
(`sportmemo-db-1`, `sportmemo-redis-1`, `sportmemo-web-1`,
`sportmemo-worker-1`), `/healthz/` ответил. Если скрипт упал — он печатает
хвост логов `web`; смотреть `make prod-logs`.

**Создать суперпользователя** (по ssh, один раз; регистрация закрыта):

```bash
cd ~/sportmemo
docker compose -f docker-compose.prod.yml run --rm web \
  python manage.py createsuperuser
```

### 4.7 Проверки после деплоя

**Зачем.** «Контейнер запущен» не значит «сайт работает». Проверяем всё,
что не проверяется на стейдже: HTTPS, заголовки, S3, почту, поиск.

| Что | Команда / действие | Ожидание |
|---|---|---|
| HTTPS | `curl -sI https://sportmemo.ru` | `200`, `Strict-Transport-Security: max-age=86400` |
| www | `curl -sI https://www.sportmemo.ru` | `301` на `https://sportmemo.ru` |
| noindex (этап A) | `curl -sI https://sportmemo.ru` | `X-Robots-Tag: noindex, nofollow` |
| healthz | `curl -s https://sportmemo.ru/healthz/` | `{"app": "ok", "db": "ok"}` |
| robots (этап A) | `curl -s https://sportmemo.ru/robots.txt` | `Disallow: /`, без `Sitemap:` |
| регистрация | `curl -s https://sportmemo.ru/accounts/signup/ \| grep -c "закрыта"` | `1` |
| статика | `curl -sI https://sportmemo.ru/static/css/sportmemo.<hash>.css` | `200`, `text/css`; с `Accept-Encoding: gzip` — `content-encoding: gzip` |
| конфиг | `docker compose -f docker-compose.prod.yml run --rm web python manage.py check --deploy` | без ошибок; два предупреждения W004/W008 — норма |
| домен Site | `… shell -c "from django.contrib.sites.models import Site; print(Site.objects.get(pk=1).domain)"` | `sportmemo.ru` |
| pg_trgm | `… exec -T db psql -U sportmemo -d sportmemo -c "select extname from pg_extension where extname='pg_trgm';"` | одна строка `pg_trgm` |
| демо-данные | `… shell -c "from apps.catalog.models import Team, Event; from apps.photos.models import Photo; print(Team.objects.count(), Event.objects.count(), Photo.objects.count())"` | `0 0 0` (или первое настоящее фото) |
| почта | `… run --rm web python manage.py mail_check <личный адрес>` | письмо пришло; в заголовках `spf=pass`, `dkim=pass`, `dmarc=pass` |
| S3 | войти суперпользователем, загрузить один снимок | в админке фото `processed`; `display`/`preview` открываются по обычной ссылке (в адресе нет `X-Amz-`/`Signature`); `og:image` — тот же стабильный адрес |
| поиск | найти загруженный снимок через `/search/` | находит |
| просмотр | открыть страницу фото и лайтбокс | картинка `display` открывается, оригинал не отдаётся |

Проверочный снимок: лучше сразу загрузить настоящий снимок владельца (он
и станет началом архива). Если снимок был только тестовым — после проверки
скрыть его в админке и удалить файлы из обоих бакетов (`rclone delete`
по конкретным путям), чтобы на проде не осталось мусора. Демо-архив
`seed_demo` не запускать.

Результат проверки почты записать в план 5.1 (открытый пункт «dmarc=pass
с прода») и в README.

### 4.8 Бэкапы и расписания на проде

**Зачем.** Потеря сервера не должна означать потерю архива. Бэкап делает
`scripts/backup.sh`: дамп БД в бакет Cloud.ru и копия медиа из бакетов
Yandex в тот же бакет Cloud.ru. Таймеры — это «будильники» systemd: бэкап
в 03:30 UTC, дайджест в 06:00 UTC, эскалация уточнений — cron.

**1. Проверить конфигурацию бэкапа:**

```bash
cd ~/sportmemo
./scripts/backup.sh --dry-run
```

Ожидание: план шагов без ошибок; в шаге `media` — два `rclone copy`
(`yandex:<S3_PRIVATE_BUCKET>` → `cloudru:sportmemo-backup/originals/`
и `yandex:<S3_BUCKET>` → `cloudru:sportmemo-backup/public/`).

**2. Прогнать один раз вручную:**

```bash
./scripts/backup.sh
```

Ожидание: `OK: dump=… media=… exit=0`; в Cloud.ru появился дамп в `db/`
и медиа в `originals/` и `public/`:

```bash
~/.local/bin/rclone lsf cloudru:sportmemo-backup/db/
~/.local/bin/rclone lsf cloudru:sportmemo-backup/originals/ | head
```

**3. Поставить таймеры бэкапа и дайджеста:**

```bash
sudo cp scripts/systemd/sportmemo-backup.service /etc/systemd/system/
sudo cp scripts/systemd/sportmemo-backup.timer /etc/systemd/system/
sudo cp scripts/systemd/sportmemo-digest.service /etc/systemd/system/
sudo cp scripts/systemd/sportmemo-digest.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sportmemo-backup.timer sportmemo-digest.timer
systemctl list-timers 'sportmemo-*'
```

Проверить запуск бэкапа через systemd:

```bash
sudo systemctl start sportmemo-backup.service
journalctl -u sportmemo-backup.service -n 30 --no-pager
```

**4. Поставить cron эскалации уточнений** (файл `/etc/cron.d/sportmemo-reports`,
владелец — `root`, команда от `abo`):

```cron
30 4 * * * abo cd /home/abo/sportmemo && docker compose -f docker-compose.prod.yml exec -T web python manage.py reports_escalate >> /home/abo/sportmemo/backups/reports-escalate.log 2>&1
```

```bash
sudo tee /etc/cron.d/sportmemo-reports >/dev/null <<'EOF'
30 4 * * * abo cd /home/abo/sportmemo && docker compose -f docker-compose.prod.yml exec -T web python manage.py reports_escalate >> /home/abo/sportmemo/backups/reports-escalate.log 2>&1
EOF
sudo chmod 644 /etc/cron.d/sportmemo-reports
```

`-f docker-compose.prod.yml` обязателен: без него compose ищет проект по
имени каталога и не находит контейнеров. Лог в `backups/` — потому что
`abo` не может писать в `/var/log`.

**5. Проверить алерт** — командой из §4.3 (или временно неверным токеном
в отдельном вызове `curl`, не правя `.env`).

### 4.9 Открытие сайта (этап B — только после юриста и РКН)

**Зачем.** Пока `LEGAL_DRAFT=True` и `NOINDEX_ALL=True`, сайт закрыт от
поисковиков, юридические страницы помечены «черновик», а регистрация
закрыта. Открыть можно только когда выполнены оба условия: юрист утвердил
тексты, уведомление в РКН подано. Это не техническое действие, а решение
владельца с юридическими последствиями.

**Что делать** (на сервере, в `~/sportmemo/.env`):

1. Записать:
   ```dotenv
   LEGAL_OPERATOR_NAME=<ФИО оператора>
   PRIVACY_POLICY_VERSION=<дата утверждения>
   TERMS_VERSION=<дата утверждения>
   CONSENT_PD_VERSION=<дата утверждения>
   LEGAL_DRAFT=False
   SIGNUP_OPEN=True
   NOINDEX_ALL=False
   ```
2. Пересоздать контейнеры (не `restart` — он не перечитывает `.env`):
   ```bash
   make prod-restart      # с рабочей машины
   # или на сервере:
   docker compose -f docker-compose.prod.yml up -d web worker
   ```
3. Проверить:
   ```bash
   docker compose -f docker-compose.prod.yml run --rm web \
     python manage.py check --deploy          # ошибок нет
   curl -s https://sportmemo.ru/robots.txt    # Sitemap: https://sportmemo.ru/sitemap.xml
   curl -sI https://sportmemo.ru              # нет X-Robots-Tag: noindex
   curl -s https://sportmemo.ru/privacy/ | grep -c "черновик"   # 0
   ```
4. Тестовая регистрация своим адресом: письмо с подтверждением пришло,
   ссылка работает, вход работает. После проверки аккаунт можно оставить
   (владелец) или анонимизировать через `/accounts/delete/`.
5. Записать номер и дату уведомления РКН в план 5.5 и в README.

### 4.10 Ворота и откат

**Ворота** (после деплоя, в тот же день):

```bash
# соседи живы
curl -sI https://taskman.tech | head -1
curl -sI https://lextr.ru | head -1
curl -sI https://andrews.2-way.ru | head -1

# все контейнеры на сервере подняты
docker ps --format 'table {{.Names}}\t{{.Status}}'

# память и диск не в красной зоне
free -h          # used < 3.0Gi, swap почти пуст
df -h /          # свободно > 5Gi
```

Если сосед не отвечает или память/диск в красной зоне — остановить наши
контейнеры (`docker compose -f docker-compose.prod.yml down`), разобраться,
пересмотреть лимиты. Наши контейнеры в `mem_limit`, поэтому первыми
должны падать они, а не соседи.

**Откат:**

- сайт сломан — `docker compose -f docker-compose.prod.yml down` (порт 8005
  освобождён, соседи не затронуты), затем исправить и задеплоить;
- nginx-конфиг сломался — `sudo rm /etc/nginx/conf.d/sportmemo.ru.conf`,
  `sudo nginx -t && sudo systemctl reload nginx`; сайт пропадёт, соседи
  останутся;
- проблема с памятью — сначала `docker compose -f docker-compose.prod.yml
  stop worker` (самый тяжёлый), потом `web`;
- откат кода — `git checkout <прошлый коммит>` на сервере и
  `./scripts/deploy-prod.sh` (или вернуть `master` и задеплоить заново).

---

## 5. Шаги (код и коммиты)

### 1. [x] Ветка и замеры прода

1. `git status` — дерево чистое (допускается только файл этого плана).
2. `git switch master && git pull --ff-only`.
3. `git switch -c feature/prod-deploy`.
4. **Замеры на проде** (только чтение, ничего не менять) и записать цифрами
   в этот раздел:
   ```bash
   ssh taskman-prod 'free -h; df -h /; cat /proc/swaps; \
     docker ps --format "table {{.Names}}\t{{.Status}}"; \
     sudo ss -tlnp | grep -E ":(8005|5432|6379)\b"; \
     nginx -v; certbot --version; ls ~/.local/bin/ 2>/dev/null; ls -d ~/sportmemo 2>/dev/null'
   ```
   Проверить: порт 8005 свободен, swap 0, места ≥ 3000 МБ, `~/sportmemo`
   ещё нет, `uv`/`rclone` на хосте отсутствуют.

**Замеры 2027-01-02** (`taskman-prod`, hostname `abo-vm-cloud`, uptime
494 дня, load 0.09):

- память: 3.8 Gi всего, 1.4 Gi занято, 2.1 Gi доступно;
- swap: 0 (нет);
- диск: 29G всего, 13G занято, **17G свободно** (43%);
- контейнеры (8, все `Up`): `taskman_web`, `taskman_db`,
  `lex-lex-proxy-1`, `radio_api`, `radio_liquidsoap`, `weban_app`,
  `weban_postgres`, `radio_icecast`;
- порты: `127.0.0.1:5432` (postgres); **8005 и 6379 свободны**;
- nginx 1.30.2, certbot 1.21.0;
- `~/.local/bin`: только `poetry` и argcomplete — **`uv` и `rclone` нет**;
- `~/sportmemo` отсутствует.

Условия шага выполнены: 8005 свободен, swap 0, свободно ≥ 3000 МБ,
каталога ещё нет, `uv`/`rclone` на хосте отсутствуют.

Файлы: `.koda/plans/mobile-legal-deploy-5.7-prod.md`

### 2. [x] `Dockerfile`: `collectstatic` в образе и безопасный CMD (P5-14)

1. После `COPY . .` добавить `RUN python manage.py collectstatic --noinput`.
2. Сменить `CMD` на `gunicorn -w 2 --max-requests 500 --timeout 60 -b
   0.0.0.0:8000 --access-logfile - --error-logfile - config.wsgi:application`:
   дефолт образа должен быть безопасным для 2 vCPU, даже если compose
   не переопределит команду. Локальная разработка использует
   `command: runserver` из `docker-compose.yml` — её это не задевает.
3. Проверка: `uv run python manage.py collectstatic --noinput` локально
   (манифест на месте), затем `docker build -t sportmemo-test .` и
   `docker run --rm sportmemo-test ls -l staticfiles/staticfiles.json`
   (или проверить в шаге 4 сборкой compose).

Файлы: `Dockerfile`

### 3. [x] Настройки: env для `CELERY_WORKER_CONCURRENCY`

1. `config/settings.py`: `CELERY_WORKER_CONCURRENCY = env.int(
   "CELERY_WORKER_CONCURRENCY", default=2)` вместо константы `2`.
   Комментарий: на проде и стейдже воркер всё равно запускается с флагом
   `--concurrency=1`, но env не должен быть мёртвым.
2. Проверка: `CELERY_WORKER_CONCURRENCY=1 uv run python -c "..."` —
   настройка равна 1; без env — 2.
3. Проверить, что `docker-compose.stage.yml` с этой переменной теперь
   согласован (флаг в команде оставить).

Файлы: `config/settings.py`

### 4. [x] `docker-compose.prod.yml`

Самодостаточный файл по образцу `docker-compose.stage.yml`:

- `name: sportmemo`;
- `x-logging`: `json-file`, `max-size: "10m"`, `max-file: "3"`;
- `x-django-env`: `DEBUG: "False"`, `ALLOWED_HOSTS:
  ${ALLOWED_HOSTS:-sportmemo.ru,www.sportmemo.ru}`, `CSRF_TRUSTED_ORIGINS:
  ${CSRF_TRUSTED_ORIGINS:-https://sportmemo.ru,https://www.sportmemo.ru}`,
  `USE_S3: "True"`, `S3_ENDPOINT: ${S3_ENDPOINT:-https://storage.yandexcloud.net}`,
  `S3_REGION: ${S3_REGION:-ru-central1}`, `S3_USE_SSL: "True"`,
  `S3_ACCESS_KEY: ${S3_ACCESS_KEY:?set in .env}`,
  `S3_SECRET_KEY: ${S3_SECRET_KEY:?set in .env}`,
  `S3_BUCKET: ${S3_BUCKET:-sportmemo}`,
  `S3_PRIVATE_BUCKET: ${S3_PRIVATE_BUCKET:-sportmemo-private}`,
  `DATABASE_URL: postgres://…:${POSTGRES_PASSWORD:?set in .env}@db:5432/…`,
  `REDIS_URL: redis://redis:6379/0`, `CACHE_URL: redis://redis:6379/1`,
  `CELERY_WORKER_CONCURRENCY: "1"`;
- `db`: `postgres:17-alpine`, без `ports`, том, healthcheck, `mem_limit: 256m`;
- `redis`: `redis:7-alpine --appendonly yes`, без `ports`, том, healthcheck,
  `mem_limit: 96m`;
- `web`: `build: .`, `image: sportmemo-prod:latest`, `command: gunicorn -w 2
  --max-requests 500 --timeout 60 -b 0.0.0.0:8000 --access-logfile -
  --error-logfile - config.wsgi:application`, `env_file: .env`,
  `environment: *prod_django_env`, `ports: ["127.0.0.1:8005:8000"]`,
  `volumes: ["./staticfiles:/app/staticfiles"]`, `depends_on` db/redis healthy,
  `mem_limit: 384m`;
- `worker`: `image: sportmemo-prod:latest` (без второго `build: .`), `command:
  celery -A config worker -l info --concurrency=1 --max-tasks-per-child=50`,
  `env_file: .env`, `environment: *prod_django_env`, без томов, `depends_on`
  db/redis healthy, `mem_limit: 512m`;
- `restart: unless-stopped` у всех;
- `volumes: postgres_data, redis_data`; `minio` нет; `media` не монтируется.

Проверка: `docker compose -f docker-compose.prod.yml config` с временным
`.env` (значения-заглушки) — без ошибок; `grep -n "ports"` — только
`127.0.0.1:8005:8000`; `grep -n "runserver"` — пусто.

Файлы: `docker-compose.prod.yml`

### 5. [x] nginx-эталон прода и bootstrap

`docker/nginx/sportmemo.conf`:

- server 80 на `sportmemo.ru www.sportmemo.ru`: `location
  ^~ /.well-known/acme-challenge/ { root /home/abo/sportmemo; }`, остальное
  `return 301 https://sportmemo.ru$request_uri;`;
- server 443 `www.sportmemo.ru`: `listen 443 ssl http2;`, сертификат
  `/etc/letsencrypt/live/sportmemo.ru/…`, `return 301
  https://sportmemo.ru$request_uri;`;
- server 443 `sportmemo.ru`: `listen 443 ssl http2;`, сертификат,
  `add_header Strict-Transport-Security "max-age=86400" always;` (без
  `includeSubDomains` и `preload`), `client_max_body_size 30m`, `gzip on;
  gzip_vary on; gzip_static on; gzip_types text/css application/javascript
  application/json image/svg+xml;`, `location /static/ { alias
  /home/abo/sportmemo/staticfiles/; expires max; access_log off; }`,
  `location / { proxy_pass http://127.0.0.1:8005; proxy_set_header Host
  $host; X-Real-IP; X-Forwarded-For; X-Forwarded-Proto $scheme;
  proxy_read_timeout 60s; }`;
- нет `auth_basic`, нет `location /media/` (медиа в S3).

`docker/nginx/sportmemo-bootstrap.conf` — только HTTP и `acme-challenge`,
остальное `return 503;`, без `ssl_certificate` (по образцу
`sportmemo-stage-bootstrap.conf`). Комментарий с порядком из трёх шагов.

Проверка: `nginx -t` на сервере — в §4.5 (владелец); локально —
визуальная сверка с эталоном стейджа.

Файлы: `docker/nginx/sportmemo.conf`, `docker/nginx/sportmemo-bootstrap.conf`

### 6. [x] `scripts/deploy-prod.sh`, `Makefile`, `.env.example`

`scripts/deploy-prod.sh` (по образцу `deploy-stage.sh`):

- `cd "$(dirname "$0")/.."`, `DC="docker compose -f docker-compose.prod.yml"`;
- проверка ветки `master`, иначе выход с кодом 1;
- `MIN_FREE_MB=${DEPLOY_MIN_FREE_MB:-3000}`, `cleanup()` с
  `docker builder prune -af` в `trap ... EXIT`;
- `mkdir -p staticfiles`; `build`; `up -d db redis`;
- `run --rm web python manage.py migrate --noinput`;
- `run --rm web python manage.py check --deploy` (ошибка — стоп);
- `run --rm web python manage.py collectstatic --noinput`;
- `test -s staticfiles/staticfiles.json` (иначе стоп с понятным текстом);
- `chmod -R o+rX staticfiles`;
- `up -d web worker`;
- ожидание `/healthz/` на `127.0.0.1:8005` с `-H "Host: sportmemo.ru"`
  до 30 с, при неудаче — хвост логов и код 1;
- `docker image prune -f`; `df -h .`; `free -h`; `$DC ps`.

`Makefile`: `.PHONY` дополнить `deploy prod-ps prod-logs prod-shell
prod-restart`; цели:

```
deploy: ssh taskman-prod 'cd ~/sportmemo && git fetch origin && git switch master && git pull --ff-only && ./scripts/deploy-prod.sh'
PROD_DC := docker compose -f docker-compose.prod.yml
prod-ps / prod-logs / prod-shell / prod-restart (up -d web worker)
```

Проверить TAB в рецептах: `sed -n '<строки>p' Makefile | cat -A`.

`.env.example`: дополнить прод-комментариями — `S3_REGION`, `S3_USE_SSL`,
`ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS` для домена, `NOINDEX_ALL` (на проде
до открытия `True`), `SIGNUP_OPEN`/`LEGAL_DRAFT` (до открытия `False`/`True`),
`BACKUP_COMPOSE_FILE=docker-compose.prod.yml`, `RCLONE_BIN`.

Проверка: `bash -n scripts/deploy-prod.sh`; `make -n deploy` печатает
команду без ошибок.

Файлы: `scripts/deploy-prod.sh`, `Makefile`, `.env.example`

### 7. [x] Тесты конфигурации прода

Новый `tests/test_prod_config.py` — текстовые «сторожа», как
`tests/test_backup_script.py`:

- `docker-compose.prod.yml`: `name: sportmemo`; нет `minio`; у `db` и
  `redis` нет `ports`; у `web` порт `127.0.0.1:8005:8000`; `gunicorn -w 2`
  и `--max-requests 500`; `--concurrency=1` и `--max-tasks-per-child=50`;
  `mem_limit` у всех четырёх сервисов; `DEBUG: "False"`; `USE_S3: "True"`;
  `env_file: .env`; `logging` с `max-size`/`max-file`; нет `runserver`;
- `docker/nginx/sportmemo.conf`: `client_max_body_size 30m`;
  `Strict-Transport-Security "max-age=86400"`; нет `includeSubDomains`
  и `preload`; `X-Forwarded-Proto`; `gzip_static on`; `alias
  /home/abo/sportmemo/staticfiles/`; `listen 443 ssl http2`; `return 301
  https://sportmemo.ru`; нет `auth_basic`; нет `location /media/`;
- `sportmemo-bootstrap.conf`: есть `acme-challenge`, нет `ssl_certificate`;
- `scripts/deploy-prod.sh`: `bash -n`; проверка `master`; `check --deploy`;
  `collectstatic --noinput`; `staticfiles.json`; `builder prune -af`;
  `image prune -f`; нет `system prune` и `image prune -a`; `Host:
  sportmemo.ru`;
- `Dockerfile`: `collectstatic --noinput`; `-w 2`; `--max-requests 500`;
  нет `-w 4`;
- `Makefile`: цели `deploy`, `prod-ps`, `prod-logs`, `prod-shell`,
  `prod-restart`; в строке `deploy` есть `taskman-prod` и `--ff-only`.

Проверка: `uv run pytest tests/test_prod_config.py -q`.

Файлы: `tests/test_prod_config.py`

### 8. [x] Документация: README «Прод» и чек-лист `scripts/deploy.md`

1. `README.md` — новый раздел «Прод» после «Стейдж» (по образцу):
   таблица (адрес, сервер, каталог, проект, порт, файлы), DNS-записи,
   порядок nginx/сертификата, деплой (`make deploy`), проверки после
   деплоя, бэкапы на проде (remote `yandex` и `cloudru`), таймеры и cron,
   два состояния прода и порядок открытия, го́тчи.
2. Исправить в README раздел «Эскалация уточнений»: команда cron с
   `-f docker-compose.prod.yml`, лог в `backups/reports-escalate.log`.
3. Исправить в README раздел «Бэкапы»: прод-ветка S3 → S3 проверена,
   remote `yandex`, `BACKUP_COMPOSE_FILE=docker-compose.prod.yml`.
4. Обновить «Почта и домен»: A-записи `sportmemo.ru` и `www` появились.
5. Обновить «Состояние»: версия, число тестов, 5.7 закрыт.
6. `scripts/deploy.md` — чек-лист деплоя прода: предусловия (DNS, бакеты,
   `.env`, swap), первый деплой, проверки, бэкапы и таймеры, открытие
   сайта, откат; отдельная строка «демо-данные не переносить»,
   «`CREATE EXTENSION pg_trgm` проверена», «`docker system prune` не
   запускать — только `builder prune -af` и `image prune -f`».

Файлы: `README.md`, `scripts/deploy.md`

### 9. [x] Мастер-план, бэклог, `KODA.md`/`AGENTS.md`

1. Мастер-план `mobile-legal-deploy.md`: раздел 5.7 — «Сделано», порядок
   и ворота — отметить; если реализация шла с отклонениями (например,
   порт), записать их.
2. `.koda/backlog.md`: `P5-13` — «готово (5.7)», `P5-14` — «готово (5.7)»,
   `R-1` — «закрыто (5.7)»; в `P5-17` уже готово.
3. `KODA.md` и `AGENTS.md` — «Текущее состояние» (версия, тесты, 5.7) и
   указатели активных задач (в синхронных файлах одинаковый смысл).
4. План 5.1 — записать результат проверки `dmarc=pass` с прода, когда
   владелец её выполнит.

Файлы: `.koda/plans/mobile-legal-deploy.md`, `.koda/backlog.md`,
`KODA.md`, `AGENTS.md`, `.koda/plans/mobile-legal-deploy-5.1-email-domain.md`

### 10. [ ] Проверки и коммит

1. Активировать навык `semver-checker`: изменения — инфраструктура и
   конфигурация деплоя, схема данных не меняется; по мастер-плану **patch**.
   Версия на момент планирования **0.68.2** → **0.68.3**.
2. `make lint && make test`; `uv lock` после бампа.
3. Коммит (сообщение на простом английском, заголовок в повелительном
   наклонении):
   `chore: add production compose, nginx and deploy script`.
   В теле — почему: прод на общем сервере требует лимитов памяти, своего
   PostgreSQL без портов и проверки манифеста статики; строка
   `Bump version: 0.68.2 → 0.68.3 (patch)`.
4. Squash-merge в `master`, ветка `feature/prod-deploy` удаляется через
   `git branch -D` после `git diff --stat feature/prod-deploy master` (пусто).
5. `git push origin master` — без пуша `make deploy` на сервере не увидит
   новый код (`git fetch origin`).

Файлы: `pyproject.toml`, `uv.lock`

---

## 6. Проверка подэтапа

Подэтап закрыт, когда выполнено всё:

- [ ] шаги 1–10 сделаны, `make lint` и `make test` чистые, коммит в `master`;
- [ ] `docker-compose.prod.yml`, nginx-эталон, `deploy-prod.sh`, цель
      `deploy`, `collectstatic` в `Dockerfile` — в репозитории, тесты
      конфигурации проходят;
- [ ] владелец выполнил раздел 4.1–4.6: DNS, бакеты, `.env`, swap,
      сертификат, первый деплой;
- [ ] проверки §4.7 пройдены: HTTPS, HSTS, `www` → 301, healthz, статика
      с gzip, `check --deploy` без ошибок, `Site` = `sportmemo.ru`,
      `pg_trgm`, демо-данных нет, почта с `dmarc=pass`, S3 (публичный
      и приватный), поиск, страница фото;
- [ ] бэкапы §4.8: ручной прогон `OK`, дамп и медиа в Cloud.ru, таймеры
      backup и digest включены, cron эскалации стоит, алерт через прокси
      доставлен;
- [ ] ворота §4.10: соседи (`taskman`, `lex`, `radio`) живы, память
      и диск в норме;
- [ ] сайт остаётся **закрытым** (этап A) до утверждения текстов юристом
      и подачи уведомления РКН; открытие (этап B) — отдельным решением
      владельца по §4.9;
- [ ] README, `scripts/deploy.md`, мастер-план, бэклог, `KODA.md`/`AGENTS.md`
      обновлены; результат `dmarc=pass` записан в план 5.1.

---

## 7. Риски

| Риск | Почему вероятен | Что делаем |
|---|---|---|
| Сборка образа на проде забирает CPU и тормозит соседей | 2 vCPU, сборка 3–5 минут | делать в спокойное время; кеш чистится в `trap`; после сборки — `free -h`/`df -h` |
| Невалидный nginx-конфиг роняет все сайты | 6 сайтов на одном nginx | `nginx -t` до `reload`, `restart` не использовать, bootstrap до сертификата |
| OOM-киллер убивает соседа | 3.9 ГБ RAM, Pillow на 60 Мпикс | swap 2 ГБ, `mem_limit` на каждый контейнер, воркер с `--concurrency=1` и `--max-tasks-per-child=50` |
| Порт 8005 заняли за два месяца | с замеров прошло время | шаг 1 проверяет `ss -tlnp`; при занятости взять 8006 и поправить два файла |
| Имя бакета `sportmemo` занято | имена S3-бакетов глобальны | взять свободные имена и записать их в `.env` и `rclone.conf` |
| `collectstatic` без манифеста → 500 на всех страницах | забыли шаг или образ без него | манифест в образе, шаг в деплое, проверка `test -s staticfiles.json` до запуска `web` |
| Открыли регистрацию при черновике | правка `.env` руками | `check --deploy` в деплое: `accounts.E001` останавливает деплой |
| Забыли выключить `NOINDEX_ALL` при открытии | `.env` в двух местах | чек-лист §4.9 и `scripts/deploy.md`; проверка `robots.txt` и заголовка |
| Секреты попали в git или в план | `.env` в `.gitignore`, `.dockerignore` | в плане и README только имена переменных; права `.env` 600 |
| Бэкап медиа S3 → S3 не проверен | ветка написана в 5.4 без бакетов | ручной прогон в §4.8 и проверка `rclone lsf` в Cloud.ru |
| `docker system prune -a` сносит образы соседей | привычная команда «почистить всё» | в скрипте и чек-листе только `builder prune -af` и `image prune -f` |
| Правка `.env` не подхватилась | `docker compose restart` не перечитывает env | `make prod-restart` (`up -d web worker`) |
