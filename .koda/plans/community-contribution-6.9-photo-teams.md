# SportMemo — подэтап 6.9: несколько команд на фото

Дата создания: 2026-12-07
Статус: **утверждён** (владелец, 2026-12-07)
Мастер-план: [`community-contribution.md`](community-contribution.md) (подэтап 6.9)
Бэклог: [`.koda/backlog.md`](../backlog.md) — задача **P6-9**
Предшественник: [`community-contribution-6.8-rules-texts.md`](community-contribution-6.8-rules-texts.md)
(6.8 закрыт в 0.49.1; текущая версия `master` — 0.49.1, 2332 теста)
Ветка: `feature/photo-teams` (создаётся на шаге 1)
База: `master`, версия 0.49.1, дерево чистое
Финал: bump **0.49.1 → 0.50.0 (minor)** + `uv lock`

> **Для новой сессии.** Первое действие — шаг 1: `git switch -c feature/photo-teams`
> от `master`. Реализацию вести строго по шагам, не переходя к следующему до проверки
> текущего. Файл плана поддерживается в актуальном состоянии: `[ ]` → `[x]` по мере
> выполнения. Отмечать шаг выполненным только после `grep`-проверки, что правки реально
> есть в целевых файлах, и после коммита.

---

## 1. Цель и границы

**Цель.** Снять ограничение «одна команда на фото». В игровых видах спорта на снимке
почти всегда две команды, а после турнира — три и больше. Сейчас вторая команда уходит
в подпись: она не находится фильтром, не появляется на странице команды, не помогает
подсказкам людей и теряется при слиянии.

**Решение владельца (2026-12-07).** Вариант C: основная команда остаётся в `Photo.team`,
дополнительные хранятся связью `PhotoTeam` через M2M `extra_teams`. Неравенство
«основная / остальные» реально и полезно:

- основная — та, к чьему альбому относится снимок (автор загружает свой архив);
- дополнительные — те, кто на снимке есть;
- для нейтрального снимка основная — указанная первой.

**Что входит:**

- модель `PhotoTeam` (through-связь) и поле `Photo.extra_teams`;
- свойства `Photo.teams`, `teams_summary`, `teams_heading`;
- модуль правил `apps/photos/teams.py` (добавление, снятие, смена основной, лимит,
  перенос связей при слиянии);
- права `can_add_team()` и `can_change_teams()` в `apps/photos/services.py`;
- формы `PhotoTeamForm` и правки в `PhotoDetailsForm`;
- блок «Команды на фото» на `/photos/<pk>/edit/` и `/photos/<pk>/contribute/`;
- вывод на странице фото, в карточке галереи и в админке;
- страница команды, htmx-фрагмент, «Помогите опознать», счётчик фото;
- подсказки людей из состава всех команд фото;
- поиск по названиям команд и события;
- учёт вклада и суточный лимит;
- слияние фото и слияние команд;
- `seed_demo`, тесты, локализация, документация, версия.

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Сущность «матч» с двумя сторонами и счётом | `Event` покрывает турниры, а фото нужно знать команды, а не результат |
| Роли команд (хозяева / гости) | Нет запроса; появится вместе со счётом |
| Больше 4 команд на фото | Редкий случай; лимит можно поднять одной константой |
| Автоматическое извлечение команд из подписи | Ненадёжно; это работа автора и сообщества |
| Разделение «фото команды» и «фото с участием» | Сначала один список; разделение — после первых данных |
| Отдельная страница команд фото | Блок на правке и дополнении закрывает сценарий |
| Перекроп загруженного фото | P3-18, отдельная задача |
| API и SPA | Отложены осознанно (правила проекта) |
| Массовый бэкфилл старых фото | Вторую команду из текста не вытащить; дополняют люди |

---

## 2. Что уже есть и используется

- `Photo.team` — FK на `Team`, `SET_NULL`, `related_name="photos"`; индекс `(team, year)`.
- `PhotoPerson` (`apps/photos/models.py`) — образец связи «фото ↔ объект» с `added_by`
  и `added_at`; снимается физически, история не ведётся. `PhotoTeam` повторяет этот
  паттерн.
- `PhotoPersonRole`, `people.py` — образец модуля правил и блока на странице.
- `resolve_by_name()` (`apps/photos/services.py`) — резолв названия в объект, общий
  для команды и события.
- `PhotoDetailsForm` (`apps/photos/forms.py`) — поле `team_name`, `_resolve()`,
  `_queryset()`, `field_order`.
- `PhotoContributeForm` — показывает только пустые поля, `_fresh_photo()`,
  `_drop_field()`, `save()` через `update_fields`.
- `completeness.py` — «Команда» заполнена, если `team_id is not None`; SQL-копия
  `empty_fields_q()`.
- `identify.py` — отбор неполных и фильтр по `team__slug`.
- `team_detail()` (`apps/catalog/views.py`) — `filter(team=team)`, `gallery_filter`.
- `grid()` (`apps/photos/views.py`) — `filter(team__slug=team)`.
- `photos_count()` (`apps/core/shortcuts.py`) — `Count("photos", ...)`.
- `with_people_flag()` — общая подготовка карточек (`has_people`).
- `_merge_relations()` у `Photo` и `Team`.
- `PhotoAdmin`, `PhotoPersonInline`, `EventTeamInline` — образцы инлайнов.
- `seed_demo` — фото создаются в `_seed_photos()`, события и участники — в `_seed_events()`.
- `contributions.py` — `ContributionCount`, `field_limit_reached()`, `photo_contributors()`.
- `search/indexing.py` — `_photo_text()` индексирует только `title` и `caption`.

---

## 3. Решения

### 3.1 Модель

```python
class PhotoTeam(TimeStampedModel):
    """Дополнительная команда на фото (основная живёт в Photo.team)."""

    photo = models.ForeignKey(
        Photo, on_delete=models.CASCADE, related_name="photo_teams"
    )
    team = models.ForeignKey(
        "catalog.Team",
        on_delete=models.CASCADE,
        related_name="+",
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    added_at = models.DateTimeField(auto_now_add=True)

    history = HistoricalRecords()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["photo", "team"], name="unique_photo_team"),
        ]
```

```python
# в Photo
extra_teams = models.ManyToManyField(
    "catalog.Team",
    through="PhotoTeam",
    through_fields=("photo", "team"),
    related_name="extra_photos",
    blank=True,
    verbose_name=_("ещё команды"),
)
```

Почему through-модель, а не простой M2M:

- `added_by` и `added_at` нужны суточному лимиту вклада и блоку «Подпись дополнили»;
- связь симметрична `PhotoPerson`, и правила вклада не заводят второй журнал;
- `PhotoTeam` — не содержательная сущность: `deleted_at` у неё нет, снятие физическое,
  как у `PhotoPerson` (инвариант № 9 касается объектов с `deleted_at`).

`related_name="photo_teams"` у `PhotoTeam.photo` нужен для списка связей
(`photo.photo_teams.all()`), у `PhotoTeam.team` стоит `"+"`: обратная связь
не нужна, а вторая связь «фото, где команда дополнительная» уже есть у M2M
(`team.extra_photos`). Два имени на одно и то же только путали бы.

### 3.2 Инварианты

1. **Всего не больше 4 команд:** одна основная + до трёх дополнительных.
   Константа `MAX_PHOTO_TEAMS = 4` в `apps/photos/teams.py`.
2. **Основная не входит в дополнительные.** Проверяется в сервисе и форме; при смене
   основной старая связь удаляется. БД-констрейнт не выразить: сравнение идёт между
   колонкой `Photo.team_id` и строкой другой таблицы.
3. **Дополнительные без основной запрещены.** Если `extra_teams` непусто, `team`
   обязателен. Проверка в `PhotoDetailsForm.clean()` и в сервисе снятия основной.
4. **Лимит проверяет сервис, а не представление.** `add_team()` возвращает `None`
   или связь; представление только показывает сообщение. Так же устроены люди.
5. **Слияние может превысить 4 команды.** Это осознанно: терять данные при слиянии
   дубликатов хуже, чем временно показать пять команд. Модератор разберётся вручную.

### 3.3 Права

| Действие | Кто | Функция |
|---|---|---|
| Добавить дополнительную команду на опубликованное чужое фото | любой вошедший | `can_add_team()` = `can_contribute_photo()` |
| Добавить на черновик | автор и модератор области | `can_add_team()` |
| Снять дополнительную команду | автор, модератор, доверенный на опубликованном | `can_change_teams()` |
| Сделать дополнительную основной | автор, модератор, доверенный на опубликованном | `can_change_teams()` |
| Сменить или очистить основную в полной форме | автор и модератор области | `can_edit_photo()` |
| Увидеть блок | вошедший с любым из прав | контекст страницы |

`can_change_teams(user, photo)` живёт рядом с `can_remove_person()`:

```python
def can_change_teams(user, photo) -> bool:
    if user is None or not user.is_authenticated:
        return False
    if can_edit_photo(user, photo):
        return True
    return user.is_trusted and photo.is_public
```

Расширять `can_edit_photo()` нельзя: доверенный получает узкое действие «сделать
основной» и снятие отметки, но не полную правку чужих метаданных. Две способности
независимы, как `is_trusted` и `is_moderator`.

Посторонним — **404, а не 403**: не раскрываем существование чужого черновика.

### 3.4 Лимиты

- **4 команды на фото** — предел сервиса, а не БД.
- **Суточный лимит вклада:** добавление дополнительной команды считается за одно поле.
  `ContributionCount` получает `teams`; `field_limit_reached()` сравнивает
  `fields + teams >= DAILY_FIELD_LIMIT`. Снятие и смена основной лимит не расходуют.
- Автор фото, доверенный и модератор не ограничены — через существующий `limits_apply()`.

### 3.5 Подписи и вывод

- `Photo.teams` — кортеж: основная (если есть) + дополнительные по алфавиту.
  Дубликаты отсекаются.
- `Photo.teams_summary` — для карточки: одна команда — её название; несколько —
  `«Соколы, ещё 1»`. Шаблон печатает готовое.
- `Photo.teams_heading` — `«Команда»` / `«Команды»` для страницы фото.
- На странице фото — полный список; на карточке — основная и «ещё N».
- Ссылка на команду — только если `team.is_published`; черновик выводится текстом.

### 3.6 Публичные выборки и счётчики

- **Страница команды:** `visible_photos().filter(Q(team=team) | Q(extra_teams=team)).distinct()`.
- **htmx-фрагмент:** `Q(team__slug=team) | Q(extra_teams__slug=team)` + `distinct()`.
- **«Помогите опознать»:** справочник команд собирается из обеих связей; фильтр —
  по обеим; `distinct()`.
- **Счётчик фото команды:** новая `team_photos_count()` в `apps/core/shortcuts.py`:

```python
def team_photos_count():
    main = Q(photos__status=Status.PUBLISHED, photos__deleted_at__isnull=True)
    extra = Q(
        extra_photos__status=Status.PUBLISHED,
        extra_photos__deleted_at__isnull=True,
    )
    return (
        Count("photos", filter=main, distinct=True)
        + Count("extra_photos", filter=extra, distinct=True)
    )
```

  Складывать два `Count` можно: у фото ровно одна основная команда, а команда
  не может быть одновременно основной и дополнительной (инвариант 3.2), поэтому
  двойного счёта нет. `Count("pk", distinct=True)` здесь не годится: он считает
  команды, а не фотографии. `photos_count()` для события и года не меняется.
  Заменить на `team_photos_count()` в `catalog/filters.team_filters()` и
  `search/services._teams()`.
- **Карточки:** `with_people_flag()` дополнительно делает
  `prefetch_related("photo_teams__team")`. Это общая точка подготовки карточек,
  и без неё `teams_summary` даст запрос на каждую карточку. Docstring обновить:
  функция готовит данные карточки, а не только флаг людей.

### 3.7 Слияние

**Фото (`Photo._merge_relations`):**

1. Перенести `PhotoTeam` источника в канон с проверкой `(photo, team)`:
   дубль удалить, иначе `link.photo = target`.
2. Если у канона уже есть другая основная, а у источника основная заполнена —
   добавить основную источника в `extra_teams` канона (если её там нет).
3. Заполнить пустые поля канона, как сейчас (`team_id` входит в `filled`).

**Команда (`Team._merge_relations`):**

1. `self.photos.update(team=target)` — как сейчас.
2. Удалить `PhotoTeam` с `team=target` у фото, которые только что получили `target`
   основной: иначе одна команда окажется и основной, и дополнительной.
3. Перенести остальные `PhotoTeam` с `team=self` на `target` с дедупликацией.

### 3.8 Миграция

- `CreateModel PhotoTeam` + `AddField Photo.extra_teams`.
- Обратная миграция — удаление поля и модели.
- Бэкфилла нет: у старых фото `team` уже основная, дополнительные неизвестны.
- После миграции — `make test-fresh` (иначе тестовая база останется старой).

### 3.9 UX

**Полная правка `/photos/<pk>/edit/`:**

- поле «Команда» в форме данных — **основная**; help text объясняет разницу;
- под формой, до блока людей, стоит блок «Команды на фото»: список, форма добавления,
  кнопки «Сделать основной» и «Убрать»;
- если человек меняет основную на другую, старая основная автоматически уходит
  в дополнительные (если есть место). Очистка поля при пустых дополнительных просто
  убирает команду. Очистка при непустых — ошибка «Укажите основную команду».

**Дополнение `/photos/<pk>/contribute/`:**

- если основная пуста, поле «Команда» показывается как заполнение пустого;
- если основная заполнена, поля нет, но блок «Команды на фото» доступен;
- добавить дополнительную может любой вошедший; снять и сменить основную — только
  по `can_change_teams()`.

**Страница фото:**

- `dt` «Команда» или «Команды», `dd` — список ссылок;
- ссылка «Дополнить сведения» показывается, если есть пустые поля, нет людей **или**
  можно добавить команду (`can_add_teams`). Иначе блок команд был бы недоступен
  с полного фото.

### 3.10 Вкладчики

- `ContributionCount(fields, people, teams)`.
- `contributions_today()` считает `PhotoTeam` с `added_by=user`, `added_at >= since`,
  исключая свои фото.
- `field_limit_reached()` — `fields + teams >= DAILY_FIELD_LIMIT`.
- `photo_contributors()` добавляет `link.added_by` из `photo.photo_teams`, кроме автора
  фото. Блок «Подпись дополнили» остаётся, но теперь называет и тех, кто добавил
  команды.

### 3.11 Поиск

`_photo_text()` дополняется названиями команд и события:

```python
def _photo_text(photo) -> str:
    teams = [team.name for team in photo.teams]
    event = photo.event.name if photo.event_id else ""
    return _join([photo.title, photo.caption, event, *teams])
```

- В `search_reindex` добавить `prefetch_related("photo_teams__team", "event")`.
- В сигналах пересчёта — один объект, запросы не растут с архивом.
- Публичность отсекает выдача (`public.published()`), как и для `title`/`caption`.

---

## 4. Шаги

### 1. [ ] **Ветка**

- Навыки: `koda-coder`.
- Файлы: —
- Содержание: `git switch -c feature/photo-teams` от `master`.
- Критерий: ветка создана, `git status` чист, версия 0.49.1, тесты 2332.

### 2. [ ] **Модель и миграция**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/models.py`;
  - `apps/photos/migrations/00XX_photo_teams.py` (создаётся `makemigrations`).
- Содержание:
  - `PhotoTeam(TimeStampedModel)` с `photo`, `team`, `added_by`, `added_at`
    и `HistoricalRecords()`;
  - `UniqueConstraint(photo, team)` и индекс по `team`;
  - `Photo.extra_teams = ManyToManyField(..., through="PhotoTeam", related_name="extra_photos")`;
  - `verbose_name` и `verbose_name_plural` на русском через `gettext_lazy`;
  - docstring: почему through, почему основная отдельно, почему снятие физическое.
- Критерий: `make migrations` создаёт одну миграцию; `make migrate` проходит;
  `make test-fresh` зелёный; `makemigrations --check` чист.

### 3. [ ] **Свойства модели**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/models.py`.
- Содержание:
  - `Photo.teams` — кортеж основной и дополнительных без дублей, дополнительные
    по алфавиту;
  - `Photo.teams_summary` — «название» или «название, ещё N»;
  - `Photo.teams_heading` — «Команда» / «Команды»;
  - `Photo.extra_team_names` — список имён (для поиска и тестов).
- Критерий: unit-тесты свойств зелёные; при пустой основной и пустых дополнительных
  `teams == ()`, `teams_summary == ""`; при одной — её название; при трёх —
  основная и «ещё 2».

### 4. [ ] **Модуль правил `apps/photos/teams.py`**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/teams.py` (новый).
- Содержание:

```python
MAX_PHOTO_TEAMS = 4

def photo_teams(photo) -> tuple: ...
def teams_limit_reached(photo) -> bool: ...
def team_queryset(photo, user): ...       # видимость для резолва
def resolve_team(photo, user, value): ... # резолв названия
def add_team(photo, team, user) -> PhotoTeam | None: ...
def remove_team(photo, link) -> bool: ...
def set_primary_team(photo, team, user) -> bool: ...
def replace_primary(photo, old_team, new_team, user) -> None: ...  # смена в полной форме
def merge_photo_teams(source, target) -> None: ...
def merge_team_links(source_team, target_team) -> None: ...
```

  - `team_queryset`: опубликованные команды вида спорта + свои черновики + уже
    привязанные команды (как `_queryset()` в `PhotoDetailsForm`);
  - `add_team`: `None`, если команда уже есть, равна основной или лимит исчерпан;
    иначе создаёт связь с `added_by=user`;
  - `remove_team`: не даёт снять основную (её меняют, а не снимают);
  - `set_primary_team`: старую основную переносит в дополнительные, новую убирает
    из дополнительных; лимит не нарушает;
  - `replace_primary`: правило полной формы — смена непустой основной сохраняет
    старую в дополнительных; очистка при непустых дополнительных — `ValueError`;
  - `merge_photo_teams` и `merge_team_links` — по разделу 3.7.
- Критерий: unit-тесты сервиса зелёные; модуль не импортирует представления и формы;
  цикла приложений нет.

### 5. [ ] **Права в сервисе**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/services.py`.
- Содержание:
  - `can_add_team(user, photo)` = `can_contribute_photo(user, photo)`;
  - `can_change_teams(user, photo)` = `can_edit_photo` или
    (`is_trusted` и `photo.is_public`);
  - docstring: почему не расширяем `can_edit_photo`, почему 404 у посторонних.
- Критерий: тесты прав зелёные; доверенный не получает `/edit/`, но получает снятие
  и смену основной на опубликованном фото; аноним — `False`.

### 6. [ ] **Формы**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/forms.py`.
- Содержание:
  - `PhotoTeamForm(BootstrapFormMixin, forms.Form)` с `team_name`, `suggestions`,
    `unresolved`, `ambiguous`; `__init__(photo, user)`; резолв через `teams.resolve_team()`;
  - в `PhotoDetailsForm`:
    - help text поля «Команда»: «Основная команда — та, к чьему альбому относится снимок»;
    - `clean()`: если `team` пуст, а дополнительные есть — ошибка;
    - `save()`: до присваивания запомнить `old_team` из базы, после сохранения
      вызвать `teams.replace_primary(photo, old_team, new_team, self.user)`;
  - `PhotoContributeForm` не меняется в полях: команды добавляются блоком, а не полем.
- Критерий: форма находит команду по названию, не угадывает неоднозначное, показывает
  ссылку «Создать команду»; смена основной через форму переносит старую в дополнительные;
  очистка при непустых дополнительных даёт ошибку.

### 7. [ ] **Представления и маршруты**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/views.py`;
  - `apps/photos/urls.py`.
- Содержание:
  - `_get_team_manageable_photo_or_404()` — `can_change_teams()`;
  - `photo_team_add(request, pk)` — POST, `can_add_team`, форма, лимит, сообщения,
    редирект `safe_next()`;
  - `photo_team_remove(request, pk, link_pk)` — POST, `can_change_teams`, связь
    ищется вместе с фото;
  - `photo_team_primary(request, pk, link_pk)` — POST, `can_change_teams`;
  - `_teams_error_page()` — по образцу `_people_error_page()`, рендерит `edit` или
    `contribute` в зависимости от `return_page` и права;
  - в `_photo_edit_context()` и `_contribute_context()` добавить `photo_teams`,
    `teams_form`, `teams_limit_reached`, `teams_max`, `can_change_teams`,
    `teams_next_url`, `teams_return_page`;
  - в `photo_detail` добавить `can_add_teams` и расширить `can_contribute`.
- Критерий: POST без права — 404; GET на POST-адрес — 405; невалидная форма — 400
  на странице-источнике; успешное добавление — сообщение и возврат на ту же страницу.

### 8. [ ] **Шаблоны блока и страниц**

- Навыки: `koda-coder`.
- Файлы:
  - `templates/photos/partials/photo_teams.html` (новый);
  - `templates/photos/photo_details.html`;
  - `templates/photos/contribute.html`;
  - `templates/photos/partials/details_fields.html`;
  - `templates/photos/photo_detail.html`;
  - `templates/photos/partials/card.html`;
  - `templates/admin/photos/photo/similar.html`.
- Содержание:
  - блок: список команд, бейдж «основная», кнопки «Сделать основной» и «Убрать»,
    форма добавления с `<datalist>`, ссылка «Создать команду» с `?next=`,
    подпись при исчерпанном лимите;
  - блок включается после формы данных и перед блоком людей на обеих страницах;
  - `details_fields.html`: help text основной команды, ссылка «Создать команду»
    остаётся;
  - страница фото: цикл по `photo.teams`, `teams_heading`, ссылки только
    на опубликованные;
  - карточка: `photo.teams_summary`;
  - админка «похожие»: `photo.teams_summary`.
- Критерий: HTML валиден, вложенных форм нет; блок работает без JavaScript; на
  странице фото нет кнопок модерации; email нигде не печатается.

### 9. [ ] **Публичные выборки и счётчики**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/core/shortcuts.py`;
  - `apps/catalog/views.py`;
  - `apps/catalog/filters.py`;
  - `apps/photos/views.py`;
  - `apps/photos/identify.py`;
  - `apps/search/services.py`.
- Содержание:
  - `team_photos_count()` и замена в `team_filters()` и `_teams()`;
  - `with_people_flag()` + `prefetch_related("photo_teams__team")`;
  - `team_detail`: `Q(team=team) | Q(extra_teams=team)`, `distinct()`;
  - `grid`: `Q(team__slug=team) | Q(extra_teams__slug=team)`, `distinct()`;
  - `identify`: справочник и фильтр по обеим связям;
  - предвыборка `photo_teams__team` в выборках, которые рисуют карточки.
- Критерий: фото с дополнительной командой видно на её странице; счётчик совпадает
  с числом карточек; дублей нет; число запросов на страницу не растёт с числом
  карточек.

### 10. [ ] **Подсказки людей из всех команд**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/people.py`.
- Содержание:
  - `_roster_ids(photo)` собирает состав всех `photo.teams`, а не только основной;
  - `_option()` принимает `team_ids` и выбирает для подписи команду из набора,
    в которой человек состоит; иначе — последнюю по годам;
  - `person_options()` и `resolve_person()` передают `team_ids`.
- Критерий: человек из второй команды стоит первым в подсказке; подпись называет
  его команду; поиск не ломается на SQLite.

### 11. [ ] **Поиск**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/search/indexing.py`;
  - `apps/search/management/commands/search_reindex.py` (или где переиндексация);
  - `tests/test_search_index.py`.
- Содержание:
  - `_photo_text()` добавляет событие и названия команд;
  - переиндексация предвыбирает `photo_teams__team` и `event`;
  - docstring: почему названия команд попадают в текст фото.
- Критерий: фото находится по названию основной и дополнительной команды; черновик
  фото в выдачу не попадает; переиндексация не делает запрос на каждое фото.

### 12. [ ] **Вклад и лимиты**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/contributions.py`;
  - `apps/photos/views.py`.
- Содержание:
  - `ContributionCount` + `teams`;
  - `contributions_today()` считает `PhotoTeam` по `added_by`/`added_at`, кроме своих
    фото;
  - `field_limit_reached()` — `fields + teams >= DAILY_FIELD_LIMIT`;
  - `photo_contributors()` добавляет `added_by` связей команд;
  - в `photo_detail` предвыбрать `photo_teams__team` и `photo_teams__added_by`:
    иначе блок вкладчиков даст запрос на каждую связь;
  - `photo_team_add` проверяет лимит до создания связи и показывает сообщение.
- Критерий: 30 полей + команд блокируют следующее добавление; 29 — нет; автор,
  доверенный и модератор не ограничены; вкладчик команды виден в блоке «Подпись
  дополнили».

### 13. [ ] **Слияние и админка**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/models.py` (`Photo._merge_relations`);
  - `apps/catalog/models.py` (`Team._merge_relations`);
  - `apps/photos/admin.py`.
- Содержание:
  - перенос `PhotoTeam` при слиянии фото по разделу 3.7;
  - перенос при слиянии команд по разделу 3.7;
  - `PhotoTeamInline` в `PhotoAdmin` (`team`, `added_by`, `added_at`);
  - `search_fields` дополняется `extra_teams__name`;
  - `extra_teams` не добавляется в `fieldsets` и `autocomplete_fields`: M2M с through
    в формах админки не редактируется.
- Критерий: слияние не теряет команды и не оставляет дублей; повторное слияние
  идемпотентно; в админке связи видны и редактируются инлайном.

### 14. [ ] **`seed_demo`**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/core/management/commands/seed_demo.py`.
- Содержание:
  - для фото с событием добавить одну команду-участницу события, отличную
    от основной, как дополнительную;
  - детерминированно по seed, `added_by=demo_user`;
  - не плодить связи при повторном запуске (`update_or_create`).
- Критерий: `make seed-demo` на чистой базе создаёт фото с двумя командами;
  повторный запуск не меняет число связей; `make seed-demo-flush` удаляет.

### 15. [ ] **Тесты**

- Навыки: `koda-coder`.
- Файлы:
  - `tests/test_photo_teams.py` (новый);
  - `tests/test_photo_upload.py`;
  - `tests/test_photo_contribute.py`;
  - `tests/test_photo_people.py`;
  - `tests/test_team_page.py`;
  - `tests/test_photo_identify.py`;
  - `tests/test_photo_gallery.py`;
  - `tests/test_photo_dedup.py`;
  - `tests/test_photo_contributions.py`;
  - `tests/test_search_index.py`;
  - `tests/test_photo_actions.py`.
- Содержание — матрица из раздела 5.
- Критерий: все тесты зелёные, в том числе на SQLite и PostgreSQL (CI); новых
  медленных тестов нет.

### 16. [ ] **Локализация и документация**

- Навыки: `koda-coder`.
- Файлы:
  - `locale/ru/LC_MESSAGES/django.po`, `locale/en/...`;
  - `KODA.md`, `AGENTS.md`;
  - `.koda/plans/community-contribution.md`;
  - `.koda/backlog.md`.
- Содержание:
  - `make i18n`, снять `fuzzy`, заполнить английские переводы вручную;
  - в правила проекта добавить раздел «Несколько команд на фото»: инварианты,
    права, лимит, подписи, поиск, слияние;
  - в мастер-плане отметить 6.9;
  - в бэклоге отметить P6-9.
- Критерий: `make i18n` не оставляет fuzzy; `make lint` чист; правила в `KODA.md`
  и `AGENTS.md` совпадают по смыслу.

### 17. [ ] **Финал**

- Навыки: `koda-coder`, `semver-checker`.
- Файлы:
  - `pyproject.toml`, `uv.lock`.
- Содержание:
  - `make lint && make test`;
  - bump **0.49.1 → 0.50.0 (minor)**;
  - `uv lock`;
  - коммит на простом английском: заголовок `feat: allow several teams on a photo`,
    тело — почему (вторая команда терялась в подписи).
- Критерий: lint и тесты зелёные; версия в `pyproject.toml` и `uv.lock` совпадает;
  дерево чистое; ветка готова к squash-merge.

---

## 5. Тестовая матрица

**`tests/test_photo_teams.py` — модель и сервис**

- `PhotoTeam` уникален по `(photo, team)`;
- `teams` возвращает основную и дополнительные без дублей;
- `teams_summary`: 0, 1, 2, 4 команды;
- `teams_heading`: «Команда» / «Команды»;
- `add_team`: добавляет, не добавляет дубль, не добавляет основную, не превышает 4;
- `remove_team`: снимает дополнительную, не снимает основную;
- `set_primary_team`: старая основная уходит в дополнительные, новая убирается
  из дополнительных, число команд не растёт;
- `replace_primary`: смена непустой основной сохраняет старую; очистка при непустых
  дополнительных — `ValueError`;
- права: аноним, обычный вошедший, автор, доверенный, модератор.

**`tests/test_photo_upload.py` / `test_photo_contribute.py`**

- шаг 2 сохраняет основную команду;
- блок добавляет дополнительную команду на своей странице;
- вкладчик добавляет команду на чужое опубликованное фото;
- вкладчик не снимает и не меняет основную;
- невалидное название — 400 и ссылка «Создать команду»;
- лимит 4 — форма заменяется подписью.

**`tests/test_team_page.py`**

- фото с дополнительной командой видно на странице этой команды;
- счётчик `photos_total` учитывает дополнительные команды;
- дублей карточек нет, если команда указана и основной, и дополнительной (битые данные).

**`tests/test_photo_identify.py`**

- фильтр по дополнительной команде находит неполное фото;
- справочник фильтра включает команды из дополнительных связей;
- невалидный `?team=` не применяется.

**`tests/test_photo_gallery.py`**

- карточка печатает `teams_summary`;
- htmx-фрагмент с `?team=<дополнительная>` не дублирует карточки;
- число запросов на страницу не растёт с числом карточек (по возможности).

**`tests/test_photo_people.py`**

- человек из второй команды стоит первым в подсказке;
- подпись называет команду, в которой он состоит;
- состав второй команды учитывается при фильтре по году.

**`tests/test_search_index.py`**

- фото находится по названию основной и дополнительной команды;
- фото находится по названию события;
- черновик фото не попадает в публичную выдачу.

**`tests/test_photo_contributions.py`**

- добавление команды считается за поле;
- 30 полей + команд блокируют следующее добавление;
- автор, доверенный и модератор не ограничены;
- вкладчик команды виден в `photo_contributors()`;
- автор фото в списке вкладчиков не появляется.

**`tests/test_photo_dedup.py`**

- слияние фото переносит дополнительные команды;
- основная источника при другой основной канона уходит в дополнительные;
- дубли `(photo, team)` не создаются;
- слияние команд переносит основные и дополнительные связи;
- повторное слияние идемпотентно.

**`tests/test_photo_actions.py`**

- ссылка «Дополнить сведения» видна на полном фото, если можно добавить команду;
- кнопки «Сделать основной» и «Убрать» видны только по праву;
- на публичной странице фото кнопок модерации нет.

---

## 6. Риски

| Риск | Что делаем |
|---|---|
| N+1 в карточках из-за `teams_summary` | `prefetch_related("photo_teams__team")` в `with_people_flag()`; тест числа запросов |
| `team_photos_count()` может посчитать фото дважды | Сумма двух `Count` без пересечения: основная и дополнительная — разные множества (инвариант 3.2); тест на битые данные |
| Слияние может превысить 4 команды | Осознанно: данные важнее лимита; модератор разберётся вручную |
| Доверенный не имеет `/edit/` | Узкая кнопка «Сделать основной» в блоке, а не расширение `can_edit_photo` |
| M2M с through нельзя редактировать в форме админки | `PhotoTeamInline`, не `autocomplete_fields` |
| Старые фото не получат дополнительные команды | Бэкфилла нет; дополняют автор и сообщество |
| `PhotoContributeForm.has_fields_for()` не знает про команды | Ссылка на странице фото считается по `missing` + `can_add_teams`, а не по этой функции |
| Поиск по черновой команде | Название уже видно на фото по правилу «черновик выводится текстом»; публичность отсекает выдачу |

**Решения владельца по открытым вопросам (2026-12-07) — все «нет»:**

1. Пункт «Ещё команды» в блоке «Чего не хватает» **не показывается**: нельзя знать,
   что на снимке есть вторая команда, и ложный пропуск был бы на каждом фото.
2. Снятие дополнительной команды **не считается вкладом**: лимит стоит на добавление,
   а снятие — исправление.
3. Отдельной подписи «Основная команда» в карточке галереи **нет**: `teams_summary`
   называет основную первой, а на карточке тесно.

---

## 7. Чек-лист сессии

- [ ] Ветка `feature/photo-teams` от `master`, дерево чистое.
- [ ] Модель, миграция, `make test-fresh`.
- [ ] Свойства модели и модуль `teams.py`.
- [ ] Права и формы.
- [ ] Представления, маршруты, блок на двух страницах.
- [ ] Страница фото, карточка, админка.
- [ ] Страница команды, фрагмент, «Помогите опознать», счётчик.
- [ ] Подсказки людей, поиск, вклад и лимиты.
- [ ] Слияние фото и команд, `seed_demo`.
- [ ] Тесты, локализация, документация.
- [ ] `make lint && make test`, bump 0.50.0, `uv lock`, коммит.
