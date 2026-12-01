#!/usr/bin/env bash
# Деплой стейджа: сборка образа, миграции, статика, запуск.
#
# Запускается на сервере из корня репозитория (`make stage-deploy` делает
# это по ssh с рабочей машины). Порядок шагов обязателен: при `DEBUG=False`
# без `collectstatic` нет манифеста статики, и любая страница с
# `{% static %}` отвечает 500.
set -euo pipefail
cd "$(dirname "$0")/.."

DC="docker compose -f docker-compose.stage.yml"

# Порог свободного места до сборки: образ весит 1.65 ГБ, и упереться
# в `no space left on device` посреди шага хуже, чем не начать его.
# Переопределяется переменной окружения на сервере.
MIN_FREE_MB="${DEPLOY_MIN_FREE_MB:-1500}"

# Каталоги данных создаём сами: отсутствующий bind-mount docker создаёт
# от root, и appuser (uid 1000) не смог бы туда писать ни `display`,
# ни `collectstatic`.
mkdir -p media staticfiles

free_mb=$(df --output=avail -m . | tail -1 | tr -d ' ')
if [ "$free_mb" -lt "$MIN_FREE_MB" ]; then
  echo "Мало места на диске: ${free_mb} МБ, нужно не меньше ${MIN_FREE_MB} МБ" >&2
  echo "Освободить кеш сборки: docker builder prune -af" >&2
  df -h . >&2
  exit 1
fi

$DC build
$DC up -d db redis

# `run --rm` выполняет шаг отдельным контейнером: миграции и статика
# не должны идти одновременно из двух воркеров gunicorn.
$DC run --rm web python manage.py migrate --noinput
$DC run --rm web python manage.py collectstatic --noinput

# Домен сайта ставит data-миграция как sportmemo.ru. На стейдже он другой:
# иначе canonical, og:url и ссылки в письмах ведут на боевой сайт, и
# проверяется не то, что показывает стейдж.
$DC run --rm web python manage.py shell -c \
  "from django.contrib.sites.models import Site; \
Site.objects.filter(pk=1).update(domain='stage.sportmemo.ru', \
name='SportMemo (stage)')"

# nginx работает от www-data и читает файлы прямо с хоста: контейнер
# создаёт их от своего пользователя, и права обязаны пускать чужого
# читателя (та же готча, что в TaskMan). Права ставим ДО запуска web:
# иначе между `up -d` и `chmod` nginx отдаёт 403 на CSS и JS.
chmod -R o+rX staticfiles media

$DC up -d web worker

# «Контейнер запущен» — не «сайт работает». `/healthz/` проверяет и
# приложение, и соединение с БД, поэтому отвечает 503, если база не
# поднялась; обращаемся к loopback-порту, минуя nginx и basic auth.
healthy=0
for _ in $(seq 1 15); do
  if curl -sf -o /dev/null http://127.0.0.1:8005/healthz/; then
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

# Кеш сборки после деплоя накапливается и на 15 ГБ сервере ест место
# соседей. `builder prune -f` его не отдаёт (кеш помечен используемым),
# отдаёт только `-a`. Это кеш, а не данные: худший исход — следующая
# сборка без него. `docker system prune` намеренно не используется:
# сервер общий, и он снёс бы образы и остановленные контейнеры соседних
# проектов. `image prune -f` без `-a` трогает только untagged-образы
# (включая прошлые сборки соседей): запустить их нельзя, худший исход —
# сосед пересоберёт свой образ заново.
docker builder prune -af
docker image prune -f

df -h .
$DC ps
