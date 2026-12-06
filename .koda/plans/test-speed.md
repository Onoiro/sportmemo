# Ускорение прогона тестов

Ветка `feature/test-speed`, четыре коммита, squash-merge в `master`.

## Зачем

Проект вырос до 2168 тестов, и полный прогон занимает больше 15 минут.
Он идёт минимум дважды за подэтап — в конце и при squash-merge. Найдены
две причины медленности, обе устранимы без изменения самих тестов.

**Замеры на машине владельца (12 ядер, 26 ГБ):**

| Вариант | Время |
|---|---|
| Как было (pbkdf2, последовательно) | 15+ мин |
| Быстрый хешер паролей, последовательно | 3:11 |
| Быстрый хешер + `pytest-xdist` на 12 ядрах | 1:15 |

Отдельный замер `tests/test_photo_upload.py` (110 тестов): 39,6 с → 9,9 с
только от смены хешера.

**Причина первая — хешер паролей.** `pbkdf2_sha256` считает один пароль
около 0,25 с. Фикстуры создают пользователей почти в каждом тесте:
739 тестов берут `user`, 166 — `moderator`, 222 — `photo` (тянет `user`),
160 — `team`, плюс `event`, `person`, `admin_user`, `trusted_user`.
Это 1000–1500 хешей за прогон, то есть 4–6 минут только на пароли.

**Причина вторая — одно ядро.** 12 ядер простаивают. Изоляция тестов уже
есть: `MEDIA_ROOT` на `tmp_path`, кэш `locmem`, БД на воркер, письма
в `locmem`. Замер показал 2168/2168 зелёных на 12 воркерах.

## Решения владельца

- Работа идёт в ветке `feature/test-speed`, затем squash-merge в `master`.
- Четыре коммита по шагам, не один общий.
- semver — `none`: меняются тесты, CI и конфиги, версия проекта не растёт.

## Шаги

1. [x] **Быстрый хешер паролей в тестовых настройках**
    - Новый `tests/settings.py`: импорт `config.settings` плюс
      `PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]`.
    - `pyproject.toml`: `DJANGO_SETTINGS_MODULE = "tests.settings"`;
      в `per-file-ignores` — `tests/settings.py` (`F403`, `F405`).
    - `config/settings.py` не трогаем: MD5 в прод не попадёт.
    - `tests/test_photo_storage.py` не трогаем: он намеренно читает
      `config.settings` в подпроцессе и проверяет боевые настройки S3.
    - Проверка: тесты входа, пароля, профиля и анонимизации;
      `ruff check tests/settings.py`; `test_photo_upload.py` ≈ 10 с вместо 40.
    - Коммит: `test: use a fast password hasher in test settings`.

2. [x] **`pytest-xdist` и цели Makefile**
    - `uv add --dev pytest-xdist` (обновляет `uv.lock`).
    - `make test` → `uv run pytest -n auto --reuse-db`.
    - Новая цель `make test-fresh` → `uv run pytest -n auto --create-db`.
    - `test-cov` не трогаем: `pytest-cov` в проекте не установлен, цель
      не работает и сейчас — это отдельная задача.
    - Проверка: `make test` дважды, `make test-fresh`; в `uv.lock` только
      `pytest-xdist` и `execnet`.
    - Коммит: `test: run the suite in parallel with pytest-xdist`.

3. [x] **Параллельный прогон в CI**
    - `.github/workflows/ci.yml`: `pytest -q` → `pytest -q -n auto`.
    - Проверка: локально `uv run pytest -q -n 4` (эмуляция 4 ядер раннера).
    - Коммит: `ci: run tests in parallel`.

4. [x] **Подсказки и правила**
    - `.koda/scripts/run-plan.sh`: «Полный `make test` идёт 6–7 минут» →
      «1–2 минуты»; добавить про `--reuse-db` и `make test-fresh`.
    - `KODA.md` и `AGENTS.md` синхронно: `make test` идёт параллельно
      и переиспользует тестовую БД; после `make migrations` нужен
      `make test-fresh`; два полных прогона одновременно не запускать.
    - `README.md`: добавить `make test-fresh` в список команд.
    - Проверка: `grep` находит новые строки, `make lint` чистый.
    - Коммит: `docs: explain test database reuse and parallel runs`.

5. [x] **Финальная проверка**
    - `make lint`, `make test-fresh`, повторный `make test`, `git status`.
    - Навык `semver-checker`: тип бампа `none`, версия не меняется.

## Готчи

- **`--reuse-db` и миграции.** После изменения схемы тестовая БД останется
  старой, и тесты упадут на устаревших таблицах. Лечится `make test-fresh`.
  Правило входит в `KODA.md`/`AGENTS.md`.
- **Два прогона одновременно.** `pytest-xdist` создаёт базы
  `test_sportmemo_gw0…gwN` с фиксированными именами. Две сессии подерутся
  за них — полный прогон в один момент времени.
- **Ресурсы.** 12 воркеров — это 12 тестовых БД и около 3 ГБ RAM.
  На машине 26 ГБ, запас есть. В CI `-n auto` даст 4 воркера.
- **`--no-migrations` не используем.** У проекта есть data-миграции
  (`seed_sports`, `site_domain`, `CommentSettings`); без них падают
  фикстуры (`baseball` и другие).
- **`EMAIL_BACKEND` менять не нужно.** `setup_test_environment()` Django
  сам подменяет бэкенд на `locmem`, даже если в `.env` стоит SMTP.
- **`manage.py` не трогаем.** Он задаёт `config.settings` по умолчанию:
  боевые и dev-команды должны работать с настоящими настройками.
  `tests.settings` — только для pytest.

## Результат

| Где | Было | Стало |
|---|---|---|
| Локально, `make test` | 15+ мин | 1:03–1:28 |
| Локально, `make test-fresh` | 15+ мин | 1:21–1:33 |
| CI, одна джоба (4 ядра) | ~15–18 мин | ~1:53 |

Все 2172 теста зелёные на каждом прогоне. `manage.py check` работает
с боевыми настройками, хешер там по-прежнему `pbkdf2_sha256`.
