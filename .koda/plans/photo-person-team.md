# SportMemo — команда отметки человека на фото (P6-15)

Статус: утверждён владельцем 2026-12-26.
Ветка: `feature/photo-person-team` (создаётся запуском
`run-plan.sh --branch feature/photo-person-team`).
Версия на старте: 0.64.1, ветка `master`.
Финал: bump **0.64.1 → 0.65.0 (minor)** + `uv lock`, строка
`Bump version: 0.64.1 → 0.65.0 (minor)` в теле коммита последнего шага.

> **Для новой сессии.** Шаги идут строго по порядку, каждый — отдельная
> сессия с собственным коммитом. Не переходить к следующему шагу, пока
> текущий не проверен. Отмечать шаг выполненным только после `grep`-проверки,
> что правка реально есть в целевых файлах. Отметка в плане и код должны
> попасть в один коммит. Перед коммитом — `make lint && make test`;
> после новой миграции — `make test-fresh`. Сообщения коммитов — на простом
> английском, заголовок в повелительном наклонении до 72 символов.

---

## 1. Цель и границы

**Проблема.** Сейчас у отметки человека на фото (`PhotoPerson`) нет команды:
снимок с основной и дополнительной командой раздаёт **все** свои команды
каждой отметке. В результате, если на фото «СКВ» добавили вторую команду
«Грин Сокс» и отметили человека из неё, оба отмеченных человека получают
в «Карьере» обе команды. Это неверно: каждый человек относится к своей
команде.

**Решение (вариант B1, утверждён 2026-12-26).** У `PhotoPerson` появляется
nullable FK `team` на `catalog.Team`:

- `NULL` означает основную команду снимка (`Photo.team`);
- явное значение — выбранную команду из списка команд снимка
  (`Photo.teams`: основная + дополнительные);
- на однокомандном фото UX не меняется — поля выбора команды нет;
- на многокомандном фото команда выбирается в форме добавления и правки
  отметки и в форме создания человека;
- правило «эффективная команда отметки» живёт в одном месте, а не в шаблонах.

**Заодно чиним роли.** В «Карьеру» со снимков и в подтверждение команды
снимком идут только `player` и `coach` (`PHOTO_ROLE_TO_MEMBERSHIP_ROLE`).
Зритель, судья, фотограф и `other` команду в карьеру не дают: судья
на матче не играл за эту команду.

**Детали, которые делаем сразу** (решение владельца 2026-12-26) — держат
инвариант «эффективная команда отметки всегда среди команд снимка»:

| Действие | Правило |
|---|---|
| Снятие дополнительной команды с фото | отметки с этой командой переходят на основную (`team = NULL`) |
| Смена основной команды | старые `NULL`-отметки закрепляются за прежней основной; отметки новой основной становятся `NULL`; остальные не трогаются |
| Слияние фото | `NULL`-отметки источника закрепляются за основной источника, если основная канона другая; после переноса дополнительных команд отметка с командой, которой нет среди команд канона (или ставшей основной), получает `NULL` |
| Слияние команд | `PhotoPerson.team` переводится `source → target`; если `target` стала основной командой фото — становится `NULL` |
| Слияние людей | если у отметки канона на том же фото команда пуста, а у дубля указана — команда переносится |

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Быстрый шаг «кто из них из этой команды» (чекбоксы) при добавлении второй команды к фото с отмеченными людьми | Решение владельца: поле команды в строке человека уже решает задачу. Бэклог — **P6-16** |
| Миграция данных: назначение команд существующим отметкам | Старые отметки получают `NULL` = основную команду; многокомандные фото исправляются правкой отметки |
| Множественный выбор команд у отметки | Человек на снимке относится к одной команде; несколько команд описывает `TeamMembership` |
| Команда у отметки в поиске и микроразметке | Сейчас не нужно; поиск индексирует команды снимка |
| Изменение `PhotoTeam` и `Photo.extra_teams` | Не трогаем: команды снимка как список остаются прежними |
| API и SPA | Отложены осознанно (правила проекта) |

---

## 2. Что уже есть и используется

- `Photo.team` — основная команда снимка; `Photo.extra_teams` — M2M через
  `PhotoTeam` (`apps/photos/models.py`), лимит `MAX_PHOTO_TEAMS = 4`,
  правила — `apps/photos/teams.py` (`photo_teams`, `add_team`, `remove_team`,
  `set_primary_team`, `replace_primary`, `merge_photo_teams`,
  `merge_team_links`).
- `PhotoPerson` (`apps/photos/models.py`) — отметка: `photo`, `person`, `role`,
  `position`, `note`, `added_by`, `added_at`, `HistoricalRecords`,
  `UniqueConstraint(photo, person)`, снятие физическое. Свойства
  `effective_team`/`effective_team_id` появятся на шаге 1.
- `apps/photos/people.py` — правила людей на фото: `add_person()`,
  `create_person_for_photo()`, `remove_person()`, `person_options()`,
  `resolve_person()`, `_photo_team_ids()`, `_roster_ids()`, `_membership_team()`.
- `apps/catalog/person_teams.py` — карьера: `_photo_team_data()`,
  `career_entries()`, `photo_career_facts()`, `person_photo_teams()`,
  `PHOTO_ROLE_TO_MEMBERSHIP_ROLE` (только `player`/`coach`),
  `membership_team_queryset()`, `membership_team_options()`.
- `apps/catalog/person_list.py` — `filter_by_team()` (членство или отметка
  на фото команды); `apps/catalog/filters.py` — `person_team_choices()`.
- Формы: `PhotoPersonForm`, `PhotoPersonEditForm` (`apps/photos/forms.py`),
  `PersonCreateForm` (`apps/catalog/person_forms.py`).
- Представления: `apps/photos/views.py` — `_photo_edit_context()`,
  `_contribute_context()`, `_people_rights_context()`,
  `_get_link_editable_photo_or_404()`, `photo_person_add`,
  `photo_person_edit`, `photo_person_create`, `photo_detail`.
- Шаблоны: `templates/photos/partials/people.html`,
  `templates/photos/photo_detail.html`, `templates/photos/person_form.html`,
  `templates/core/rules.html`; стили — `static/css/sportmemo.css`.
- Админка: `apps/photos/admin.py` (`PhotoPersonInline`, `PhotoPersonAdmin`,
  `PhotoAdmin`), слияние — `apps/core/admin_mixins.py` (`MergeActionsMixin`),
  `templates/admin/core/merge_form.html`.
- Слияние: `Photo._merge_relations()` (`apps/photos/models.py`),
  `Team._merge_relations()` (`apps/catalog/models.py`),
  `Person._merge_photo_persons()` (`apps/catalog/models.py`).
- Демо: `apps/core/management/commands/seed_demo.py` (`_seed_photo_persons`,
  `_seed_photo_teams`).
- Тест, закрепляющий неверное поведение: `test_extra_team_from_photo_is_shown`
  в `tests/test_person_page.py` — переписать на шаге 11.

---

## 3. Решения

### 3.1 Поле `PhotoPerson.team`

```python
team = models.ForeignKey(
    "catalog.Team",
    verbose_name=_("команда на фото"),
    null=True,
    blank=True,
    on_delete=models.SET_NULL,
    related_name="+",
    help_text=_(
        "Оставьте пустым для основной команды снимка. "
        "Указывайте, если человек на фото из другой команды."
    ),
)
```

- `SET_NULL`: удалённая команда не должна каскадно удалять отметку человека.
- `related_name="+"`: обратная связь не нужна, лишнее имя в модели `Team`.
- `HistoricalRecords` на `PhotoPerson` уже есть — изменение поля попадёт
  в историю автоматически.
- Свойства на модели (единственная точка правила чтения):

```python
@property
def effective_team_id(self):
    return self.team_id or self.photo.team_id

@property
def effective_team(self):
    return self.team or self.photo.team
```

- `clean()`: если `team_id` задан, он должен входить в `photo.teams`
  (иначе `ValidationError`). Модель не знает про `apps/photos/teams.py` —
  проверяет через `photo.team_id` и `photo.extra_teams`.
- Инвариант «команда отметки — среди команд снимка» проверяется в сервисах
  при записи (шаг 2) и поддерживается действиями из таблицы выше.

### 3.2 Нормализация записи — `normalize_person_team(photo, team)`

Живёт в `apps/photos/people.py` рядом с правилами отметки:

- `team is None` или `team.pk == photo.team_id` → `None` (основная всегда
  хранится как `NULL`, двух способов записать одно и то же нет);
- `team.pk` входит в команды снимка → `team`;
- иначе → `ValueError` (форма обязана отдать ошибку поля, а не 500).

### 3.3 Роли: только `player` и `coach`

- `_photo_team_data()` берёт роль отметки: если `link.role` не в
  `PHOTO_ROLE_TO_MEMBERSHIP_ROLE` — отметка не даёт команду в «Карьеру».
- `person_photo_teams()` собирает эффективные команды только по отметкам
  с ролью `player`/`coach`. `photo_team_choices()` из этого правила уходит
  (функцию оставить, если её используют тесты/другое место; проверить grep).
- Право `can_add_membership()` и подсказки формы карьеры начинают опираться
  на исправленный список — это автоматически следует из `person_photo_teams()`.

### 3.4 Эффективная команда в «Карьере»

`_photo_team_data(person)`:

- для каждой отметки человека на видимом фото — одна запись по
  `link.effective_team_id` (если `link.effective_team_id is None` — пропуск);
- роль фильтруется (3.3);
- годы и роли складываются по эффективной команде, а не по всем командам
  снимка.

`career_entries()` и `photo_career_facts()` менять не нужно — они работают
с результатом `_photo_team_data()`.

### 3.5 Формы и UX

- `PhotoPersonForm`: поле `team` (ModelChoiceField) появляется, только если
  у снимка больше одной команды (`len(photo.teams) > 1`). По умолчанию —
  основная команда (пустое значение `""` = основная). `clean_team()` через
  `normalize_person_team()`.
- `PhotoPersonEditForm`: `team` добавлен в `Meta.fields`; в `__init__`
  принимает `photo` (или берёт `instance.photo`), при одной команде поле
  убирается из `self.fields`; `initial` — `instance.team` (явная команда,
  не эффективная, чтобы основная была «пустым» значением); `clean_team()`.
- `PersonCreateForm`: поле `team` при `photo` с несколькими командами;
  при `photo=None` поле убирается (как `role`/`position`).
- Шаблон `people.html`: в строке человека показывать
  `link.effective_team.name` только при `show_person_teams` (флаг из
  представления); в `<details>` правки — select команды, только если
  `link_team_choices` (готовые варианты из представления/формы, шаблон
  ничего не сравнивает). В `photo_detail.html` — то же отображение команды
  в публичном списке людей.
- В шаблоне формы правки сейчас поля рисуются руками (`role`, `position`,
  `note`); select команды добавить руками с тем же именем `team`, чтобы
  POST совпал с формой. `role_choices` уже передаётся; команды — через
  готовый список `team_choices` из `_people_rights_context()`.
- Стиль `.person-list__team` в `sportmemo.css` (рядом с `.person-list__role`).

### 3.6 Согласованность команд и слияний

- `remove_team(photo, link)`: перед удалением `PhotoTeam` обнулить
  `PhotoPerson.objects.filter(photo=photo, team=link.team).update(team=None)`.
  История: `update()` не пишет запись в `simple_history` — допустимо для
  служебной нормализации; если хочется следа, использовать `save()` циклом
  по одной (выбрать в шаге 8 и зафиксировать в docstring).
- `set_primary_team(photo, team, user)` / `replace_primary(...)`:
  1. если у фото была старая основная `old` и она отличается от `team`:
     `PhotoPerson.objects.filter(photo=photo, team__isnull=True).update(team=old)`
     — люди, у которых не была указана команда, остаются в прежней основной
     (она станет дополнительной; `PhotoTeam` для неё уже создаётся логикой
     смены основной — проверить, что старая основная попадает в дополнительные);
  2. `PhotoPerson.objects.filter(photo=photo, team=team).update(team=None)`
     — отметки новой основной нормализуются в `NULL`;
  3. порядок важен: сначала шаг 1, потом шаг 2, иначе новые `NULL` уедут в старую.
- `Photo._merge_relations()`:
  - при разных основных (`self.team_id != target.team_id`) перед переносом
    отметок закрепить `NULL`-отметки источника за основной источника
    (`team_id = self.team_id`), если эта команда есть у канона или будет
    перенесена; после `merge_photo_teams(self, target)` выполнить
    нормализацию: у всех `PhotoPerson` канона, чья `team_id` не входит
    в команды канона или равна основной канона, поставить `NULL`.
  - если отметка человека уже есть у канона (дубль), а у неё `team_id` пуст,
    а у дубля указан — перенести команду дублю канона (см. также слияние
    людей, 3.7).
- `merge_team_links(source_team, target_team)`:
  - `PhotoPerson.objects.filter(team=source_team).update(team=target_team)`;
  - затем `PhotoPerson.objects.filter(team=target_team, photo__team=target_team).update(team=None)`
    (целевая стала основной — отметка становится `NULL`).
- `Team._merge_relations()` вызывает `merge_team_links()` уже сейчас —
  изменений в вызове не нужно, логика внутри `merge_team_links()`.

### 3.7 Слияние людей

`Person._merge_photo_persons(target)`: если у цели уже есть отметка на том же
фото и `target_link.team_id is None`, а у дубля `link.team_id` указан —
перенести `team_id` в отметку цели; если у цели команда указана — оставить
её (ручное значение важнее).

### 3.8 Фильтры списка людей

- `filter_by_team(queryset, team_id)` (`apps/catalog/person_list.py`):
  членство **или** отметка на видимом фото, где
  `team_id=team_id` (явная команда отметки) **или**
  (`team__isnull=True` и `photo__team_id=team_id`) — эффективная основная.
  Дополнительная команда сама по себе больше не притягивает человека.
- `person_team_choices()` (`apps/catalog/filters.py`): команды из членств
  плюс явные `PhotoPerson.team` на видимых фото плюс `photo__team` для
  отметок с `team__isnull=True`. Обход `PhotoTeam` убрать: команда,
  которая есть только как дополнительная на фото, но ни у кого не выбрана,
  в справочник не попадает.
- Проверить тесты `tests/test_person_filters.py` и `tests/test_person_list.py`:
  сценарий «дополнительная команда без отметки» изменит ожидания.

### 3.9 Документация

- `README.md`: пункт в «Модель данных» про `PhotoPerson.team`; абзац
  в «Слияние дубликатов» о том, что отметки переносятся с командой и
  нормализуются; пользовательское описание в разделе про людей/команды.
- `KODA.md` и `AGENTS.md` синхронно: правило про `PhotoPerson.team`,
  эффективную команду, роли `player`/`coach`, снятие/смену основной/слияние.
- `templates/core/rules.html`: что на многокомандном снимке у человека
  есть команда (по умолчанию основная) и что в «Карьеру» идут только игрок
  и тренер.
- Подсказка при слиянии фото: хук `merge_hint()` в `MergeActionsMixin`
  (по умолчанию пустая строка), `PhotoAdmin` возвращает текст; шаблон
  `admin/core/merge_form.html` печатает его.

---

## 4. Шаги

### 1. [ ] **Модель и миграция: `PhotoPerson.team`**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/models.py`;
  - `apps/photos/migrations/0011_photoperson_team.py` (создаётся `makemigrations`).
- Содержание:
  - поле `team` по разделу 3.1 (FK `catalog.Team`, `null=True`, `blank=True`,
    `SET_NULL`, `related_name="+"`, `verbose_name`, `help_text`);
  - свойства `effective_team_id`, `effective_team`;
  - `clean()`: явная команда обязана входить в команды снимка;
  - docstring: `NULL` = основная команда снимка; основная всегда хранится
    как `NULL`; снятие отметки физическое, как и раньше.
- Критерий: `make migrations` создаёт одну миграцию; `make migrate` проходит;
  `make test-fresh` зелёный; `makemigrations --check` чист; в shell
  `PhotoPerson(...).effective_team` возвращает `photo.team` при `team=None`.

### 2. [ ] **Сервис людей: нормализация команды отметки**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/people.py`.
- Содержание:
  - `normalize_person_team(photo, team)` по разделу 3.2;
  - `add_person(photo, person, *, user, role, position="", team=None)` —
    нормализует команду перед созданием; при уже существующей отметке
    команду не перетирает;
  - `create_person_for_photo(..., team=None)` — передаёт команду в
    `add_person()`;
  - `_photo_team_ids()` и подсказки (`_roster_ids`, `_membership_team`,
    `person_options`, `resolve_person`) не меняются, но проверить, что
    порядок кандидатов не завязан на «все команды фото раздают всем».
- Критерий: unit-тесты на `normalize_person_team` (None, основная, дополнительная,
  чужая → `ValueError`); `add_person(..., team=extra)` сохраняет `extra`;
  `add_person(..., team=primary)` сохраняет `None`; повторный `add_person`
  не меняет существующую команду.

### 3. [ ] **Карьера и подтверждение команд: эффективная команда и роли**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/catalog/person_teams.py`.
- Содержание:
  - `_photo_team_data()`: одна запись на отметку по
    `link.effective_team_id`; роль отметки вне `PHOTO_ROLE_TO_MEMBERSHIP_ROLE`
    пропускается; предвыборка `select_related("team")` у `PhotoPerson`
    и `Prefetch` с `select_related("team")`;
  - `person_photo_teams()`: только эффективные команды отметок с ролью
    `player`/`coach`; убрать обход `extra_teams`; `photo_team_choices()`
    использовать только если нужно (проверить grep и решить: оставить
    для тестов или удалить вместе с тестом);
  - обновить docstrings: снимок подтверждает команду только той отметки,
    где человек в ней; зритель и судья команду не подтверждают.
- Критерий: тесты на `_photo_team_data`/`career_entries`: дополнительная
  команда не попадает в карьеру человека с отметкой основной; роль
  `spectator`/`umpire` не даёт команду; `person_photo_teams` не подтверждает
  лишнюю команду; `can_add_membership` соответствует новому правилу.

### 4. [ ] **Фильтры списка людей по команде**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/catalog/person_list.py`;
  - `apps/catalog/filters.py`.
- Содержание:
  - `filter_by_team()` по разделу 3.8;
  - `person_team_choices()` по разделу 3.8;
  - docstrings: «команда отметки, иначе основная команда снимка».
- Критерий: тест: человек отмечен на фото с основной `A` и дополнительной `B`
  и `team=None` — фильтр по `A` находит, по `B` нет; с `team=B` — наоборот;
  `person_team_choices()` не содержит `B`, если к ней никто не привязан.

### 5. [ ] **Формы отметок и создания человека**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/forms.py`;
  - `apps/catalog/person_forms.py`.
- Содержание:
  - `PhotoPersonForm`: поле `team` при `len(photo.teams) > 1`, пустое
    значение = основная, `clean_team()` через `normalize_person_team()`;
  - `PhotoPersonEditForm`: `team` в `Meta.fields`, `__init__` принимает
    `photo` (или берёт `instance.photo`), убирает поле при одной команде,
    `initial` = `instance.team` (явная), `clean_team()`;
  - `PersonCreateForm`: поле `team` при `photo` с несколькими командами,
    при `photo=None` убирается; `clean_team()`;
  - подписи через `gettext_lazy`: «Команда на фото», help-текст
    «По умолчанию основная команда снимка».
- Критерий: форма на однокомандном фото не содержит поля `team`; на
  многокомандном — содержит; POST с основной сохраняет `None`, с
  дополнительной — явную команду; чужая команда даёт ошибку поля.

### 6. [ ] **Представления и контекст**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/views.py`.
- Содержание:
  - `photo_person_add`: передать `team=data["team"]` в `add_person()`;
  - `photo_person_edit`: передать `photo=photo` в `PhotoPersonEditForm`,
    ошибка формы — сообщение «Проверьте роль, команду и позицию в кадре»;
  - `photo_person_create`: передать `team` в `create_person_for_photo()`;
  - `_get_link_editable_photo_or_404()`: `prefetch_related("photo_teams__team")`
    (для `photo.teams` в форме) или `select_related("photo__team")`;
  - `_people_rights_context()`: добавить `show_person_teams`
    (`len(photo.teams) > 1`) и `team_choices` (список `(value, label)`:
    пустой = основная, затем дополнительные; только при многокомандном);
  - `_photo_edit_context()` / `_contribute_context()` / `photo_detail`:
    `prefetch_related("photo_persons__team")` рядом с `photo_persons__person`.
- Критерий: POST сохраняет команду; на публичной странице и в правке
  контекст отдаёт `show_person_teams`; число запросов не растёт
  (тесты `tests/test_public_queries.py` и счётчики запросов зелёные).

### 7. [ ] **Шаблоны, стили и тексты правил**

- Навыки: `koda-coder`.
- Файлы:
  - `templates/photos/partials/people.html`;
  - `templates/photos/photo_detail.html`;
  - `templates/photos/person_form.html` (если поле рисуется циклом — проверить);
  - `templates/core/rules.html`;
  - `static/css/sportmemo.css`.
- Содержание:
  - `people.html`: в строке человека показывать `link.effective_team.name`
    при `show_person_teams` (класс `person-list__team`); в `<details>`
    правки — select `team` из `team_choices`, выбранное — `link.team_id`
    (или пусто для основной); если поле не нужно — не выводить;
  - `photo_detail.html`: в публичном списке людей — команда отметки при
    `show_person_teams`;
  - `rules.html`: абзац о команде на многокомандном снимке и о том, что
    в «Карьеру» идут только игрок и тренер;
  - `sportmemo.css`: `.person-list__team` в стиле `.person-list__role`.
- Критерий: HTML однокомандного фото не изменился (тесты `test_photo_people`,
  `test_photo_contribute`, `test_person_edit` проходят); на многокомандном
  фото команда видна в списке и выбирается в правке; `make i18n` извлекает
  новые строки, fuzzy сняты.

### 8. [ ] **Согласованность команд и слияний**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/teams.py`;
  - `apps/photos/models.py`;
  - `apps/catalog/models.py`.
- Содержание:
  - `remove_team()`: сброс `PhotoPerson.team` снятой команды в `NULL`;
  - `set_primary_team()` / `replace_primary()`: правила из раздела 3.6
    (сначала закрепить старые `NULL` за прежней основной, потом нормализовать
    отметки новой основной в `NULL`; проверить, что старая основная
    попадает в `PhotoTeam`);
  - `Photo._merge_relations()`: закрепление `NULL`-отметок источника за
    основной источника при разных основных, нормализация после
    `merge_photo_teams()`; перенос команды дубля на отметку канона, если
    у канона она пуста;
  - `merge_team_links()`: `PhotoPerson.team` `source → target`, затем
    `target` как основная → `NULL`;
  - `Person._merge_photo_persons()`: перенос `team_id` дубля, если у
    отметки канона пусто;
  - docstrings с правилом «эффективная команда остаётся среди команд фото».
- Критерий: тесты на каждое из пяти действий из таблицы раздела 1;
  после каждого действия у всех `PhotoPerson` фото `team_id` либо `NULL`,
  либо среди команд фото; слияние фото и команд идемпотентно.

### 9. [ ] **Админка и подсказка при слиянии фото**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/photos/admin.py`;
  - `apps/core/admin_mixins.py`;
  - `templates/admin/core/merge_form.html`.
- Содержание:
  - `PhotoPersonInline`: `team` в `fields`, `autocomplete_fields` добавить
    `team`, `select_related("team")` при необходимости;
  - `PhotoPersonAdmin`: `team` в `list_display`, `list_filter` по `team`
    или `autocomplete_fields`, `list_select_related`;
  - `MergeActionsMixin`: хук `merge_hint(sources)` по умолчанию `""`;
    `PhotoAdmin` возвращает текст: «Люди переносятся со своей командой
    отметки; отметки без команды относятся к основной команде снимка и
    при слиянии остаются в основной команде канона»;
  - `merge_view()` передаёт `merge_hint` в контекст; шаблон печатает его
    под вводным абзацем.
- Критерий: админка фото показывает поле и не падает на autocomplete;
  страница слияния фото содержит подсказку; страница слияния команды —
  без текста (хук по умолчанию пуст).

### 10. [ ] **Демо-данные**

- Навыки: `koda-coder`.
- Файлы:
  - `apps/core/management/commands/seed_demo.py`.
- Содержание:
  - на фото с несколькими командами назначить отметкам команды из
    `photo.teams` детерминированно (отдельный `random.Random(DEMO_SEED + …)`),
    так чтобы демо показывало распределение людей по командам;
  - `update_or_create` сохраняет идемпотентность.
- Критерий: повторный `seed_demo` не плодит изменений; `test_seed_demo`
  проходит; на демо-фото с двумя командами у отметок есть и основная
  (`None`), и дополнительная команда.

### 11. [ ] **Тесты**

- Навыки: `koda-coder`.
- Файлы:
  - `tests/test_person_page.py`;
  - `tests/test_person_memberships.py`;
  - `tests/test_photo_people.py`;
  - `tests/test_person_edit.py`;
  - `tests/test_person_create.py`;
  - `tests/test_person_filters.py`;
  - `tests/test_person_list.py`;
  - `tests/test_photo_teams.py`;
  - `tests/test_photo_dedup.py`;
  - `tests/test_admin.py`.
- Содержание:
  - переписать `test_extra_team_from_photo_is_shown`: без команды отметки
    в карьере только основная; с `team=extra` — только дополнительная;
  - добавить по матрице раздела 5;
  - удалить/поправить тесты, которые закрепляли «все команды снимка
    попадают каждой отметке» и `photo_team_choices`-поведение.
- Критерий: `make test` зелёный; новые тесты покрывают матрицу; число
  тестов выросло, ни один не помечен `skip` без причины.

### 12. [ ] **Документация и локализация**

- Навыки: `koda-coder`, `koda-plan`.
- Файлы:
  - `README.md`;
  - `KODA.md`;
  - `AGENTS.md`;
  - `locale/ru/LC_MESSAGES/django.po`;
  - `locale/en/LC_MESSAGES/django.po`.
- Содержание:
  - `README.md`: пункт в «Модель данных» про `PhotoPerson.team`; абзац в
    «Слияние дубликатов»; пользовательский сценарий (многокомандный снимок,
    команда отметки, роли игрок/тренер);
  - `KODA.md` и `AGENTS.md` синхронно: правила раздела 3.1–3.8;
  - `make i18n`, снять fuzzy, заполнить английские переводы новых строк.
- Критерий: документация совпадает с поведением; в `.po` нет fuzzy и
  пустых `msgstr` для новых строк; `make i18n` не даёт diff.

### 13. [ ] **Финальная проверка и bump версии**

- Навыки: `koda-coder`, `semver-checker`.
- Файлы:
  - `pyproject.toml`;
  - `uv.lock`.
- Содержание:
  - `make lint && make test` и `make test-fresh` (миграция есть);
  - bump **0.64.1 → 0.65.0 (minor)** — новая возможность и миграция схемы;
  - `uv lock`;
  - коммит с `Bump version: 0.64.1 → 0.65.0 (minor)`.
- Критерий: линтер и тесты зелёные; версия в `pyproject.toml` и `uv.lock`
  синхронизирована; `git status` чист.

---

## 5. Тестовая матрица

| Что проверяем | Где | Ожидание |
|---|---|---|
| `effective_team` при `team=None` | `test_photo_people.py` | основная команда снимка |
| `effective_team` при явной команде | `test_photo_people.py` | явная команда |
| `normalize_person_team`: None / основная | `test_photo_people.py` | `None` |
| `normalize_person_team`: дополнительная | `test_photo_people.py` | команда |
| `normalize_person_team`: чужая | `test_photo_people.py` | `ValueError` |
| Карьера: отметка без команды на многокомандном фото | `test_person_page.py` | только основная |
| Карьера: отметка с дополнительной командой | `test_person_page.py` | только дополнительная |
| Карьера: роль `spectator` / `umpire` | `test_person_page.py` | команды нет |
| `person_photo_teams` с дополнительной командой | `test_person_memberships.py` | лишняя не подтверждена |
| Форма добавления на однокомандном фото | `test_photo_people.py` | поля `team` нет |
| Форма добавления на многокомандном фото | `test_photo_people.py` | поле `team` есть, default основная |
| POST добавления с дополнительной командой | `test_photo_people.py` | сохранилось явное значение |
| Форма правки на однокомандном фото | `test_person_edit.py` | поля `team` нет |
| POST правки меняет команду | `test_person_edit.py` | значение сохранено |
| Создание человека с командой | `test_person_create.py` | команда у отметки |
| Снятие дополнительной команды | `test_photo_teams.py` | отметки с ней → `None` |
| Смена основной команды | `test_photo_teams.py` | старые `None` → прежняя основная, отметки новой основной → `None` |
| Слияние фото с разными основными | `test_photo_dedup.py` | команда отметки сохранена или `None`, всегда среди команд канона |
| Слияние фото: отметка с командой, которой нет у канона | `test_photo_dedup.py` | → `None` |
| Слияние команд | `test_photo_teams.py` | `source → target`, `target` как основная → `None` |
| Слияние людей | `test_photo_dedup.py` или `test_person_*` | команда дубля не теряется |
| Фильтр по команде: дополнительная без отметки | `test_person_filters.py` | человек не найден |
| Справочник команд в фильтре людей | `test_person_filters.py` | дополнительная без отметки не в списке |
| Админка: поле `team` и подсказка слияния | `test_admin.py` | поле есть, подсказка на странице фото |

---

## 6. Риски

- **Смена основной команды** — самый запутанный шаг: легко перепутать
  порядок двух `update()` и отправить новых `NULL` в старую основную.
  Закрыто тестом на оба случая (`NULL` и явная команда).
- **Слияние фото** с разными основными: если закреплять `NULL` до переноса
  дополнительных команд, команда источника может ещё не быть у канона.
  Порядок: закрепить `NULL` за основной источника → перенести `PhotoTeam` →
  нормализовать по итоговым командам канона. Тест на слияние обязателен.
- **N+1** в блоке людей и на публичной странице: `effective_team` читает
  `self.team` и `self.photo.team`. Обязательно `select_related("team")` у
  отметок и предвыборка `photo.team`; тесты запросов (`test_public_queries.py`)
  должны остаться зелёными.
- **Существующие данные:** все отметки получают `NULL` = основную команду.
  На многокомандных фото это консервативно: человек из дополнительной команды
  сначала окажется в основной и исправится правкой отметки. Массового
  бэкфилла нет — из данных не вывести, кто из какой команды.
- **`PhotoTeam` и `photo_team_choices()`:** если функцию оставить, но она
  больше никому не нужна — удалить вместе с тестом, чтобы не держать
  мёртвый код. Решить на шаге 3 по grep.
- **История:** сброс `team` через `update()` не пишет запись в
  `simple_history`; для служебной нормализации это допустимо, но нужно
  осознанно зафиксировать в docstring, чтобы потом не «починить» на `save()`
  и не получить запись на каждую отметку.
- **Локализация:** новые подписи и подсказки — только через `gettext_lazy`;
  после `make i18n` проверить fuzzy.

---

## 7. Чек-лист сессии

1. Взять шаг из таблицы `run-plan.sh PLAN --list`; не переходить к следующему,
   пока текущий не закоммичен.
2. Перед правкой прочитать целевые файлы (инструкции проекта приходят
   вместе с ними).
3. Сделать минимальные правки по содержанию шага.
4. Проверить `grep`-ом, что правка реально есть в файлах.
5. `make lint && make test` (после миграции — `make test-fresh`).
6. Отметить шаг `[x]` в заголовке `### N. [x]` (и в таблице, если появится).
7. Закоммитить код и отметку плана одним коммитом; сообщение — на простом
   английском, заголовок до 72 символов в повелительном наклонении.
