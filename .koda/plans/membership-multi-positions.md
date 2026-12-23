# SportMemo — множественный выбор амплуа в карьере (P6-14)

Дата создания: 2026-12-22
Статус: **на утверждении** (владелец, 2026-12-22)
Бэклог: [`.koda/backlog.md`](../backlog.md) — задача **P6-14** (новая)
Предшественник: [`community-contribution-6.10-person-details.md`](community-contribution-6.10-person-details.md)
(6.10 закрыт в 0.54.0)
Ветка: `feature/membership-multi-positions`
База: `master` (0.62.0), дерево чистое
Финал: bump **0.62.0 → 0.63.0 (minor)** + `uv lock`

> **Запуск через `run-plan.sh`.**
>
> ```bash
> .koda/scripts/run-plan.sh .koda/plans/membership-multi-positions.md \
>     --all --branch feature/membership-multi-positions
> ```
>
> Каждый шаг плана — одна сессия Koda и один коммит. Шаг считается
> выполненным только при наличии коммита и отметки `[x]` в заголовке
> и в таблице «Прогресс». Между шагами не переходить, пока текущий
> не проверен. Отмечать шаг выполненным только после `grep`-проверки,
> что правки реально есть в целевых файлах.

---

## 1. Цель и границы

**Цель.** В `TeamMembership.position` сейчас хранится одна строка — одна
позиция. В бейсболе человек за сезон часто играет на нескольких позициях
(например, питчер и 3rd base), а записать их двумя строками членства
нельзя: `UniqueConstraint(team, person, role, year_from)` не даёт вторую
строку с той же командой, ролью и годом. Нужно выбирать несколько
позиций в одной строке карьеры.

**Что входит:**

- множественный выбор из списка `POSITION_CHOICES` (чекбоксы) плюс
  вариант «другое» с текстовым полем, как сейчас;
- хранение — одна строка через запятую в существующем `position`
  (вариант 1, согласован с владельцем 2026-12-22): `pitcher, 3rd base`;
- нормализация значения в одном месте (`apps/catalog/positions.py`):
  каноническое написание известных амплуа, порядок по `POSITION_CHOICES`,
  без дублей, пустые не сохраняются, незнакомые значения остаются текстом
  в конце; старые данные в базе не мигрируются, а нормализуются при
  чтении и сохранении;
- отображение: шапка страницы человека (без дублей), строки карьеры,
  состав команды, подпись в модели;
- увеличение `position.max_length` до 200 и help-text в админке;
- форма (`TeamMembershipRowForm`): `position_choice` →
  `MultipleChoiceField` с `CheckboxSelectMultiple`; «другое» остаётся
  текстовым полем; запятая в «другом» считается разделителем позиций;
- скрипт `static/js/person-form.js`: показ поля «другое» по отмеченному
  чекбоксу `other` (раньше — по значению `<select>`);
- стили группы чекбоксов в строке карьеры (телефон и десктоп);
- тесты, локализация, документация, версия.

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Отдельная модель `TeamMembershipPosition` | Не нужна, пока позиция не фильтруется и не индексируется; строка через запятую дешевле и не требует миграции данных |
| `JSONField` со списком | Дороже варианта 1 (+миграция данных, правка админки, `property`), выигрыша сейчас нет |
| Позиция в поиске и фильтрах | Не запрашивалась; позиция — текст, поиск её не индексирует |
| Позиция отметки на фото (`PhotoPerson.position`) | Это другое поле («позиция в кадре», «слева второй»), не амплуа; не трогаем |
| Автодополнение или справочник «другого» | Свободный текст остаётся свободным, как в 6.10 |

---

## 2. Решения по умолчанию (изменить можно на любом шаге)

1. **Ввод — чекбоксы, не свободный текст.** Известные амплуа выбираются
   из списка и не могут разъехаться на «pitcher» и «питчер». Свободный
   текст есть только у варианта «другое» — то же исключение, что сейчас.
2. **Хранение — строка через запятую.** Формат: `", ".join(values)`.
   Читает и пишет её только `positions.py`; шаблоны и админка работают
   со строкой, как раньше.
3. **Нормализация при сохранении и при чтении.** Известные значения
   (сравнение `casefold`) приводятся к каноническому написанию из
   `POSITION_CHOICES` и сортируются в порядке списка; дубли убираются;
   незнакомые значения идут после известных в порядке ввода; пустые
   отбрасываются. Старые строки вида «питчер» или «3rd base, pitcher»
   в базе не переписываются, но на экране и при следующем сохранении
   получают канонический вид.
4. **Запятая в «другом» — разделитель позиций.** «капитан, ветеран»
   сохранится как две позиции. Отдельной валидации «нельзя запятую»
   нет: человек не увидит ошибки, а текст не потеряется. Это же правило
   разбирает старые значения с запятой.
5. **«Другое» без текста ничего не добавляет** и ошибкой не считается:
   отметил «другое», но не заполнил — позиция просто не сохраняется.
6. **Пустой выбор — пустая строка.** Позиции необязательны, как сейчас;
   чекбокс «—» в списке не нужен: «ничего не отмечено» и есть пусто.
7. **`position.max_length` = 200.** Десять известных амплуа занимают
   около 80 символов, плюс свободный текст; 100 может не хватить.
   Меняется миграцией `catalog/0005` (`AlterField`, только метаданные
   и длина; данные не переносятся).
8. **Правило нормализации живёт в новом `apps/catalog/positions.py`**,
   который импортирует только `gettext`: его используют модель
   (`positions_label`), `person_teams.py`, форма и админка. Иначе
   модель импортировала бы `person_teams` → цикл.

---

## 3. Что уже есть и используется

- `apps/catalog/person_teams.py`: `POSITION_CHOICES`, `POSITION_OTHER`,
  `add_membership()`, `update_membership()`, `_membership_rows()`
  (группировка по `role`, `position`, `number`), `CareerMembership`,
  `career_entries()`.
- `apps/catalog/person_forms.py`: `POSITION_VALUES`,
  `TeamMembershipRowForm` (`position_choice`, `position_other`,
  `_row_is_empty()`, `clean()`, `initial` в `__init__`),
  `BaseTeamMembershipFormSet`.
- `templates/catalog/partials/person_membership_row.html` — строка
  карьеры; `templates/catalog/partials/person_memberships.html` — секция
  «Карьера» и `<template>` новой строки.
- `static/js/person-form.js`: `syncPosition(row)` смотрит на
  `select[name$="-position_choice"]` и `[data-position-other]`.
- `static/css/sportmemo.css`: `.membership-row__fields`,
  `.membership-row__field`, `.membership-row__field--team_name`.
- `apps/catalog/views.py`: `person_detail` собирает `positions` для шапки
  из `membership.position`.
- `templates/catalog/person_detail.html` (шапка и строки карьеры),
  `templates/catalog/partials/roster_list.html` (состав команды).
- `apps/catalog/models.py`: `TeamMembership.position`
  (`CharField(100, blank=True)`), `years_label`.
- `apps/catalog/admin.py`: `TeamMembershipInline`, `TeamMembershipAdmin`.
- `tests/test_person_memberships.py` (хелперы `formset_data()`,
  `row_for()`), `tests/test_person_edit.py`, `tests/test_person_page.py`.

---

## 4. Шаги

### 1. [x] **Документы-задачи**

- `.koda/backlog.md`: новая строка **P6-14** в таблице этапа 6 —
  «Множественный выбор амплуа в карьере человека (чекбоксы, строка через
  запятую)», приоритет P2, статус «в работе (план `membership-multi-positions`)»;
  в конце таблицы — ссылка на этот план, если у строки нет места для
  описания (как у P6-13).
- Ветку не создавать: её задаёт запуск `run-plan.sh --branch`.
- Проверка: `grep -n "P6-14" .koda/backlog.md`.

Файлы:
- .koda/backlog.md

### 2. [x] **Модуль позиций и модель**

- Новый `apps/catalog/positions.py`:
  - перенести из `person_teams.py`: `POSITION_OTHER`, `POSITION_CHOICES`
    (комментарий о бейсбольной специфике сохранить, инвариант № 2),
    добавить `POSITION_VALUES = {value for value, _label in POSITION_CHOICES}`;
  - `MAX_POSITION_LENGTH = 200` — предел строки позиции (его же берёт
    модель для `max_length`);
  - `split_positions(value) -> list[str]`: `value` — строка или
    последовательность; делить по запятой, `strip()`, пустые отбросить;
  - `normalize_positions(value) -> list[str]`: `split_positions`, затем
    канонизация известных (`casefold` → значение из `POSITION_CHOICES`),
    дедупликация с сохранением порядка, известные — в порядке
    `POSITION_CHOICES`, незнакомые — после них в порядке ввода;
  - `positions_label(value) -> str`: нормализовать, отбросить позиции
    с конца, пока `", ".join(...)` не влезет в `MAX_POSITION_LENGTH`;
    вернуть строку;
  - докстринги: правило нормализации одно и живёт здесь.
- `apps/catalog/models.py`:
  - `TeamMembership.position`: `max_length=MAX_POSITION_LENGTH` (200),
    `help_text=_("Несколько амплуа — через запятую.")`;
  - свойство `TeamMembership.positions_label` → `positions_label(self.position)`
    (импорт `positions` на уровне модуля безопасен: там только `gettext`);
  - импорт `from apps.catalog.positions import positions_label` — если имя
    конфликтует с одноимённым свойством, импортировать модуль и вызывать
    `positions.positions_label(...)`.
- Миграция: `uv run python manage.py makemigrations catalog` →
  `apps/catalog/migrations/0005_alter_teammembership_position.py`
  (`AlterField`, `max_length=200`, `help_text`). Данные не переносятся.
- Проверка: `uv run python manage.py check` и
  `uv run python manage.py makemigrations --check --dry-run`.

Файлы:
- apps/catalog/positions.py
- apps/catalog/models.py
- apps/catalog/migrations/0005_alter_teammembership_position.py

### 3. [x] **Сервисы членства и карточка**

- `apps/catalog/person_teams.py`:
  - убрать определения `POSITION_OTHER`, `POSITION_CHOICES`; вместо них
    импорт из `apps.catalog.positions` и **реэкспорт** (имена оставить
    доступными из `person_teams`, чтобы не ломать существующие импорты);
  - `add_membership()` и `update_membership()`: `position` писать через
    `positions_label(position)` (в `previous` для отката — тоже
    нормализованное значение);
  - `_membership_rows()`: ключ группы считать по
    `positions_label(membership.position)` — старые строки с разным
    порядком склеятся в одну строку, а `CareerMembership.position`
    получит нормализованный текст;
  - новая `person_positions(memberships) -> list[str]`: все значения из
    `memberships` через `normalize_positions`, дедупликация; порядок —
    как в `POSITION_CHOICES`, незнакомые в конце.
- `apps/catalog/views.py`: в `person_detail` заменить ручной сбор
  `positions` на `person_positions(memberships)`; импортировать функцию
  из `apps.catalog.person_teams`.
- `templates/catalog/person_detail.html`: строку карьеры печатать через
  `row.position` (уже нормализовано) — без изменений, проверить вывод.
- `templates/catalog/partials/roster_list.html`: `{{ membership.position }}`
  заменить на `{{ membership.positions_label }}`.
- Проверка: `uv run python manage.py check`; `grep` новых функций.

Файлы:
- apps/catalog/person_teams.py
- apps/catalog/views.py
- templates/catalog/partials/roster_list.html

### 4. [x] **Форма карьеры**

- `apps/catalog/person_forms.py`:
  - импорт `POSITION_CHOICES`, `POSITION_OTHER`, `POSITION_VALUES`,
    `normalize_positions`, `positions_label` из `apps.catalog.positions`
    (убрать локальный `POSITION_VALUES` и импорт из `person_teams`);
  - `position_choice = forms.MultipleChoiceField(label=_("Позиция"),
    choices=POSITION_CHOICES, required=False,
    widget=forms.CheckboxSelectMultiple)` — пустого пункта «—» нет;
  - `position_other`: `help_text=_("Заполните, если отметили «другое». "
    "Несколько позиций — через запятую.")` (строка через `gettext`);
  - `__init__` для существующей строки: `saved = normalize_positions(
    self.instance.position)`; известные значения → `initial["position_choice"]`
    (список), незнакомые → `initial["position_other"] = ", ".join(...)`;
    если незнакомые есть, добавить `POSITION_OTHER` в список выбранных;
  - `_row_is_empty()`: для `position_choice` брать `self.data.getlist(
    self.add_prefix("position_choice"))` (у `MultipleChoiceField` их
    несколько), для остальных — как раньше; пустым считать пустой список
    и пустой текст;
  - `clean()`:
    - `choices = [v for v in (cleaned.get("position_choice") or [])]`;
    - `other = (cleaned.get("position_other") or "").strip()`;
    - `values = [v for v in choices if v != POSITION_OTHER]`;
    - если `POSITION_OTHER in choices` или `other`: добавить
      `split_positions(other)` (запятая — разделитель);
    - `cleaned["position"] = positions_label(values)`;
  - `has_content` в `clean()` учитывает список выбранных позиций и текст;
    `has_changed()` работает через `MultipleChoiceField` без изменений.
- `BaseTeamMembershipFormSet`: правила дублей и лимитов не меняются —
  ключ дубля остаётся `(team, role, year_from)`, позиция в него не входит
  (две строки одной команды с разной позицией запрещены, как и раньше).
- Проверка: `uv run python manage.py check`; быстрый прогон
  `uv run pytest tests/test_person_memberships.py -q -x` покажет
  падающие тесты старого формата — их обновляет шаг 6.

Файлы:
- apps/catalog/person_forms.py

### 5. [x] **Шаблон, стили и скрипт**

- `templates/catalog/partials/person_membership_row.html`:
  - для `field.name == "position_choice"` вывести поле отдельной группой
    `membership-row__field--position_choice`: подпись «Позиция»,
    `<div class="membership-row__choices">` с циклом
    `{% for checkbox in field %}{{ checkbox }}{% endfor %}` (Django отдаёт
    каждый чекбокс с подписью), ошибки — как у остальных полей;
  - `data-position-other` на поле `position_other` оставить.
- `static/css/sportmemo.css`:
  - `.membership-row__field--position_choice { flex: 1 1 100%; }`;
  - `.membership-row__choices` и его вложенные `div`/`label`: чекбоксы
    в строку с переносом (`display: flex; flex-wrap: wrap; gap: 0.25rem
    1rem;`), без маркеров и лишних отступов; на узком экране — перенос
    в несколько строк (проверить в браузере);
  - проверить, что поле «Другая позиция» занимает обычную ячейку и
    скрывается скриптом (атрибут `hidden` работает без CSS).
- `static/js/person-form.js`:
  - `syncPosition(row)`: искать чекбокс
    `input[type="checkbox"][name$="-position_choice"][value="other"]` и
    `[data-position-other]`; `other.hidden = !(checkbox && checkbox.checked)`;
  - слушать `change` на всех чекбоксах группы
    (`row.querySelectorAll('input[name$="-position_choice"]')`), а не на
    `select`;
  - в `addRow()`: сброс `checked` у чекбоксов уже есть; после вставки
    вызвать `syncPosition(clone)` — «другое» будет скрыто до отметки.
- Без JavaScript: чекбоксы отправляются обычной формой, «другое» видно
  всегда (как раньше с `<select>`); регрессии нет.
- Проверка: `grep` классов в CSS и JS; ручная проверка не обязательна —
  вёрстка проверяется в шаге 9 в браузере.

Файлы:
- templates/catalog/partials/person_membership_row.html
- static/css/sportmemo.css
- static/js/person-form.js

### 6. [x] **Тесты**

- `tests/test_person_memberships.py`:
  - хелперы `formset_data()` и `row_for()` перевести на `QueryDict`
    (`from django.http import QueryDict`): `position_choice` принимать
    списком (или строкой) и класть через `setlist(f"{prefix}-{i}-position_choice", values)`;
    остальные поля — как раньше;
  - обновить существующие ожидания: `test_row_form_has_blank_role_and_position`
    (у `position_choice` больше нет пустого пункта — проверить, что
    choices не содержат `""` и что поле `MultipleChoiceField`);
    `test_author_adds_row` / `test_author_updates_existing_row` —
    передавать `position_choice` списком; `test_position_other_is_saved_as_text`
    и `test_unknown_position_is_shown_as_other` — с учётом разбора;
  - новые тесты:
    - выбор двух позиций (`["pitcher", "3rd base"]`) сохраняется
      строкой `pitcher, 3rd base`;
    - порядок не зависит от порядка кликов: `["3rd base", "pitcher"]`
      → `pitcher, 3rd base`;
    - дубль в выборе (`["pitcher", "pitcher"]`) сохраняется один раз;
    - «другое» + известная позиция: известная впереди, текст после
      (`pitcher, капитан`);
    - «другое» без текста ничего не добавляет;
    - «другое» с запятой (`капитан, ветеран`) даёт две позиции;
    - регистр/вариант написания (`Pitcher`) приводится к `pitcher`;
    - старые данные вне списка (`неизвестное амплуа`) показываются в
      `position_other` и сохраняются без потерь;
    - старые данные с несколькими значениями в строке
      (`3rd base, pitcher`) показываются отмеченными и сохраняются
      нормализованными;
    - `add_membership()` и `update_membership()` нормализуют `position`;
    - `_membership_rows()` склеивает членства, различающиеся только
      порядком/написанием позиции;
    - `person_positions()` дедуплицирует позиции из разных членств;
    - `positions_label` модели и `roster_list` печатают нормализованную
      строку;
    - длинный список позиций обрезается до `MAX_POSITION_LENGTH` без
      `DataError`.
- `tests/test_person_page.py`: шапка страницы человека не дублирует
  позиции (два членства с `pitcher` и `pitcher, 3rd base` → «pitcher,
  3rd base» один раз); строка карьеры печатает обе позиции.
- `tests/test_person_edit.py`: данные форм с `position_choice` списком;
  проверка, что страница правки с двумя отмеченными чекбоксами
  сохраняет обе позиции.
- Новый `tests/test_positions.py` (чистые функции, без БД):
  `split_positions`, `normalize_positions`, `positions_label` на пустых,
  пробельных, дублях, порядке, регистре, запятых, незнакомых значениях.
- Проверка: `uv run pytest tests/test_positions.py
  tests/test_person_memberships.py tests/test_person_edit.py
  tests/test_person_page.py -q`.

Файлы:
- tests/test_positions.py
- tests/test_person_memberships.py
- tests/test_person_edit.py
- tests/test_person_page.py

### 7. [x] **Локализация**

- `make i18n`.
- Проверить fuzzy-блоки в `locale/ru/LC_MESSAGES/django.po` и
  `locale/en/LC_MESSAGES/django.po`, снять флаги `fuzzy`.
- В русском каталоге пустые `msgstr` выровнять по `msgid`.
- В английском вручную заполнить новые строки: help-text позиции
  («Несколько амплуа — через запятую.» → “Separate several positions
  with commas.”), help-text «другого»; переиспользовать существующие
  переводы «Позиция», «Другая позиция», «другое».
- Проверка: `make i18n` без ошибок; `grep` новых строк в обоих `.po`.

Файлы:
- locale/ru/LC_MESSAGES/django.po
- locale/en/LC_MESSAGES/django.po

### 8. [x] **Документация**

- `KODA.md` и `AGENTS.md` синхронно:
  - в разделе «Карьера, позиция и другие имена» описать множественный
    выбор амплуа: чекбоксы из `POSITION_CHOICES` плюс «другое» с
    текстом, хранение строкой через запятую в `TeamMembership.position`,
    нормализация в `apps/catalog/positions.py` (каноническое написание,
    порядок списка, без дублей, незнакомые — в конце), запятая в
    «другом» — разделитель; старые данные не мигрируются, а
    нормализуются при чтении и сохранении;
  - в «Правилах для кода»: правило нормализации одно — `positions.py`;
    шаблоны и модель не разбирают строку сами, модель отдаёт
    `positions_label`; `max_length=200` (миграция `catalog/0005`).
- `.koda/plans/community-contribution.md`: строки подэтапов не менять,
  если 6.13 не трогаем; при необходимости — пометка в разделе этапа 6,
  что P6-14 сделана вне подэтапов.
- `.koda/backlog.md`: P6-14 — «готово (0.63.0)» (в шаге 9, после bump).
- Проверка: `grep` по обоим файлам правил.

Файлы:
- KODA.md
- AGENTS.md
- .koda/backlog.md

### 9. [x] **Финальная проверка и bump версии**

- Навык `semver-checker`: тип бампа **minor** (новая возможность —
  множественный выбор амплуа; миграция `AlterField` — только метаданные).
  Обновить `pyproject.toml`: `0.62.0` → `0.63.0`, выполнить `uv lock`.
- `make lint && make test` — оба зелёные. Появилась новая миграция —
  прогнать `make test-fresh` (одна сессия, не параллельно с другим
  прогоном).
- Коммит: заголовок на простом английском, в повелительном наклонении,
  до 72 символов, с префиксом `step 9:`; в теле — строка
  `Bump version: 0.62.0 → 0.63.0 (minor)`.
- Squash-merge в `master` делает владелец: проверить
  `git diff --stat feature/membership-multi-positions master`, затем
  слить и удалить ветку через `git branch -D`.
- Проверка в браузере (после слияния): `/people/<slug>/edit/` с телефона —
  несколько чекбоксов амплуа, «другое» показывается только при отметке,
  сохранение двух позиций, вывод в шапке карточки и в составе команды.

Файлы:
- pyproject.toml
- uv.lock

---

## 5. Тесты (сводка)

| Что проверяем | Где |
|---|---|
| `split_positions`, `normalize_positions`, `positions_label` | `tests/test_positions.py` |
| Форма, формсет, сервисы членства, карьера, `person_positions` | `tests/test_person_memberships.py` |
| Страница правки с несколькими чекбоксами | `tests/test_person_edit.py` |
| Шапка и строки карьеры на публичной странице | `tests/test_person_page.py` |
| Состав команды печатает нормализованную строку | `tests/test_team_roster.py` (добавить одну проверку) |

---

## 6. Риски и как их снимаем

| Риск | Как снимаем |
|---|---|
| Разъехались написания «pitcher» и «питчер» | Ввод только чекбоксами; известные значения канонизируются по `casefold`; `POSITION_CHOICES` — единственный источник |
| Старые строки с другим порядком/написанием дают дубли в шапке и карьере | Нормализация при чтении: `person_positions()` и `_membership_rows()` считают по `positions_label()` |
| Старые данные с запятой в «другом» ломают форму | Запятая в «другом» — разделитель; разбор одним `split_positions()` |
| Цикл импортов модель ↔ `person_teams` | Нормализация в отдельном `positions.py` без импорта моделей; модель импортирует только его |
| `MultipleChoiceField` ломает тестовые хелперы на `dict` | Хелперы переводим на `QueryDict` с `setlist()`; падение ловится на шаге 4/6 |
| Строка длиннее 100 символов | `max_length=200` миграцией `catalog/0005`; `MAX_POSITION_LENGTH = 200` в `positions.py`, `positions_label()` отбрасывает позиции с конца, пока строка не влезет, — `DataError` из базы не случится |
| Чекбоксы занимают много места на телефоне | Группа во всю ширину строки, `flex-wrap`, перенос; проверка в браузере в шаге 9 |
| Скрипт не скрывает «другое» после клонирования строки | `syncPosition(clone)` вызывается в `addRow()`, слушаются все чекбоксы группы; без JS «другое» просто видно |

Длина строки: `add_membership()` и `update_membership()` пишут
`position` через `model.save()`, и превышение `max_length` дало бы
`DataError` из базы. Поэтому `MAX_POSITION_LENGTH = 200` живёт в
`positions.py`, модель берёт её для `max_length`, а `positions_label()`
отбрасывает позиции с конца, пока строка не влезет в предел. Одно
правило и никакой ошибки базы; тест на длинный список — в шаге 6.

---

## 7. Ворота

- В форме карьеры можно отметить несколько амплуа; сохраняется строка
  через запятую в каноническом порядке без дублей; «другое» с текстом
  добавляется в конец; пустое «другое» ничего не добавляет.
- Шапка страницы человека, строки карьеры и состав команды показывают
  нормализованные позиции без дублей; старые данные не теряются.
- Правило нормализации одно (`positions.py`), модель отдаёт
  `positions_label`; миграция `catalog/0005` применена, данные целы.
- `make lint && make test` зелёные (с `make test-fresh`), версия 0.63.0,
  `KODA.md` и `AGENTS.md` синхронны, локализация обновлена.

---

## 8. Прогресс

| # | Шаг | Статус |
|---|---|---|
| 1 | Документы-задачи | [x] |
| 2 | Модуль позиций и модель | [x] |
| 3 | Сервисы членства и карточка | [x] |
| 4 | Форма карьеры | [x] |
| 5 | Шаблон, стили и скрипт | [x] |
| 6 | Тесты | [x] |
| 7 | Локализация | [x] |
| 8 | Документация | [x] |
| 9 | Финальная проверка и bump версии | [x] |
