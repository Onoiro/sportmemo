# SportMemo — поиск, сортировка и инициалы в списке людей (P6-17)

Дата создания: 2026-12-27
Статус: **утверждён** (владелец, 2026-12-27)
Бэклог: [`.koda/backlog.md`](../backlog.md) — задача **P6-17**
Предшественник: [`community-contribution-6.12-people-filters.md`](community-contribution-6.12-people-filters.md)
(6.12 закрыт в 0.61.0)
Ветка: `feature/people-list-search-sort`
База: `master` (0.67.1), дерево чистое
Финал: bump **0.67.1 → 0.68.0 (minor)** + `uv lock`

> **Запуск через `run-plan.sh`.**
>
> ```bash
> .koda/scripts/run-plan.sh .koda/plans/people-list-search-sort.md \
>     --all --branch feature/people-list-search-sort
> ```
>
> Каждый шаг плана — одна сессия Koda и один коммит. Шаг считается
> выполненным только при наличии коммита и отметки `[x]` в заголовке
> и в таблице «Прогресс». Между шагами не переходить, пока текущий
> не проверен. Отмечать шаг выполненным только после `grep`-проверки,
> что правки реально есть в целевых файлах.

---

## 1. Цель и границы

**Цель.** Сделать список людей `/people/` удобным для поиска конкретного
человека: поиск по имени и фамилии, один селект сортировки с направлением,
счётчик фото на карточке, инициалы вместо пустого места, мобильный
фильтр-бар, SEO-правило для поисковой выдачи. Заодно закрыть расхождение:
`ABOUT.md` и `/rules/` обещают «имя и первая буква фамилии» при
`first_name_only`, а код выводил только имя.

**Что входит:**

- `first_name_only`: `public_name` = «Алексей С.», сортировка по первой
  букве фамилии, отчество убрать из поискового индекса, обновить
  Schema.org, инициалы;
- сортировка одним селектом: семь вариантов, скрытые имена всегда в конце,
  `birth_year` с `nulls_last`;
- счётчик видимых фото на карточке; «Пока нет снимков» при нуле;
- поиск по списку людей `?q=` через `search_vector` и `build_search_query()`
  (правило видимости одно, поведение совпадает с общим поиском);
- при непустом `q`: `noindex, follow`, canonical не выводится;
- мобильный фильтр-бар: поиск и сортировка сверху, фильтры под `<details>`
  «Фильтры (N)»;
- пустой экран: сброс и ссылка на общий `/search/?q=…`;
- инициалы из публичного имени, шесть приглушённых оттенков; призыв
  загрузить фото на странице человека без снимков;
- обновление `ABOUT.md`, `README.md`, `KODA.md`, `AGENTS.md`, backlog.

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Алфавитный указатель по буквам | Пока хватает поиска; вернуться, когда людей станет много |
| Фильтр «без фото» | Отдельная задача, позже |
| Множественный выбор значений фильтров | Задача **P6-13**, отложена |
| Сортировка по имени (не по фамилии) | В спортивном архиве ищут по фамилии; не добавляем пока |
| Фильтр по виду спорта | `Person` не привязан к виду спорта (инвариант № 1) |
| API и SPA | Отложены осознанно (правила проекта) |

---

## 2. Принятые решения

1. **Вариант А:** при `first_name_only` публичное имя — «Имя Ф.»
   (первая буква фамилии с точкой; фамилии нет — только имя). Год рождения
   остаётся видимым, как сейчас.
2. **Отчество не индексируется при `first_name_only`.** `_person_text`:
   `public_name`, `first_name`, `bio`; для `full` — ещё `middle_name`,
   `last_name`, варианты имён; `hidden` — пустой текст.
3. **Поиск списка — через `search_vector` и `build_search_query()`**, как
   общий поиск: регистр, «е/ё», порядок слов, частичные слова. Тесты —
   с `skipif` по вендору, как `tests/test_search_ui.py`, и в шаге проверки
   явно убедиться, что на PostgreSQL они **не skipped**.
4. **SEO при `q`:** `noindex=True`, `nofollow=False`, canonical не
   выводится вовсе. Для этого `page_meta(..., include_canonical=False)`:
   `canonical=""`, `og_url` — текущий полный адрес.
5. **Один селект сортировки**, значения: `surname_asc` («Фамилия: А → Я»,
   дефолт), `surname_desc` («Фамилия: Я → А»), `birth_asc`
   («Сначала старшие»), `birth_desc` («Сначала младшие»), `photos_desc`
   («Больше фото»), `photos_asc` («Меньше фото»), `recent`
   («Недавно добавленные»). Старые `name` → `surname_asc`, `photos` →
   `photos_desc` нормализуются как алиасы и не попадают в URL и `canonical`.
6. **Инициалы:** из публичного имени: первая буква имени + первая буква
   фамилии («АС»); фамилии нет — одна буква имени; `hidden` — иконка
   `bi-person`. Палитра — шесть приглушённых оттенков, тон детерминированно
   по `pk`, проверить контраст в обеих темах и осях.
7. **Мобильный фильтр-бар:** поиск и сортировка видны всегда; команда,
   событие, год — внутри `<details>` с подписью «Фильтры (N)» (N — число
   выбранных, без `q` и сортировки); на десктопе поля раскрыты CSS-правилом,
   `summary` скрыт.
8. **Инициал фамилии в полнотекстовом индексе не работает:** PostgreSQL
   отбрасывает однобуквенные токены (`to_tsvector('russian','Алексей С.')`
   даёт только `алекс`). Это осознанно: поиск по полной фамилии при
   `first_name_only` закрыт, по имени работает. Тесты это фиксируют.

---

## 3. Что уже есть и используется

- `apps/catalog/models.py`: `Person.public_name` (при `FIRST_NAME_ONLY`
  возвращает `first_name`), `NameVisibility`, `avatar`, `avatar_preview`,
  `birth_year`, `death_year`, `middle_name`, `last_name`, `display_name`,
  `is_full_name_public`, `search_vector`.
- `apps/catalog/person_list.py`: `PERSON_SORT_CHOICES` (`name`, `photos`),
  `DEFAULT_PERSON_SORT = "name"`, `PERSON_SORT_ORDER`, `public_people()`
  (аннотации `_hidden`, `_sort_name`), `person_photos_count()`,
  `card_images()`, фильтры `filter_by_team/event/year`.
- `apps/catalog/filters.py`: `ListFilters`, `FilterPanel`, `SelectField`,
  `SelectOption`, `_select()`, `_sort_field()`, `_query()`, `_reset_url()`,
  `selected_value()`, `person_filters()`.
- `apps/catalog/views.py`: `person_list` (вызывает `person_filters()`,
  `card_images()`, `page_meta(..., canonical_query=filters.query)`).
- `apps/search/indexing.py`: `build_search_text()`, `_person_text()`,
  `build_search_query()` (режим `raw`, ` & `, префикс `:*`, регулярка
  `_WORD_RE`), `SEARCH_CONFIG = "russian"`.
- `apps/search/services.py`: `_people()` (выдача общего поиска),
  `normalize_query()`, `GROUP_LIMIT`.
- `apps/core/seo.py`: `page_meta()` (`canonical`, `noindex`, `nofollow`,
  `canonical_query`), `canonical_url()`, `absolute()`.
- `templates/partials/meta.html`: `{% if meta.canonical %}` уже не печатает
  пустой canonical.
- `templates/catalog/person_list.html`, `templates/catalog/partials/filters.html`,
  `templates/catalog/partials/person_card.html`, `templates/catalog/person_detail.html`,
  `templates/catalog/person_claim.html`, `templates/moderation/partials/person_card.html`.
- `apps/catalog/person_hero.py`, `apps/moderation/people.py` (`PersonCard`,
  `build_card()`), `apps/core/schema.py` (`person_schema()`).
- `static/css/sportmemo.css`: `.entity-card`, `.entity-card--person`,
  `.filter-bar*`, `.person-header__placeholder`.
- Тесты: `tests/test_person_page.py`, `tests/test_person_list.py`,
  `tests/test_person_filters.py`, `tests/test_search_index.py`,
  `tests/test_search_ui.py`, `tests/test_meta_tags.py`, `tests/test_seo.py`,
  `tests/test_person_claim.py`, `tests/test_moderation_people.py`.
- `tests/settings.py` наследует `config/settings.py`; база —
  PostgreSQL (`DATABASE_URL`), `skipif(connection.vendor != "postgresql")`
  в `test_search_ui.py` и `test_search_index.py`.

---

## 4. Шаги

### 1. [x] **Документы-задачи**

- `.koda/backlog.md`: добавить задачу **P6-17** в таблицу подэтапа 6:
  «Поиск, сортировка и инициалы в списке людей; первая буква фамилии при
  `first_name_only`», приоритет P2, статус «план
  [`plans/people-list-search-sort.md`](plans/people-list-search-sort.md)».
- Проверка: `grep -n "P6-17" .koda/backlog.md`.

Файлы:
- .koda/backlog.md

### 2. [x] **Публичное имя `first_name_only` и свойства инициалов**

- `apps/catalog/models.py`:
  - `Person.public_name`: при `FIRST_NAME_ONLY` → `first_name` + первая
    буква `last_name` + `.` (если фамилия после `strip` непустая); иначе
    как сейчас. Обновить docstring: остаётся имя и первая буква фамилии;
  - новое свойство `Person.initials`: буква имени + буква фамилии (по
    публичным полям; при `HIDDEN` — пустая строка; без фамилии — одна
    буква), буквы заглавные;
  - новое свойство `Person.avatar_tone`: целое 1…6 по `pk`
    (`(pk % 6) + 1`), детерминированно;
  - `Person.avatar_placeholder` (если нужен шаблону) — не заводить, если
    хватает `initials`/`avatar_tone`.
- Обновить тесты, завязанные на `public_name` при `first_name_only`:
  - `tests/test_person_page.py`: показывает «Кирилл П.», полной фамилии нет;
    `hidden` — «Имя не указано»;
  - `tests/test_person_list.py`: ожидания имени и сортировки;
  - проверить и при необходимости поправить: `tests/test_photo_people.py`,
    `tests/test_team_roster.py`, `tests/test_photo_gallery.py`,
    `tests/test_person_claim.py`, `tests/test_moderation_people.py`,
    `tests/test_moderation_user.py`, `tests/test_person_edit.py`,
    `tests/test_seed_demo.py`, `tests/test_catalog.py`.
- Проверка: `uv run pytest tests/test_person_page.py tests/test_person_list.py
  tests/test_photo_people.py tests/test_seed_demo.py -q`.

Файлы:
- apps/catalog/models.py
- tests/test_person_page.py
- tests/test_person_list.py
- tests/test_photo_people.py
- tests/test_team_roster.py
- tests/test_photo_gallery.py
- tests/test_person_claim.py
- tests/test_moderation_people.py
- tests/test_moderation_user.py
- tests/test_person_edit.py
- tests/test_seed_demo.py
- tests/test_catalog.py

### 3. [x] **Поисковый индекс и Schema.org**

- `apps/search/indexing.py` `_person_text()`: при `first_name_only`
  исключить `middle_name`, `last_name` и варианты имён; оставить
  `public_name`, `first_name`, `bio`. При `full` — как сейчас. `hidden` —
  пустой текст. Обновить docstring (почему отчество скрыто).
- `apps/core/schema.py` `person_schema()`: docstring — при `first_name_only`
  в `name` попадает «Имя Ф.»; `display_name` не используется.
- `tests/test_search_index.py`: при `first_name_only` отчество не в тексте
  индекса и не находится поиском; полная фамилия не находится; имя
  находится; тесты для `full` не сломаны.
- `tests/test_search_ui.py`: существующие тесты `first_name_only` остаются
  зелёными (имя находится, фамилия нет).
- Проверка: `uv run pytest tests/test_search_index.py tests/test_search_ui.py -q -rs`
  — в выводе не должно быть `SKIPPED` для этих тестов.

Файлы:
- apps/search/indexing.py
- apps/core/schema.py
- tests/test_search_index.py
- tests/test_search_ui.py

### 4. [x] **Сортировка одним селектом и счётчик фото**

- `apps/catalog/person_list.py`:
  - `PERSON_SORT_CHOICES` — семь вариантов и подписи (`surname_asc`,
    `surname_desc`, `birth_asc`, `birth_desc`, `photos_desc`, `photos_asc`,
    `recent`); `DEFAULT_PERSON_SORT = "surname_asc"`;
  - `normalize_person_sort(value)` — валидные значения и алиасы `name` →
    `surname_asc`, `photos` → `photos_desc`; неизвестное → дефолт;
  - `PERSON_SORT_ORDER` — таблица «значение → кортеж»: `_hidden` всегда
    первым и не переворачивается; `surname_*` — `_sort_name`; `birth_*` —
    `F("birth_year").asc/desc(nulls_last=True)`; `photos_*` — `photos_total`
    (`-` для `photos_desc`); `recent` — `-created_at`, `-pk`; при равенстве
    везде `_sort_name`, `pk`;
  - `_sort_name` для `first_name_only` — первая буква фамилии + имя
    (пустая фамилия — имя); для `full` — `last_name first_name`; `hidden` —
    пусто;
  - `public_people()` всегда аннотирует `photos_total=person_photos_count()`
    (Count только по опубликованным без `deleted_at`, `distinct=True`).
- `apps/catalog/filters.py`: `person_filters()` использует
  `normalize_person_sort()`; убрать условную аннотацию `photos_total`;
  `reset_url` и `query` — с нормализованным `sort` (дефолт не пишется).
- `apps/search/services.py`: `_people()` аннотировать
  `photos_total=person_photos_count()` (импорт внутри функции), чтобы
  карточка в общем поиске показывала то же число.
- `templates/catalog/partials/person_card.html`: строка с числом фото
  (`blocktranslate count`, склонение), при нуле — «Пока нет снимков».
- `tests/test_person_filters.py`: переписать тесты сортировки под новые
  значения и алиасы; скрытые в конце при всех сортировках; пустой
  `birth_year` в конце в обе стороны; фото по убыванию и возрастанию;
  `recent`; равенство — по имени; неизвестный `sort` → `surname_asc`;
  `reset_url`; `has_active` не зависит от сортировки.
- `tests/test_person_list.py`: порядок `first_name_only` по первой букве
  фамилии.
- Проверка: `uv run pytest tests/test_person_filters.py tests/test_person_list.py
  tests/test_search_ui.py -q`.

Файлы:
- apps/catalog/person_list.py
- apps/catalog/filters.py
- apps/search/services.py
- templates/catalog/partials/person_card.html
- tests/test_person_filters.py
- tests/test_person_list.py

### 5. [x] **Поиск по списку людей `?q=` и SEO**

- `apps/catalog/filters.py`:
  - датакласс `SearchField(name, label, value, placeholder)`; в
    `FilterPanel` — `search=None`, `collapsible=False`, `active_count=0`,
    `search_url=""` (с defaults, команды и события не ломаются);
  - `person_filters()`: `q = normalize_query(request.GET.get("q"))`
    (импорт из `apps.search.services` внутри функции);
    `search_query = build_search_query(q)` (импорт из
    `apps.search.indexing`); при `q` — `queryset.filter(search_vector=search_query)`
    и `.exclude(name_visibility=HIDDEN)`; если слов нет (`search_query is None`)
    — `queryset.none()`; `has_active` включает `q`; `active_count` — число
    выбранных `team/event/year` (без `q` и сортировки); `reset_url` без `q`
    (сортировка сохраняется); `search_url` — `/search/?q=…` (`urlencode`) при
    `q`; `query` для canonical — без `q`.
- `apps/core/seo.py`: `page_meta(..., include_canonical: bool = True)`; при
  `False` — `canonical=""`, `og_url` — текущий полный адрес. Обновить
  docstring.
- `apps/catalog/views.py` `person_list`: `has_query = bool(filters.panel.search.value)`;
  `page_meta(..., noindex=has_query, include_canonical=not has_query,
  canonical_query=filters.query)`.
- `templates/catalog/partials/filters.html`: поле поиска `type="search"`
  `name="q"` (выводится, когда `filters.search` задан).
- `templates/catalog/person_list.html`: пустое состояние с активными
  фильтрами или поиском — «Ничего не найдено», кнопки «Сбросить фильтры
  и искать по всему списку людей» (`reset_url`) и «Искать по всему архиву»
  (`search_url`, только при `q`).
- Новый `tests/test_person_search.py` (`pytestmark` — `django_db` и
  `skipif(connection.vendor != "postgresql")`):
  - поиск по имени, фамилии, регистру; «Семенов» находит «Семёнов»;
    «Иванов Сергей» и «Сергей Иванов»; частичные слова «Серг Иван»;
  - `first_name_only`: по имени находит, по полной фамилии и отчеству —
    нет; `hidden` не находит;
  - комбинация `q` + команда или год; мусор `!!!` → пусто; пагинация
    сохраняет `q`;
  - при `q`: `<meta name="robots" content="noindex, follow">` и **нет**
    `<link rel="canonical">`; без `q` — canonical есть; `og:url` при `q` —
    полный адрес;
  - пустой экран: обе кнопки; ссылка на `/search/?q=…`;
  - N+1 не растёт с числом людей.
- `tests/test_meta_tags.py`: тест на `include_canonical=False` (нет
  canonical, есть noindex follow, `og:url` не пуст).
- Проверка: `uv run pytest tests/test_person_search.py -q -rs` — **в выводе
  не должно быть `SKIPPED`**; если skipped, проверить PostgreSQL и не
  считать шаг выполненным. Плюс `tests/test_person_filters.py
  tests/test_meta_tags.py`.

Файлы:
- apps/catalog/filters.py
- apps/core/seo.py
- apps/catalog/views.py
- templates/catalog/partials/filters.html
- templates/catalog/person_list.html
- tests/test_person_search.py
- tests/test_meta_tags.py

### 6. [x] **Мобильный фильтр-бар**

- `apps/catalog/filters.py`: для людей `FilterPanel(collapsible=True,
  active_count=…, search=…)`; у команд и событий — defaults.
- `templates/catalog/partials/filters.html`: при `filters.collapsible`
  поля фильтров — внутри `<details class="filter-bar__more"><summary>…Фильтры
  (N)…</summary><div class="filter-bar__fields">…</div></details>`; поиск,
  сортировка и «Применить» видны всегда. Без `collapsible` — разметка
  прежняя.
- `static/css/sportmemo.css`: `.filter-bar__more`, `summary`,
  `.filter-bar__fields`; на `min-width: 768px` `summary` скрыт, содержимое
  раскрыто (переопределить скрытие закрытого `<details>`); на мобильном —
  свёрнуто. Проверить, что фильтры команд и событий выглядят как раньше.
- Тесты: на странице людей есть `<details>`, summary с числом выбранных,
  поле `q`, сортировка; у команд `<details>` нет.
- Браузерная проверка (desktop и mobile) на dev-сервере: первый экран
  телефона — поиск и сортировка, карточки видны без прокрутки «стены
  фильтров».
- Проверка: `uv run pytest tests/test_person_filters.py tests/test_person_search.py
  tests/test_catalog_filters.py -q`.

Файлы:
- apps/catalog/filters.py
- templates/catalog/partials/filters.html
- static/css/sportmemo.css
- tests/test_person_filters.py
- tests/test_person_search.py

### 7. [x] **Аватар с инициалами и призыв загрузить фото**

- Новый `templates/partials/person_avatar.html`: параметры `image_url`,
  `initials`, `tone`, `alt`; выводит `<img class="person-avatar">`, иначе
  `<span class="person-avatar person-avatar--initials person-avatar--tone-N">`
  или иконку `bi-person` (`aria-hidden`).
- Использование:
  - `templates/catalog/partials/person_card.html` (список и поиск);
  - `templates/catalog/person_detail.html` (шапка вместо placeholder);
  - `templates/catalog/person_claim.html`;
  - `templates/moderation/partials/person_card.html` — в
    `apps/moderation/people.py` (`PersonCard` и `build_card()`) добавить
    поля `initials`, `tone`.
- `static/css/sportmemo.css` (и при необходимости
  `static/css/theme-baseball.css`): `.person-avatar` — квадрат, размеры по
  контексту; шесть приглушённых оттенков (пыльный синий, терракота, олива,
  серо-бежевый, приглушённый бордо, пыльный шалфей) через CSS-переменные
  с учётом `data-bs-theme` и тем; проверить контраст текста.
- `templates/catalog/person_detail.html`: если у человека нет видимых фото
  (`page_obj.object_list` пуст) — блок «Фотографий пока нет», текст «Есть
  фото с этим человеком? Загрузите в архив» и кнопка на
  `{% url 'photos:photo_upload' %}`.
- Тесты: инициалы при `full`/`first_name_only`/`hidden`; полной фамилии
  в разметке нет; при фото — `<img>`; страница человека без фото содержит
  призыв и ссылку на загрузку; заявка и очередь показывают инициалы.
- Проверка: `uv run pytest tests/test_person_page.py tests/test_person_list.py
  tests/test_person_claim.py tests/test_moderation_people.py -q` + браузерная
  проверка обеих тем.

Файлы:
- templates/partials/person_avatar.html
- templates/catalog/partials/person_card.html
- templates/catalog/person_detail.html
- templates/catalog/person_claim.html
- templates/moderation/partials/person_card.html
- apps/moderation/people.py
- static/css/sportmemo.css
- static/css/theme-baseball.css
- tests/test_person_page.py
- tests/test_person_list.py
- tests/test_person_claim.py
- tests/test_moderation_people.py

### 8. [x] **Локализация и документация**

- `make i18n`; снять `fuzzy`, выровнять пустые `msgstr` в русском
  каталоге, вручную заполнить английский.
- `ABOUT.md`: убрать «Отдельного списка людей нет»; описать список людей
  с поиском, фильтрами и сортировкой; проверить строку про первую букву
  фамилии.
- `README.md`: заменить «Список людей (`/people/`) намеренно не создаём»;
  обновить «при `first_name_only` выводится только имя» → «имя и первая
  буква фамилии»; уточнить строки про title/og (полная фамилия не попадает,
  буква попадает), индекс, сортировку, поиск, инициалы, SEO при `q`.
- `KODA.md` и `AGENTS.md` синхронно: правила (`public_name`, `initials`/
  `avatar_tone`, `_person_text`, сортировка, поиск списка через
  `search_vector`, `include_canonical=False`, мобильный фильтр-бар),
  публичный интерфейс, текущее состояние, версия 0.68.0.
- Проверка: `grep` по изменённым файлам.

Файлы:
- locale/ru/LC_MESSAGES/django.po
- locale/en/LC_MESSAGES/django.po
- ABOUT.md
- README.md
- KODA.md
- AGENTS.md

### 9. [ ] **Финальная проверка и bump версии**

- Навык `semver-checker`: тип бампа **minor** — `0.67.1` → `0.68.0`,
  `uv lock`.
- `make lint && make test`; миграций нет, `make test-fresh` не нужен.
  Отдельно: `uv run pytest tests/test_person_search.py -q -rs` — без
  `SKIPPED`.
- После деплоя или на стейдже:
  `uv run python manage.py search_reindex --model person` (текст индекса
  изменился).
- Браузерная проверка: `/people/` на телефоне и десктопе — поиск,
  сортировка, фильтры под кнопкой, пустой экран, карточки без фото
  с инициалами, страница человека без фото с призывом; «Назад» возвращает
  тот же список с теми же фильтрами; темы сепия и бейсбол.
- Коммит: заголовок на простом английском, повелительное наклонение, до
  72 символов; в теле — `Bump version: 0.67.1 → 0.68.0 (minor)`.
- Squash-merge в `master` — владельцем после запуска.

Файлы:
- pyproject.toml
- uv.lock

---

## 5. Тесты (сводка)

| Что проверяем | Где |
|---|---|
| `public_name` «Имя Ф.», инициалы, тон, страница, заявка | `test_person_page.py`, `test_person_claim.py` |
| Индекс: нет отчества и фамилии при `first_name_only`, имя находится | `test_search_index.py` |
| Сортировка, алиасы, счётчик фото, карточка | `test_person_filters.py`, `test_person_list.py` |
| Поиск списка, «е/ё», порядок слов, `noindex` без canonical, пустой экран | `test_person_search.py` |
| `page_meta(include_canonical=False)` | `test_meta_tags.py` |
| Мобильный `<details>`, «Фильтры (N)» | `test_person_filters.py`, `test_person_search.py` |
| Инициалы в очереди модерации | `test_moderation_people.py` |

---

## 6. Риски и как их снимаем

| Риск | Как снимаем |
|---|---|
| Изменение `public_name` ломает ожидания в тестах и письмах | Прогон всех файлов, где встречается `public_name`; полная фамилия при `first_name_only` нигде не выводится |
| Отчество утекает в поиск | Явно убрать `middle_name` из `_person_text` при `first_name_only`; тест на поиск по отчеству |
| Инициал фамилии не индексируется PostgreSQL | Осознанно: поиск по букве не обещаем; тесты проверяют, что полная фамилия не находится, имя находится |
| Тесты поиска молча пропущены | `-rs` и проверка отсутствия `SKIPPED`; `skipif` только по вендору, CI — PostgreSQL 17 |
| `canonical` при `q` | `include_canonical=False`; тест «нет `link canonical`, есть `noindex follow`»; без `q` canonical как раньше |
| N+1 из-за счётчика фото | Аннотация `photos_total` в `public_people()` и `_people()` поиска; тест на число запросов |
| `<details>` на десктопе остаётся свёрнутым | CSS-переопределение для `min-width: 768px` и браузерная проверка; команды и события не трогаем |
| Инициалы выглядят пёстро | Шесть приглушённых оттенков, проверка контраста в четырёх сочетаниях темы и оси |
| Цикл импортов `catalog` ↔ `search` ↔ `photos` | Импорт внутри функций; `manage.py check` |

---

## 7. Ворота

- `/people/` на телефоне: поиск и сортировка видны сразу, фильтры под
  «Фильтры (N)»; поиск находит «Семенов» → «Семёнов», «Иванов Сергей» и
  «Сергей Иванов»; сортировка одним селектом, скрытые имена в конце.
- При `first_name_only` везде «Алексей С.», полной фамилии и отчества нет
  ни в разметке, ни в поиске; Schema.org и сортировка по букве фамилии
  согласованы.
- При `q` — `noindex, follow`, canonical отсутствует; без `q` — canonical
  есть.
- Карточки без фото показывают инициалы, при нуле фото — «Пока нет
  снимков»; на странице человека без фото — призыв загрузить.
- `make lint && make test` зелёные; тесты поиска выполнены на PostgreSQL
  (не skipped); `KODA.md` и `AGENTS.md` синхронны; версия 0.68.0.

---

## 8. Прогресс

| # | Шаг | Статус |
|---|---|---|
| 1 | Документы-задачи | [x] |
| 2 | Публичное имя `first_name_only` и инициалы | [x] |
| 3 | Поисковый индекс и Schema.org | [x] |
| 4 | Сортировка и счётчик фото | [x] |
| 5 | Поиск по списку и SEO | [x] |
| 6 | Мобильный фильтр-бар | [x] |
| 7 | Аватар с инициалами и призыв загрузить фото | [x] |
| 8 | Локализация и документация | [x] |
| 9 | Финальная проверка и bump версии | [ ] |
