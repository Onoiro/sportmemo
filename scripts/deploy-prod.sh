#!/usr/bin/env bash
# Деплой прода: сборка образа, миграции, статика, запуск.
#
# Запускается на сервере из корня репозитория (`make deploy` делает это
# по ssh с рабочей машины). Порядок шагов обязателен: при `DEBUG=False`
# без `collectstatic` нет манифеста статики, и любая страница с
# `{% static %}` отвечает 500.
set -euo pipefail
cd "$(dirname "$0")/.."

DC="docker compose -f docker-compose.prod.yml"

# Деплой идёт только с master: сервер один раз остался на рабочей ветке,
# и `git pull` в ней подтягивал старый код. Makefile переключает ветку
# сам, а эта проверка ловит ручной запуск скрипта на другой ветке.
branch=$(git branch --show-current)
if [ "$branch" != "master" ]; then
  echo "Деплой идёт только с master, сейчас ветка: ${branch}" >&2
  exit 1
fi

# Порог свободного места до сборки. Сборка занимает столько же, сколько
# весит образ (слои) плюс кеш этих же слоёв: на сервере с 29 ГБ, который
# делится с соседями, упереться в `no space left on device` посреди шага
# хуже, чем не начать его. Переопределяется переменной окружения.
MIN_FREE_MB="${DEPLOY_MIN_FREE_MB:-3000}"

free_mb() {
  df --output=avail -m . | tail -1 | tr -d ' '
}

# Кеш сборки не переживает деплой: он занимает столько же, сколько образ,
# а места на общем сервере мало. Чистим и при успехе, и при падении: без
# trap неудачная сборка оставляла кеш, и следующая попытка начиналась
# в худшем положении — деплой падал по кругу.
# Только `builder prune -af`: `docker system prune -a` снёс бы образы
# и остановленные контейнеры соседних проектов на том же сервере.
cleanup() {
  docker builder prune -af >/dev/null 2>&1 || true
}
trap cleanup EXIT

# Каталог статики создаём сами: отсутствующий bind-mount docker создаёт
# от root, и appuser (uid 1000) не смог бы писать туда `collectstatic`.
# `media/` не создаём: медиа на проде в S3.
mkdir -p staticfiles

# Кеш, оставшийся от прошлой сборки, съедает место до того, как оно
# понадобится: чистим заранее, если свободного мало.
if [ "$(free_mb)" -lt "$MIN_FREE_MB" ]; then
  echo "Свободно $(free_mb) МБ: чищу кеш сборки"
  cleanup
fi

if [ "$(free_mb)" -lt "$MIN_FREE_MB" ]; then
  echo "Мало места на диске: $(free_mb) МБ, нужно не меньше ${MIN_FREE_MB} МБ" >&2
  echo "Кеш сборки уже почищен. Нужно освободить место на сервере." >&2
  df -h . >&2
  exit 1
fi

$DC build
$DC up -d db redis

# `run --rm` выполняет шаг отдельным контейнером: миграции и статика
# не должны идти одновременно из двух воркеров gunicorn.
$DC run --rm web python manage.py migrate --noinput

# `check --deploy` до запуска `web`: ошибка (например, `accounts.E001` —
# регистрация открыта при черновике текстов) останавливает деплой, пока
# сайт ещё не переключён на новую версию. Два предупреждения
# (`security.W004` про HSTS и `security.W008` про SSL-редирект) код
# возврата не меняют: оба закрыты nginx-эталоном, а не Django.
$DC run --rm web python manage.py check --deploy

# `collectstatic` пишет в смонтированный `./staticfiles`: nginx на хосте
# читает статику оттуда, а не из контейнера.
$DC run --rm web python manage.py collectstatic --noinput

# Пустой или отсутствующий манифест при `CompressedManifestStaticFilesStorage`
# даёт 500 на любой странице с `{% static %}`. Ловим это до запуска `web`,
# а не после, когда сайт уже отвечает ошибкой.
if [ ! -s staticfiles/staticfiles.json ]; then
  echo "Нет манифеста статики staticfiles/staticfiles.json: деплой остановлен" >&2
  exit 1
fi

# nginx работает от www-data и читает файлы прямо с хоста: контейнер
# создаёт их от своего пользователя, и права обязаны пускать чужого
# читателя (та же готча, что в TaskMan). Права ставим ДО запуска web:
# иначе между `up -d` и `chmod` nginx отдаёт 403 на CSS и JS.
chmod -R o+rX staticfiles

$DC up -d web worker

# «Контейнер запущен» — не «сайт работает». `/healthz/` проверяет и
# приложение, и соединение с БД, поэтому отвечает 503, если база не
# поднялась; обращаемся к loopback-порту, минуя nginx.
# `Host` обязателен: `ALLOWED_HOSTS` содержит домен прода, и без
# заголовка Django отвечает 400 `DisallowedHost`, а не 200.
PROD_HOST="${PROD_HOST:-sportmemo.ru}"
healthy=0
for _ in $(seq 1 15); do
  if curl -sf -o /dev/null -H "Host: ${PROD_HOST}" \
      http://127.0.0.1:8005/healthz/; then
    healthy=1
    break
  fi
  sleep 2
done
if [ "$healthy" -eq 0 ]; then
  echo "Сайт не ответил на /healthz/ за 30 секунд" >&2
  $DC logs --tail 50 web >&2 || true
  exit 1
fi

# Прошлый образ после пересоздания контейнеров стал висячим. Без `-a`:
# `image prune -a` снёс бы образы соседних проектов, у которых сейчас
# нет контейнера, — на этом сервере так уже пропал `lex-lex:latest`.
docker image prune -f >/dev/null

# Память и диск — для ворот по соседям: наши контейнеры в `mem_limit`
# и должны падать первыми, а не соседний проект.
df -h .
free -h
$DC ps
