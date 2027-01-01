# Деплой SportMemo на прод

Чек-лист подэтапа 5.7: от пустого сервера до сайта под HTTPS. Читать сверху
вниз, ничего не пропускать. Секретов в этом файле нет: ключи и пароли живут
только в `.env` на сервере и в `~/.config/rclone/rclone.conf`.

Сервер общий: на одном nginx шесть сайтов, на диске 29 ГБ и 3.9 ГБ памяти.
Ошибка в нашем конфиге или перерасход памяти может уронить соседей
(TaskMan, Lex, radio_andrews).

## Правила, которые не обсуждаются

- **Демо-данные не переносить.** `seed_demo` на проде не запускается. До первой
  настоящей загрузки таблицы команд, событий и фото пусты.
- **`docker system prune` не запускать.** Только `docker builder prune -af`
  (кеш сборки) и `docker image prune -f` (untagged-образы). `-a` у `system
  prune` и `image prune` сносит образы соседних проектов: на стейдже так
  пропал `lex-lex:latest`.
- **`nginx -t` до `reload`.** Невалидный конфиг на диске уронит все сайты при
  следующей перезагрузке. `restart` nginx не используется.
- **`restart` не перечитывает `.env`.** После правки `.env` —
  `make prod-restart` (`up -d web worker`).
- **`BACKUP_ALLOW_RESTORE_CHECK` на проде не задаётся.** Временную базу
  создавать и удалять можно только на стейдже.

## 1. Предусловия

### 1.1 DNS

В панели R01 две A-записи на `45.155.204.194`: корень зоны (поле «Хост»
пустое, `@` не принимается) и `www`. `MX`, `TXT` (SPF, DMARC, DKIM) не трогать.

```bash
dig +short A sportmemo.ru @8.8.8.8      # 45.155.204.194
dig +short A www.sportmemo.ru @8.8.8.8  # 45.155.204.194
```

### 1.2 Yandex Object Storage

- сервисный аккаунт `sportmemo-storage` с ролью `storage.editor`;
- статический ключ (`key_id`, `secret`), секрет показывается один раз;
- бакет `sportmemo` — публичный (чтение объектов всем);
- бакет `sportmemo-private` — приватный (публичного доступа нет никогда);
- имена бакетов глобально уникальны: занято `sportmemo` — взять свободные
  и поменять `S3_BUCKET`, `S3_PRIVATE_BUCKET` в `.env` и в `rclone.conf`.

### 1.3 Сервер

```bash
sudo ss -tlnp | grep ':8005' || echo "8005 свободен"   # занят — взять 8006
ls ~/sportmemo 2>/dev/null && echo "УЖЕ ЕСТЬ — проверить!" || \
  git clone https://github.com/Onoiro/sportmemo.git ~/sportmemo
cd ~/sportmemo && git branch --show-current            # master
```

- `uv` без sudo (`curl -LsSf https://astral.sh/uv/install.sh | sh`) и
  `uv sync --frozen` — для таймеров дайджеста и эскалации;
- `rclone` без sudo в `~/.local/bin` (команды — в README, «Установка `rclone`
  без sudo»);
- `~/.config/rclone/rclone.conf` с правами `600`: remote `cloudru` (бэкап)
  и remote `yandex` (источник медиа) — параметры в README, «Конфиг `rclone`»;
- каталог статики до первого деплоя: `mkdir -p ~/sportmemo/staticfiles`
  (иначе bind-mount создаст Docker от `root` и `appuser` не смог бы писать).

### 1.4 Swap 2 ГБ

Pillow на снимке 48–60 Мпикс занимает до 300 МБ пиком. Без swap OOM-киллер
выбирает самый крупный процесс на сервере — им может оказаться соседний.

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h        # в строке Swap 2.0Gi
```

### 1.5 `.env` прода

Права `600`, шаблон — в плане 5.7 (§4.4). Ключевое:

- `DEBUG=False`; `ALLOWED_HOSTS=sportmemo.ru,www.sportmemo.ru`;
  `CSRF_TRUSTED_ORIGINS=https://sportmemo.ru,https://www.sportmemo.ru`;
- этап A: `SIGNUP_OPEN=False`, `NOINDEX_ALL=True`, `LEGAL_DRAFT=True`;
- `USE_S3=True`, `S3_ENDPOINT=https://storage.yandexcloud.net`,
  `S3_REGION=ru-central1`, `S3_USE_SSL=True`, ключи и имена бакетов;
- `SECRET_KEY` и `POSTGRES_PASSWORD` — `openssl rand -hex` (hex не ломает
  `DATABASE_URL`);
- `DEFAULT_FROM_EMAIL=SportMemo <info@sportmemo.ru>`, `CONTACT_EMAIL`,
  креды Postbox (`EMAIL_HOST_USER` — идентификатор ключа, не адрес ящика);
- бэкап: `BACKUP_COMPOSE_FILE=docker-compose.prod.yml`,
  `BACKUP_RCLONE_REMOTE=cloudru`, `BACKUP_BUCKET=sportmemo-backup`,
  `RCLONE_BIN=/home/abo/.local/bin/rclone`,
  `TELEGRAM_PROXY=http://89.125.130.69:8888` (с прода Telegram закрыт ТСПУ).

`.env` не копировать из `.env.example` и не исполнять через `source`
(`DEFAULT_FROM_EMAIL=SportMemo <info@…>` — редирект ввода для bash).

## 2. nginx и сертификат

```bash
# 1. Bootstrap: только HTTP и acme-challenge
sudo cp ~/sportmemo/docker/nginx/sportmemo-bootstrap.conf \
         /etc/nginx/conf.d/sportmemo.ru.conf
sudo nginx -t && sudo systemctl reload nginx

# 2. Сертификат на два имени, --webroot (не --nginx: плагин завёл бы
#    второй server с тем же server_name)
sudo certbot certonly --webroot -w /home/abo/sportmemo \
     -d sportmemo.ru -d www.sportmemo.ru \
     --non-interactive --agree-tos -m info@sportmemo.ru

# 3. Полный конфиг с TLS
sudo cp ~/sportmemo/docker/nginx/sportmemo.conf \
         /etc/nginx/conf.d/sportmemo.ru.conf
sudo nginx -t && sudo systemctl reload nginx
```

До деплоя: `curl -sI https://sportmemo.ru` — `502` (сайт ещё не поднят, это
норма), `www` — `301`, заголовок `Strict-Transport-Security: max-age=86400`.

## 3. Первый деплой

С рабочей машины, из репозитория на `master`:

```bash
make deploy
```

Скрипт: проверка ветки `master` → чистка кеша (`builder prune -af` в `trap`)
→ проверка места ≥ 3000 МБ → `build` → `db`/`redis` → `migrate` →
`check --deploy` → `collectstatic` → проверка `staticfiles/staticfiles.json`
→ `chmod -R o+rX staticfiles` → `web`/`worker` → ожидание `/healthz/` с
`Host: sportmemo.ru` до 30 с → `image prune -f` → `df -h`, `free -h`, `ps`.

Ожидание: четыре контейнера `Up` (`sportmemo-db-1`, `sportmemo-redis-1`,
`sportmemo-web-1`, `sportmemo-worker-1`). Скрипт упал — он печатает хвост
логов `web`; смотреть `make prod-logs`.

Суперпользователь (один раз, регистрация закрыта):

```bash
cd ~/sportmemo
docker compose -f docker-compose.prod.yml run --rm web \
  python manage.py createsuperuser
```

## 4. Проверки после деплоя

| Что | Команда / действие | Ожидание |
|---|---|---|
| HTTPS | `curl -sI https://sportmemo.ru` | `200`, `Strict-Transport-Security: max-age=86400` |
| www | `curl -sI https://www.sportmemo.ru` | `301` на `https://sportmemo.ru` |
| noindex (этап A) | `curl -sI https://sportmemo.ru` | `X-Robots-Tag: noindex, nofollow` |
| healthz | `curl -s https://sportmemo.ru/healthz/` | `{"app": "ok", "db": "ok"}` |
| robots (этап A) | `curl -s https://sportmemo.ru/robots.txt` | `Disallow: /`, без `Sitemap:` |
| регистрация (этап A) | `/accounts/signup/` | «Регистрация закрыта» |
| статика | `curl -sI -H 'Accept-Encoding: gzip' https://sportmemo.ru/static/css/sportmemo.<hash>.css` | `200`, `text/css`, `content-encoding: gzip` |
| конфиг | `… run --rm web python manage.py check --deploy` | без ошибок; W004 и W008 — норма |
| домен Site | `… shell -c "from django.contrib.sites.models import Site; print(Site.objects.get(pk=1).domain)"` | `sportmemo.ru` |
| `CREATE EXTENSION pg_trgm` | `… exec -T db psql -U sportmemo -d sportmemo -c "select extname from pg_extension where extname='pg_trgm';"` | одна строка `pg_trgm` (создаётся миграцией `search/0001`, ручной шаг не нужен) |
| демо-данные | `… shell -c "from apps.catalog.models import Team, Event; from apps.photos.models import Photo; print(Team.objects.count(), Event.objects.count(), Photo.objects.count())"` | `0 0 0` (или первое настоящее фото) |
| почта | `… run --rm web python manage.py mail_check <личный адрес>` | письмо пришло, `spf=pass`, `dkim=pass`, `dmarc=pass` |
| S3 | войти суперпользователем, загрузить снимок | `processed`; `display`/`preview` без подписи в адресе; оригинал — только подписанной ссылкой |
| поиск | найти снимок через `/search/` | находит |
| просмотр | страница фото и лайтбокс | `display` открывается, оригинал не отдаётся |

Проверочный снимок лучше сразу настоящий. Если был тестовый — скрыть в админке
и удалить файлы из обоих бакетов (`rclone delete` по конкретным путям).
Результат `dmarc=pass` записать в план 5.1 и в README.

## 5. Бэкапы, таймеры и cron

```bash
cd ~/sportmemo
./scripts/backup.sh --dry-run   # в шаге media — два rclone copy из yandex
./scripts/backup.sh             # OK: dump=… media=… exit=0
~/.local/bin/rclone lsf cloudru:sportmemo-backup/db/
~/.local/bin/rclone lsf cloudru:sportmemo-backup/originals/ | head
```

Таймеры бэкапа (03:30 UTC) и дайджеста (06:00 UTC):

```bash
sudo cp scripts/systemd/sportmemo-backup.service /etc/systemd/system/
sudo cp scripts/systemd/sportmemo-backup.timer /etc/systemd/system/
sudo cp scripts/systemd/sportmemo-digest.service /etc/systemd/system/
sudo cp scripts/systemd/sportmemo-digest.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sportmemo-backup.timer sportmemo-digest.timer
systemctl list-timers 'sportmemo-*'
sudo systemctl start sportmemo-backup.service
journalctl -u sportmemo-backup.service -n 30 --no-pager
```

Cron эскалации уточнений (`root`, команда от `abo`; `-f` обязателен, лог
в `backups/` — писать в `/var/log` у `abo` прав нет):

```bash
sudo tee /etc/cron.d/sportmemo-reports >/dev/null <<'EOF'
30 4 * * * abo cd /home/abo/sportmemo && docker compose -f docker-compose.prod.yml exec -T web python manage.py reports_escalate >> /home/abo/sportmemo/backups/reports-escalate.log 2>&1
EOF
sudo chmod 644 /etc/cron.d/sportmemo-reports
```

Алерт Telegram проверить через прокси (`--proxy http://89.125.130.69:8888`):
ожидание `{"ok":true,…}` и сообщение в чате.

## 6. Ворота и откат

```bash
curl -sI https://taskman.tech | head -1
curl -sI https://lextr.ru | head -1
curl -sI https://andrews.2-way.ru | head -1
docker ps --format 'table {{.Names}}\t{{.Status}}'
free -h          # used < 3.0Gi, swap почти пуст
df -h /          # свободно > 5Gi
```

Сосед не отвечает или память/диск в красной зоне — остановить наши
контейнеры (`docker compose -f docker-compose.prod.yml down`) и разобраться.

- сайт сломан — `down` (порт 8005 освобождён, соседи не затронуты), исправить
  и задеплоить;
- nginx-конфиг сломался — `sudo rm /etc/nginx/conf.d/sportmemo.ru.conf`,
  `sudo nginx -t && sudo systemctl reload nginx`;
- нехватка памяти — сначала `stop worker`, потом `stop web`;
- откат кода — `git checkout <прошлый коммит>` на сервере и
  `./scripts/deploy-prod.sh`.

## 7. Открытие сайта (этап B)

Только после утверждения текстов юристом и подачи уведомления в РКН: согласие
под черновиком не является информированным, а первая реальная обработка ПДн
требует уведомления.

1. В `~/sportmemo/.env` записать: `LEGAL_OPERATOR_NAME`, версии документов
   (`PRIVACY_POLICY_VERSION`, `TERMS_VERSION`, `CONSENT_PD_VERSION`),
   `LEGAL_DRAFT=False`, `SIGNUP_OPEN=True`, `NOINDEX_ALL=False`.
2. `make prod-restart` (или `docker compose -f docker-compose.prod.yml up -d
   web worker`).
3. Проверить: `check --deploy` без ошибок; `robots.txt` содержит
   `Sitemap: https://sportmemo.ru/sitemap.xml`; заголовка `X-Robots-Tag:
   noindex` нет; на `/privacy/` нет слова «черновик»; тестовая регистрация
   своим адресом проходит с письмом и ссылкой подтверждения.
4. Записать номер и дату уведомления РКН в план 5.5 и в README.

## 8. После

Обновить в плане 5.7 отметки о выполненных действиях владельца, в README —
результат `dmarc=pass` и состояние прода.
