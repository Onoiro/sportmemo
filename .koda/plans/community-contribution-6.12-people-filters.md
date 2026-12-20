# SportMemo — подэтап 6.12: фильтры списка людей (P6-12)

Дата создания: 2026-12-20
Статус: **утверждён** (владелец, 2026-12-20)
Мастер-план: [`community-contribution.md`](community-contribution.md) (подэтап 6.12)
Бэклог: [`.koda/backlog.md`](../backlog.md) — задача **P6-12**
Предшественник: [`community-contribution-6.11-people-list.md`](community-contribution-6.11-people-list.md)
(6.11 закрыт в 0.60.0, ветка `feature/people-list`)
Ветка: `feature/people-filters`
База: `feature/people-list` (0.60.0), дерево чистое
Финал: bump **0.60.0 → 0.61.0 (minor)** + `uv lock`

> **Запуск через `run-plan.sh`.**
>
> ```bash
> git switch -c feature/people-filters feature/people-list
> .koda/scripts/run-plan.sh .koda/plans/community-contribution-6.12-people-filters.md \
>     --all --branch feature/people-filters
> ```
>
> Ветку `feature/people-filters` нужно создать **от `feature/people-list`**,
> а не от `master`: 6.11 ещё не влита в `master`, и на `master` нет ни списка
> людей, ни формы создания. Скрипт умеет создавать ветку только от `master`,
> поэтому существующая ветка создаётся вручную до запуска — тогда скрипт
> просто переключится на неё. Если владелец решит сначала влить 6.11 в `master`,
> ветку можно создать и от `master`.
>
> Каждый шаг плана — одна сессия Koda и один коммит. Шаг считается
> выполненным только при наличии коммита и отметки `[x]` в заголовке
> и в таблице «Прогресс». Между шагами не переходить, пока текущий
> не проверен. Отмечать шаг выполненным только после `grep`-проверки,
> что правки реально есть в целевых файлах.

---

## 1. Цель и границы

**Цель.** Список людей `/people/` (6.11) показывает весь архив одним
алфавитным полотном. Когда людей станет много, найти в нём игрока
конкретной команды или участника турнира можно только поиском, а поиск
работает лишь на PostgreSQL и только по совпадению текста. Нужны фильтры
как у команд и событий: по команде, событию и году, плюс сортировка
по числу фотографий.

**Что входит:**

- фильтр по команде: человек, у которого есть членство
  (`TeamMembership.team`) **или** отметка на видимом фото, где команда
  основная (`Photo.team`) или дополнительная (`Photo.extra_teams`);
- фильтр по событию: человек, отмеченный на видимом фото с этим событием
  (`Photo.event`);
- фильтр по году: годы членств (`year_from`..`year_to` по правилу
  `roster.py`) и годы видимых фото с отметкой человека;
- сортировка: по имени (по умолчанию, всегда по публичному имени)
  и по числу видимых фото;
- `apps/catalog/filters.py`: `person_filters(request)` → `ListFilters`,
  справочники по всей публичной выборке, невалидный параметр
  не применяется, `canonical` по нормализованным параметрам;
- панель `catalog/partials/filters.html` на странице списка;
- тесты, локализация, документация, версия.

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Множественный выбор (`?team=1&team=2`, «ИЛИ» внутри фильтра) | Отложено осознанно: задача **P6-13**, делается сразу для всех списков; в 6.12 — одиночный выбор, как у команд и событий |
| Фильтр по десятилетию | Не нужен: люди разбросаны по годам, конкретный год точнее; десятилетие можно добавить позже |
| Фильтр по виду спорта | `Person` не привязан к виду спорта (инвариант № 1) |
| Фото и команды на карточке списка | Карточка остаётся общей `person_card.html` без лишних запросов |
| API и SPA | Отложены осознанно (правила проекта) |

---

## 2. Решения по умолчанию (изменить можно на любом шаге)

1. **Одиночный выбор значений** — как у `/teams/` и `/events/`: один
   `<select>` на фильтр, между фильтрами «И» (команда + год).
2. **Фильтр по команде учитывает обе связи:** членство в команде и отметку
   человека на видимом фото, где команда основная или дополнительная.
   Только членства потеряли бы людей, отмеченных на снимках команды
   без членства.
3. **Фильтр по событию идёт только через фото события.** Связь
   команды-участницы (`EventTeam`) не берём: человек мог играть в команде
   в другой год, и фильтр показал бы всех её людей, а не участников турнира.
4. **Фильтр по году — конкретный год** (`?year=1994`), как фильтр состава
   команды. Годы членств считаются по правилу `roster.py`
   (`membership_years()` + `fallback_year` команды); годы фото — по
   `Photo.year` видимых фото с отметкой человека.
5. **Сортировка по имени — всегда по публичному имени**, скрытые имена
   в конце при любой сортировке. Сортировка по числу фото считает только
   видимые фото с отметкой человека; при равенстве — по имени.
6. **Справочники строятся только по опубликованному:** опубликованные
   команды, у которых есть хотя бы один видимый человек (через членство
   или фото), и опубликованные события, на видимых фото которых есть хотя
   бы один видимый человек. Варианты считаются по всей публичной выборке,
   а не по отфильтрованной: иначе выбранная команда исчезла бы из списка
   после выбора года.
7. **Невалидный параметр считается неприменённым фильтром** — опечатка
   в ссылке не должна давать пустую страницу. В `canonical` попадают только
   валидные параметры, без `page` и мусора.
8. **Список остаётся индексируемым**, вторая страница — `noindex, follow`
   (как у остальных списков).

---

## 3. Что уже есть и используется

- `apps/catalog/person_list.py`: `PERSON_PAGE_SIZE = 24`, `public_people()` —
  выборка с аннотациями `_hidden`, `_sort_name` и порядком
  `("_hidden", "_sort_name", "pk")`. В 6.12 сюда добавляются сортировка
  и отбор.
- `apps/catalog/filters.py`: `ListFilters`, `FilterPanel`, `SelectField`,
  `SelectOption`, `_select()`, `_sort_field()`, `_query()`, `_reset_url()`,
  `selected_value()`, `team_filters()`, `event_filters()`. Готовый образец
  для `person_filters()`.
- `apps/catalog/roster.py`: `membership_bounds()`, `membership_years()`,
  `roster_years()`. Правило периодов живёт здесь.
- `apps/catalog/views.py`: `roster_fallback_year(team)` — последний год,
  известный по команде (членства и `EventTeam`). В 6.12 переезжает
  в `roster.py`, чтобы фильтр и состав команды считали одинаково.
- `apps/catalog/views.py`: `person_list` (вызывает `public_people()`).
- `apps/core/shortcuts.py`: `visible_people()`, `visible_photos()`,
  `paginate()`.
- Модели: `Person` (`name_visibility`, `public_name`), `TeamMembership`
  (`team`, `person`, `year_from`, `year_to`), `Photo` (`team`, `extra_teams`,
  `event`, `year`, `status`, `deleted_at`), `PhotoPerson` (`photo`, `person`),
  `PhotoTeam` (`photo`, `team`), `Team`, `Event`.
- `templates/catalog/person_list.html`, `templates/catalog/partials/filters.html`.
- `tests/test_catalog_filters.py` — образец тестов фильтров;
  `tests/test_person_list.py` — тесты списка людей.

---

## 4. Шаги

### 1. [ ] **Документы-задачи**

- `.koda/plans/community-contribution.md`: строка **6.12** в таблице
  подэтапов — «в работе», ссылка на этот план.
- `.koda/backlog.md`: задача **P6-12** — «в работе (6.12)».
- `.koda/plans/community-contribution-6.11-people-list.md`: в разделе 5
  «Подэтап 6.12 — фильтры списка людей» добавить ссылку на этот план.
- Ветку не создавать: её задаёт запуск `run-plan.sh --branch`.
- Проверка: `grep` по трём файлам.

Файлы:
- .koda/plans/community-contribution.md
- .koda/backlog.md
- .koda/plans/community-contribution-6.11-people-list.md

### 2. [ ] **Правила отбора и сортировки людей**

- `apps/catalog/roster.py`:
  - перенести сюда `roster_fallback_year(team)` из `views.py` под именем
    `team_fallback_year(team)` (код и docstring сохранить);
  - добавить `team_fallback_years(team_ids)` — батч по командам: один запрос
    `TeamMembership.objects.filter(team_id__in=team_ids).values_list("team_id", "year_from", "year_to")`
    и один запрос `EventTeam.objects.filter(team_id__in=team_ids).exclude(event__year__isnull=True).values_list("team_id", "event__year")`;
    вернуть `dict {team_id: max_year}` (пустой dict для команд без годов);
  - `team_fallback_year(team)` использовать через `team_fallback_years([team.pk])`.
- `apps/catalog/views.py`:
  - удалить локальную `roster_fallback_year` и импортировать
    `team_fallback_year` из `apps.catalog.roster`; вызов в `team_detail`
    заменить. Других изменений в `views.py` в этом шаге нет.
- `apps/catalog/person_list.py`:
  - константы `PERSON_SORT_CHOICES` (`name` — «По имени», `photos` — «По числу
    фотографий»), `DEFAULT_PERSON_SORT = "name"`, `PERSON_SORT_ORDER`:
    - `"name": ("_hidden", "_sort_name", "pk")`;
    - `"photos": ("_hidden", "-photos_total", "_sort_name", "pk")`;
  - `person_photos_count()` — `Count("photo_persons", filter=Q(photo_persons__photo__status=Status.PUBLISHED, photo_persons__photo__deleted_at__isnull=True), distinct=True)`;
  - `filter_by_team(queryset, team_id)` — через `Exists` из `django.db.models`:
    - членство: `TeamMembership.objects.filter(person=OuterRef("pk"), team_id=team_id)`;
    - основная команда фото: `PhotoPerson.objects.filter(person=OuterRef("pk"), photo__status=Status.PUBLISHED, photo__deleted_at__isnull=True, photo__team_id=team_id)`;
    - дополнительная команда фото: то же с `photo__photo_teams__team_id=team_id`;
    - `queryset.filter(Exists(членство) | Exists(основная) | Exists(дополнительная))`.
    - Импорт `TeamMembership` из `apps.catalog.models`, `PhotoPerson` из
      `apps.photos.models` — внутри функций, чтобы не создавать цикл
      при загрузке приложений.
  - `filter_by_event(queryset, event_id)` — `Exists` по `PhotoPerson`
    с `photo__event_id=event_id`, `photo__status=PUBLISHED`,
    `photo__deleted_at__isnull=True`;
  - `person_years_map()` — `dict person_id → set[int]` по **видимым** людям:
    - членства: `TeamMembership.objects.filter(person__in=visible_people())`,
      для каждого `membership_years(membership, team_fallback_years(...).get(team_id))`;
    - фото: `PhotoPerson.objects.filter(person__in=visible_people(), photo__status=PUBLISHED, photo__deleted_at__isnull=True, photo__year__isnull=False).values_list("person_id", "photo__year")`;
    - объединить в один dict;
  - `person_years()` — `set` всех лет из `person_years_map()`;
  - `filter_by_year(queryset, year)` — `queryset.filter(pk__in=[pid for pid, years in person_years_map().items() if year in years])`.
    Правило годов одно: `membership_years()` из `roster.py`, не своя копия.
  - `public_people()` оставить как есть (аннотации `_hidden`, `_sort_name`,
    порядок по имени). Отбор и сортировку применяет `person_filters()`.
- Проверка: `uv run ruff check apps/catalog/person_list.py apps/catalog/roster.py apps/catalog/views.py`
  и `uv run python manage.py check`.

Файлы:
- apps/catalog/roster.py
- apps/catalog/person_list.py
- apps/catalog/views.py

### 3. [ ] **Справочники и `person_filters()`**

- `apps/catalog/filters.py`:
  - импортировать из `apps.catalog.person_list`:
    `DEFAULT_PERSON_SORT`, `PERSON_SORT_CHOICES`, `PERSON_SORT_ORDER`,
    `filter_by_event`, `filter_by_team`, `filter_by_year`, `person_photos_count`,
    `person_years`, `public_people`;
  - `person_team_choices()` — список `(str(pk), str(team))`:
    - id команд из членств видимых людей:
      `TeamMembership.objects.filter(person__in=visible_people()).values_list("team_id", flat=True)`;
    - id основных команд видимых фото с отметкой видимого человека:
      `PhotoPerson.objects.filter(person__in=visible_people(), photo__status=PUBLISHED, photo__deleted_at__isnull=True).exclude(photo__team__isnull=True).values_list("photo__team_id", flat=True)`;
    - id дополнительных команд:
      `PhotoTeam.objects.filter(photo__photo_persons__person__in=visible_people(), photo__status=PUBLISHED, photo__deleted_at__isnull=True).values_list("team_id", flat=True)`;
    - `Team.public.published().filter(pk__in=ids).order_by("name")`;
    - подпись — `str(team)` («Название (Город)»).
  - `person_event_choices()` — список `(str(pk), str(event))`:
    - id событий из `PhotoPerson.objects.filter(person__in=visible_people(), photo__status=PUBLISHED, photo__deleted_at__isnull=True, photo__event__isnull=False).values_list("photo__event_id", flat=True)`;
    - `Event.public.published().filter(pk__in=ids).order_by(F("year").desc(nulls_last=True), "name")`;
    - подпись — `str(event)` («Название (год)»).
  - `person_year_choices()` — `[(str(year), str(year)) for year in sorted(person_years(), reverse=True)]`.
  - `person_filters(request)` → `ListFilters`:
    - `teams = person_team_choices()`, `events = person_event_choices()`,
      `years = person_year_choices()`;
    - `team = selected_value(request, "team", {v for v, _ in teams})`,
      `event = selected_value(request, "event", {v for v, _ in events})`,
      `year = selected_value(request, "year", {v for v, _ in years})`,
      `sort = selected_value(request, "sort", set(PERSON_SORT_ORDER)) or DEFAULT_PERSON_SORT`;
    - `queryset = public_people()`; при `team` — `filter_by_team(queryset, int(team))`,
      при `event` — `filter_by_event(queryset, int(event))`,
      при `year` — `filter_by_year(queryset, int(year))`;
    - при `sort == "photos"` — `queryset = queryset.annotate(photos_total=person_photos_count())`;
    - `queryset = queryset.order_by(*PERSON_SORT_ORDER[sort])`;
    - `FilterPanel`: поля `team` («Команда», «Все команды»), `event` («Событие»,
      «Все события»), `year` («Год», «Все годы»); `sort` из `PERSON_SORT_CHOICES`;
      `has_active=bool(team or event or year)`;
      `reset_url=_reset_url(request, sort, DEFAULT_PERSON_SORT)`;
    - `query = _query({"team": team, "event": event, "year": year, "sort": "" if sort == DEFAULT_PERSON_SORT else sort})`;
    - вернуть `ListFilters(queryset=queryset, panel=panel, query=query)`.
  - Импорт `PhotoPerson`, `PhotoTeam` из `apps.photos.models` и
    `TeamMembership` из `apps.catalog.models` — внутри функций, чтобы
    не создавать цикл при загрузке приложений.
- `apps/catalog/views.py`: в `person_list` заменить импорт и вызов
  на `person_filters(request)` (импортировать `person_filters` из
  `apps.catalog.filters`). Если `public_people` больше нигде в `views.py`
  не используется — убрать из импорта.
- `templates/catalog/person_list.html`:
  - после `</header>` добавить блок как в `team_list.html`:
    `{% if filters.fields or filters.sort %}{% include "catalog/partials/filters.html" %}{% endif %}`;
  - пустое состояние: `{% elif filters.has_active %}` — блок
    «По выбранным условиям ничего не найдено» с кнопкой сброса
    (`filters.reset_url`); иначе — прежнее «В архиве пока нет людей».
  - `{% trans %}` для новых строк; шаблон не сравнивает `request.GET`.
- `templates/catalog/partials/filters.html` менять не нужно, если поля
  описываются теми же `SelectField`; проверить, что панель выводит три поля
  и сортировку.
- Проверка: `uv run python manage.py check`; быстрый ручной запрос через
  тестовый клиент не обязателен — основной прогон в шаге тестов.

Файлы:
- apps/catalog/filters.py
- apps/catalog/views.py
- templates/catalog/person_list.html

### 4. [ ] **Тесты фильтров списка людей**

- Новый `tests/test_person_filters.py` (по образцу
  `tests/test_catalog_filters.py`), `pytestmark = pytest.mark.django_db`.
  Фабрики: `PersonFactory`, `TeamFactory`, `EventFactory`, `PhotoFactory`,
  `PhotoPersonFactory`, `TeamMembershipFactory`; `PhotoTeam` создаётся
  `PhotoTeam.objects.create(photo=..., team=...)` или
  `photo.extra_teams.add(team)`.
- Проверить:
  - справочники:
    - команда с опубликованным человеком через членство попадает в `team`;
    - команда, где человек отмечен на видимом фото (основная и дополнительная),
      попадает в `team`;
    - черновая, скрытая, удалённая и слитая команда не попадает;
    - команда с только черновым/скрытым человеком не попадает;
    - событие с видимым человеком на видимом фото попадает в `event`;
    - событие, где человек только через `EventTeam` без фото, не попадает;
    - годы: из `Photo.year` видимых фото с отметкой человека, из членств
      (диапазон, одиночный год, открытый период по `fallback_year`);
    - черновые, скрытые, удалённые и слитые фото и люди не создают вариантов;
  - фильтр по команде:
    - находит через членство;
    - находит через основную команду фото;
    - находит через дополнительную команду фото;
    - при обеих связях человек один раз (без дублей);
    - фото без отметки человека и фото с отметкой другого человека не подходят;
    - черновое и удалённое фото не подходят;
  - фильтр по событию:
    - находит отмеченного на видимом фото события;
    - не находит людей команды-участницы без фото события;
    - черновое и удалённое фото события не подходят;
  - фильтр по году:
    - год фото с отметкой человека;
    - диапазон членства (начало, середина, конец);
    - открытый период (`year_from` без `year_to`) по `fallback_year` команды;
    - `year_to` без `year_from` — только этот год;
    - год вне диапазона не находит;
    - черновое, удалённое и слитое фото не учитываются;
    - год членства человека с черновым статусом не учитывается (человек
      не в видимой выборке);
  - комбинации «И»: команда + год, команда + событие;
  - сортировка:
    - по имени по умолчанию; `first_name_only` сортируется по имени, а не
      по скрытой фамилии; `hidden` в конце при обеих сортировках;
    - `sort=photos` считает только видимые фото с отметкой человека,
      черновые и удалённые не считает; при равенстве — по имени;
    - неизвестный `sort` → по имени;
    - сортировка не считается активным фильтром (`has_active is False`);
    - `reset_url` сохраняет сортировку;
  - невалидные параметры (`team=abc`, `team=99999`, `team=<черновая команда>`,
    `event=abc`, `year=abc`, `year=9999`) не сужают выдачу;
  - `canonical`: валидные фильтры сохраняются, мусор и `page` отбрасываются,
    неизвестный `sort` отбрасывается;
  - панель: поля `team`, `event`, `year`, `sort`, выбранные значения,
    форма GET; вторая страница — `noindex, follow`;
  - N+1: число запросов на странице списка с фильтрами не растёт
    при увеличении числа людей (через `CaptureQueriesContext`, как
    в `test_photo_identify.py` / `test_moderation_user.py`);
  - пустое состояние с активными фильтрами и без них.
- Существующие `tests/test_person_list.py`, `tests/test_catalog_filters.py`,
  `tests/test_public_lists.py`, `tests/test_public_queries.py` остаются
  зелёными.
- Проверка: `uv run pytest tests/test_person_filters.py tests/test_person_list.py tests/test_catalog_filters.py -q`.

Файлы:
- tests/test_person_filters.py

### 5. [ ] **Тексты и локализация**

- `make i18n`.
- Проверить fuzzy-блоки в `locale/ru/LC_MESSAGES/django.po` и
  `locale/en/LC_MESSAGES/django.po`, снять флаги `fuzzy`.
- В русском каталоге пустые `msgstr` выровнять по `msgid`.
- В английском каталоге вручную заполнить новые строки: «По имени» →
  By name, «По числу фотографий» → By photo count, «Все команды» →
  All teams, «Все события» → All events, «Все годы» → All years;
  переиспользовать существующие переводы там, где строки совпадают.
- Проверка: `make i18n` без ошибок; `grep` новых строк в обоих `.po`.

Файлы:
- locale/ru/LC_MESSAGES/django.po
- locale/en/LC_MESSAGES/django.po

### 6. [ ] **Документация**

- `KODA.md` и `AGENTS.md` синхронно:
  - в разделе «Публичный интерфейс» описать фильтры `/people/`: по команде
    (членства и обе связи фото), по событию (только фото события), по году
    (членства по `roster.py` и годы видимых фото), сортировка по имени
    и по числу видимых фото; справочники только по опубликованному;
    одиночный выбор, множественный — P6-13;
  - в «Правилах для кода»: правило отбора живёт в `person_list.py` /
    `filters.py`, не в шаблоне; фильтр по команде — `Exists` по членству
    и обеим связям фото; фильтр по событию — только `Photo.event`;
    правило периодов одно — `roster.py`;
  - обновить «Текущее состояние»: версия 0.61.0, 6.12 закрыт,
    следующий — 6.13 (множественный выбор, отложен) / по решению владельца.
- `.koda/plans/community-contribution.md`: 6.12 — готово (0.61.0).
- `.koda/backlog.md`: P6-12 — готово (0.61.0).
- Проверка: `grep` по обоим файлам и планам.

Файлы:
- KODA.md
- AGENTS.md
- .koda/plans/community-contribution.md
- .koda/backlog.md

### 7. [ ] **Финальная проверка и bump версии**

- Навык `semver-checker`: тип бампа **minor** (новая возможность — фильтры
  списка). Обновить `pyproject.toml`: `0.60.0` → `0.61.0`, выполнить
  `uv lock`.
- `make lint && make test` — оба зелёные. Миграций нет, схема не меняется;
  `make test-fresh` не нужен.
- Коммит: заголовок на простом английском, в повелительном наклонении,
  до 72 символов, с префиксом `step 7:`; в теле — строка
  `Bump version: 0.60.0 → 0.61.0 (minor)`.
- Squash-merge в `master` делает владелец после запуска (скрипт merge
  не выполняет): проверить `git diff --stat feature/people-filters master`,
  затем слить и удалить ветку.
- Проверка в браузере (после слияния): `/people/` с телефона — фильтры
  по команде, событию и году, сортировка, сброс, пагинация сохраняет
  параметры.

Файлы:
- pyproject.toml
- uv.lock

---

## 5. Тесты (сводка)

| Что проверяем | Где |
|---|---|
| Справочники, отбор по команде/событию/году, сортировка, невалидные параметры, `canonical`, панель, N+1 | `tests/test_person_filters.py` |
| Список людей и порядок по публичному имени не сломаны | `tests/test_person_list.py` |
| Общие фильтры каталога не сломаны | `tests/test_catalog_filters.py` |
| Публичные выборки | `tests/test_public_queries.py`, `tests/test_public_lists.py` |

---

## 6. Риски и как их снимаем

| Риск | Как снимаем |
|---|---|
| Открытые периоды членств считаются по-разному в составе и фильтре | Правило одно — `roster.py`; `team_fallback_years()` вынесен туда, тест на открытый период |
| Дубли людей из-за join'ов по фото и членствам | Отбор через `Exists`, без join'ов; `Count(..., distinct=True)` для сортировки |
| Утечка скрытой фамилии через сортировку или фильтры | Только `_hidden`/`_sort_name` и `public_name`; фильтры фамилию не раскрывают |
| Черновые и удалённые объекты в справочниках | Справочники строятся по `visible_people()`, `Team.public.published()`, `Event.public.published()` и видимым фото |
| N+1 на справочниках и карточках | Справочники — батч-запросы, карточка без фото и команд; тест на число запросов |
| Цикл импортов `catalog` ↔ `photos` | Импорт моделей `photos` внутри функций; `manage.py check` |
| Производительность фильтра по году | Годы считаются батчем по всем видимым людям (архив небольшой); при росте — перенести в SQL с денормализацией |

---

## 7. Ворота

- `/people/` открывается анонимно; фильтры по команде, событию и году
  и сортировка работают по отдельности и вместе; невалидный параметр
  не сужает выдачу; `canonical` чистый; черновики, скрытые, удалённые
  и слитые не попадают ни в выдачу, ни в справочники.
- Фильтр по команде находит и через членство, и через основную и
  дополнительную команду фото; фильтр по событию не берёт `EventTeam`;
  год учитывает членства по `roster.py` и годы видимых фото.
- `make lint && make test` зелёные, версия 0.61.0, `KODA.md` и `AGENTS.md`
  синхронны.

---

## 8. Прогресс

| # | Шаг | Статус |
|---|---|---|
| 1 | Документы-задачи | [ ] |
| 2 | Правила отбора и сортировки людей | [ ] |
| 3 | Справочники и `person_filters()` | [ ] |
| 4 | Тесты фильтров списка людей | [ ] |
| 5 | Тексты и локализация | [ ] |
| 6 | Документация | [ ] |
| 7 | Финальная проверка и bump версии | [ ] |
