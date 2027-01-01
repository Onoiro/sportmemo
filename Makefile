MANAGE := uv run python manage.py
DC := docker compose

.PHONY: help install lint format format-check test test-fresh test-cov migrate migrations shell superuser \
        run collectstatic messages compile i18n seed-demo seed-demo-flush search-reindex \
        photos-backfill photos-previews up down down-clean restart build rebuild logs ps \
        stage-deploy stage-ps stage-logs stage-shell stage-restart \
        deploy prod-ps prod-logs prod-shell prod-restart backup restore-check \
        plan-list plan-dry plan-step plan-from plan-all

help: ## Показать доступные команды
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ======================================================================
# Локальная разработка (без Docker)
# ======================================================================

install: ## Установить зависимости (uv sync)
	uv sync

lint: ## Проверить код линтером и форматирование (ruff)
	uv run ruff check .
	uv run ruff format --check .

format: ## Форматировать код (ruff format)
	uv run ruff format .

# Тесты идут параллельно по ядрам: 12 ядер дают полный прогон за ~1.5 минуты
# вместо 15. `--reuse-db` не пересоздаёт тестовую базу, поэтому после новых
# миграций нужен `make test-fresh`: иначе схема останется старой и тесты
# упадут на несуществующих таблицах. Два полных прогона одновременно
# запускать нельзя: xdist создаёт базы `test_sportmemo_gw0…gwN`, и сессии
# подерутся за них.
test: ## Запустить тесты (параллельно, с переиспользованием БД)
	uv run pytest -n auto --reuse-db

test-fresh: ## Полный прогон со свежей тестовой БД (после миграций)
	uv run pytest -n auto --create-db

test-cov: ## Запустить тесты с покрытием (coverage.xml для SonarQube)
	uv run pytest -n auto --reuse-db --cov \
		--cov-report=term-missing --cov-report=xml

run: ## Запустить сервер разработки
	$(MANAGE) runserver

migrate: ## Применить миграции
	$(MANAGE) migrate

migrations: ## Создать миграции
	$(MANAGE) makemigrations

shell: ## Открыть Django shell
	$(MANAGE) shell

superuser: ## Создать суперпользователя
	$(MANAGE) createsuperuser

collectstatic: ## Собрать статику
	$(MANAGE) collectstatic --noinput

# ======================================================================
# Демо-данные (только для разработки)
# ======================================================================

seed-demo: ## Создать демонстрационный архив для разработки
	$(MANAGE) seed_demo

seed-demo-flush: ## Удалить демо-данные и их файлы
	$(MANAGE) seed_demo --flush

# ======================================================================
# Поиск
# ======================================================================

search-reindex: ## Пересчитать поисковый индекс архива
	$(MANAGE) search_reindex

# ======================================================================
# Обработка фото
# ======================================================================

photos-backfill: ## Обработать фото без версии для показа и перцептивного хеша
	$(MANAGE) photos_backfill

photos-previews: ## Пересобрать отсутствующие превью (--all — все)
	$(MANAGE) photos_previews

# ======================================================================
# Локализация
# ======================================================================

messages: ## Извлечь строки для перевода
	$(MANAGE) makemessages -a --ignore=.venv --ignore=.venv313

compile: ## Скомпилировать переводы
	$(MANAGE) compilemessages --ignore=.venv --ignore=.venv313

i18n: messages compile ## Полный цикл локализации

# ======================================================================
# Пошаговое выполнение плана подэтапа (каждый шаг — новая сессия Koda)
#
# PLAN — файл плана, BRANCH — ветка, STEP — номер шага,
# PLAN_MODEL — модель (по умолчанию koda-pro), MAX_TURNS — предел ходов
# на шаг (по умолчанию 200). ALLOW_DIRTY=1 — работать поверх незакоммиченных
# правок, NO_RESCUE=1 — не сохранять правки оборванной сессии (по умолчанию
# они сохраняются сами). Примеры:
#   make plan-list PLAN=.koda/plans/photo-processing-3.2-photo-upload.md
#   make plan-step PLAN=... STEP=1
#   make plan-all  PLAN=... BRANCH=feature/photo-upload
#   PLAN_MODEL=koda-base make plan-all PLAN=...
#   NO_RESCUE=1 make plan-all PLAN=... BRANCH=feature/photo-merge
# ======================================================================

RUN_PLAN := .koda/scripts/run-plan.sh
PLAN_MODEL ?= koda-pro
PLAN_OPTS = $(if $(BRANCH),--branch $(BRANCH),) --model $(PLAN_MODEL) \
            $(if $(ALLOW_DIRTY),--allow-dirty,) \
            $(if $(NO_RESCUE),--no-rescue,) \
            $(if $(MAX_TURNS),--max-turns $(MAX_TURNS),)

plan-list: ## Показать шаги плана: PLAN=<файл>
	$(RUN_PLAN) $(PLAN) --list

plan-dry: ## Показать, что выполнит plan-all: PLAN=<файл>
	$(RUN_PLAN) $(PLAN) --all --dry-run $(PLAN_OPTS)

plan-step: ## Выполнить один шаг: PLAN=<файл> STEP=<номер>
	@test -n "$(PLAN)" || { echo "укажите PLAN=<файл плана>"; exit 1; }
	@test -n "$(STEP)" || { echo "укажите STEP=<номер шага>"; exit 1; }
	$(RUN_PLAN) $(PLAN) --step $(STEP) $(PLAN_OPTS)

plan-from: ## Выполнить шаги начиная с STEP: PLAN=<файл> STEP=<номер>
	@test -n "$(PLAN)" || { echo "укажите PLAN=<файл плана>"; exit 1; }
	@test -n "$(STEP)" || { echo "укажите STEP=<номер шага>"; exit 1; }
	$(RUN_PLAN) $(PLAN) --from $(STEP) $(PLAN_OPTS)

plan-all: ## Выполнить все невыполненные шаги: PLAN=<файл> [BRANCH=<ветка>]
	@test -n "$(PLAN)" || { echo "укажите PLAN=<файл плана>"; exit 1; }
	$(RUN_PLAN) $(PLAN) --all $(PLAN_OPTS)

# ======================================================================
# Docker
# ======================================================================

up: ## Поднять все сервисы
	$(DC) up -d

down: ## Остановить все сервисы
	$(DC) down

down-clean: ## Остановить сервисы и удалить тома (уничтожает данные!)
	$(DC) down -v --remove-orphans

restart: ## Перезапустить все сервисы
	$(DC) restart

build: ## Собрать образы
	$(DC) build

rebuild: ## Пересобрать образы и перезапустить
	$(DC) up -d --build

logs: ## Показать логи всех сервисов
	$(DC) logs -f

ps: ## Показать статус сервисов
	$(DC) ps

# ======================================================================
# Стейдж
# ======================================================================

# `--ff-only` намеренно: если на сервере правка, сделанная руками,
# деплой должен остановиться, а не сливать ветки вслепую.
# Ветка задана явно: сервер остался на `feature/backups` после работ
# по бэкапам, и `git pull` в текущей ветке деплоил бы старый код.
stage-deploy: ## Задеплоить стейдж (git pull + сборка + миграции)
	ssh taskman-stage 'cd ~/sportmemo && git fetch origin && git switch master && git pull --ff-only && ./scripts/deploy-stage.sh'

# Стейдж — отдельный compose-файл и отдельное имя проекта
# (`sportmemo-stage`). Без `-f` compose читает `docker-compose.yml`
# и ищет проект `sportmemo`, где контейнеров нет: `make ps` и `make logs`
# на сервере печатали пустую таблицу, хотя сайт работал.
STAGE_DC := docker compose -f docker-compose.stage.yml

stage-ps: ## Показать статус контейнеров стейджа (на сервере)
	$(STAGE_DC) ps

stage-logs: ## Показать логи контейнеров стейджа (на сервере)
	$(STAGE_DC) logs -f

stage-shell: ## Открыть Django shell на стейдже (на сервере)
	$(STAGE_DC) exec web python manage.py shell

stage-restart: ## Перезапустить контейнеры стейджа (на сервере)
	$(STAGE_DC) restart web worker

# ======================================================================
# Прод
# ======================================================================

# `--ff-only` намеренно: если на сервере правка, сделанная руками,
# деплой должен остановиться, а не сливать ветки вслепую. Ветка задана
# явно: `git pull` в рабочей ветке задеплоил бы старый код.
deploy: ## Задеплоить прод (git pull + сборка + миграции + проверки)
	ssh taskman-prod 'cd ~/sportmemo && git fetch origin && git switch master && git pull --ff-only && ./scripts/deploy-prod.sh'

# Прод — отдельный compose-файл и отдельное имя проекта (`sportmemo`).
# Без `-f` compose читает `docker-compose.yml` и ищет minio с media,
# которых на проде нет.
PROD_DC := docker compose -f docker-compose.prod.yml

prod-ps: ## Показать статус контейнеров прода (на сервере)
	$(PROD_DC) ps

prod-logs: ## Показать логи контейнеров прода (на сервере)
	$(PROD_DC) logs -f

prod-shell: ## Открыть Django shell на проде (на сервере)
	$(PROD_DC) exec web python manage.py shell

# `up -d`, а не `restart`: restart не перечитывает `.env`, и смена
# LEGAL_DRAFT / SIGNUP_OPEN / NOINDEX_ALL не подхватилась бы.
prod-restart: ## Пересоздать контейнеры прода с новым .env (на сервере)
	$(PROD_DC) up -d web worker

# ======================================================================
# Бэкапы
# ======================================================================

# Таймер systemd зовёт скрипт напрямую; цели нужны человеку и проверке
# на стейдже, где .env и бакет уже настроены.
backup: ## Сделать бэкап вручную (--dry-run: BACKUP_DRY=1)
	./scripts/backup.sh $(if $(BACKUP_DRY),--dry-run,)

restore-check: ## Проверить восстановление из последнего дампа (только стейдж)
	./scripts/restore-check.sh $(ARGS)
