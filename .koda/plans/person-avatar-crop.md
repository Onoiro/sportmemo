# SportMemo — рамка портрета для карточки человека

Дата создания: 2026-12-26
Статус: **утверждён** (владелец, 2026-12-26)
Ветка: `feature/person-avatar-crop`
База: `master` (0.65.0), дерево чистое
Финал: bump **0.65.0 → 0.66.0 (minor)** + `uv lock`

> **Запуск через `run-plan.sh`.**
>
> ```bash
> git add .koda/plans/person-avatar-crop.md
> git commit -m "docs: add plan for person avatar crop"
> .koda/scripts/run-plan.sh .koda/plans/person-avatar-crop.md \
>     --all --branch feature/person-avatar-crop
> ```
>
> Каждый шаг плана — одна сессия Koda и один коммит. Шаг считается
> выполненным только при наличии коммита и отметки `[x]` в заголовке
> и в таблице «Прогресс». Отмечать шаг выполненным только после
> `grep`-проверки, что правки реально есть в целевых файлах.

---

## 1. Цель и границы

**Цель.** Когда главное фото человека — групповой командный снимок,
на витрине карточки (квадрат 200×200 с `object-fit: cover`) оказывается
центр кадра, а человек стоит с краю. Нужно дать возможность выбрать
рамку портрета — квадрат на снимке, который показывается только в витрине
карточки человека и в карточке списка `/people/`. Сам снимок в архиве
не меняется.

**Что входит:**

- поле `Person.avatar_crop` (JSON в формате `crop_data` версии 1,
  квадрат в координатах `display`) и производное поле
  `Person.avatar_preview` (JPEG 600×600 в публичном хранилище);
- сервис аватара `apps/catalog/avatars.py`: пересчёт превью, сохранение
  и сброс рамки, закрепление фото;
- правило прав: витрину меняет автор карточки, владелец («это я»),
  модератор; доверенный — только на опубликованной карточке **без живого
  владельца** (то же правило распространяется на правку всей карточки);
- fallback главного фото: видимый `avatar` → первое видимое фото, где
  человек отмечен один → первое видимое фото;
- страница рамки `/people/<slug>/avatar/` с Cropper.js (`aspectRatio: 1`)
  и кнопка «Изменить главное фото» на странице человека;
- показ превью на странице человека, в списке `/people/` и в `og:image`;
- жизненный цикл: смена главного фото, слияния фото и людей,
  переобработка `display`, команда `manage.py people_avatars`;
- тесты, локализация, документация, версия.

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Автовыбор лица (OpenCV, детектор) | Отдельная зависимость, ложные срабатывания, приватность; ручная рамка и fallback по одиночному фото дешевле и предсказуемее |
| Правка `Photo.crop_data` ради карточки | Инвариант № 4: `crop_data` кропит сам снимок для галереи, `display`, `phash` и `og:image` фото; витрина — отдельная рамка |
| Правка видимости имени доверенным | Видимость имени — только модератор (`can_change_visibility`), это не меняется |
| Отдельное производное `large` для портрета | `avatar_preview` 600×600 закрывает карточку 200 CSS px @3x, список и `og:image` |

---

## 2. Решения (согласованы с владельцем 2026-12-26)

1. **Права.** Автор карточки (`created_by`), владелец («это я», живая
   связь `Person.owner_user`), модератор. Доверенный (`is_trusted`) —
   только если карточка опубликована **и у неё нет живого владельца**.
   Это меняет `can_edit_person()` целиком (не только витрину): «владелец
   есть → посторонний не правит карточку». Дополнять сведения (пустые
   поля опубликованной карточки) доверенный по-прежнему может как любой
   вошедший — через `can_contribute_person()`, который от
   `can_edit_person()` не зависит по существу (возвращает `True` при
   `person.is_published`). Анонимизированный или неактивный владелец
   владельцем не считается: `Person.owner_user` возвращает `None`, и
   доверенный снова может.
2. **Хранение.** `Person.avatar_crop` (JSONField, default=dict) и
   `Person.avatar_preview` (ImageField, `blank=True`, публичное хранилище
   `default`). Формат кропа — тот же `crop_data` версии 1
   (`{"version": 1, "x", "y", "width", "height", "rotate"}`), координаты
   в полном размере `display` выбранного фото.
3. **Квадрат.** `AVATAR_PREVIEW_SIZE = 600` (карточка 200 CSS px @3x,
   список и `og:image`). Пустой `avatar_crop` = квадрат по центру кадра.
   Прямоугольник, пришедший с клиента, приводится к квадрату по центру.
4. **Fallback.** Если `Person.avatar` не выбран явно, витрина показывает:
   первое видимое фото, где человек отмечен **один**, иначе первое видимое
   фото. Правило — в `apps/catalog/person_hero.py`. Видимый `avatar`
   по-прежнему важнее fallback.
5. **Сохранение рамки** закрепляет показанное fallback-фото как
   `Person.avatar`, иначе рамка относилась бы к фото, которого в витрине
   нет.
6. **Сброс** — кнопка на странице рамки: `avatar_crop = {}`, превью
   пересчитывается как центр-квадрат.
7. **Смена главного фото** (`person_avatar_set`) сбрасывает `avatar_crop`
   и пересчитывает превью: старая рамка к новому снимку не относится.
8. **UI.** Страница `/people/<slug>/avatar/` с Cropper.js 1.6.2 из
   `static/vendor/cropperjs/` (`aspectRatio: 1`, `checkOrientation: false`,
   как в `photo-crop.js`), источник — `display` выбранного фото (оригинал
   не отдаётся никогда). Кнопка «Изменить главное фото» — в
   `templates/catalog/partials/person_actions.html` при `can_set_avatar`
   и наличии фото. Подсказка: «Рамка меняет только главное фото карточки,
   сам снимок не меняется». Страница `noindex, nofollow`, `never_cache`,
   `login_required`; GET/POST. Посторонним — 404, а не 403.
9. **Показ.** Страница человека и `og:image` берут `avatar_preview`, если
   `avatar` видим и превью есть; иначе — `hero_photo.thumbnail` /
   `hero_photo.preview` (как сейчас). Список `/people/` показывает превью
   в карточке, число запросов не растёт с порцией.
10. **Слияния и переобработка.** `Photo.merge_into`: у людей, чей `avatar`
    переехал на канон, сбросить `avatar_crop` и пересчитать превью.
    `Person.merge_into`: переносить `avatar_crop` и `avatar_preview` вместе
    с `avatar`. `process_photo` после сохранения `display` пересчитывает
    превью людей с этим аватаром.
11. **Ветка** `feature/person-avatar-crop`, бамп версии **minor**
    (0.65.0 → 0.66.0): новая возможность + миграция схемы.

---

## 3. Что уже есть и используется

- `apps/photos/processing.py`: `normalize_crop_data()`, `_crop_box()`,
  `apply_crop()`, `MIN_CROP_SIDE = 100`, `CROP_VERSION = 1`,
  `encode_display()`, `make_display()`, `fit_max_side()`. Чистые функции
  PIL in → PIL out, без базы и хранилища.
- `apps/catalog/models.py`: `Person` (`avatar`, `created_by`,
  `owner_user`, `is_published`, `public_name`), `Person.merge_into`,
  `Person.save()`. `Photo` в `apps/photos/models.py`: `display`,
  `thumbnail` (400), `preview` (1280), `is_public`, `merge_into`.
- `apps/catalog/person_rules.py`: `is_person_owner()`,
  `can_edit_person()`, `can_contribute_person()`, `can_change_visibility()`,
  `can_set_avatar()` (сейчас = `can_edit_person()`),
  `get_editable_person_or_404()`, `get_contributable_person_or_404()`,
  `get_avatar_person_or_404()`.
- `apps/catalog/views.py`: `person_detail` (строки ~510–600; `hero_photo`
  из `avatar` или первого видимого фото; `page_meta(image=hero_photo.preview)`),
  `person_avatar_set` (строки ~966–1000), `can_edit()`, `_person_photo()`.
- `apps/catalog/person_list.py`: `public_people()`, `PERSON_PAGE_SIZE`,
  `person_photos_count()`, `filter_by_*()`.
- `apps/catalog/urls.py`: маршруты `people/...`; `person_avatar_set` —
  `people/<uslug:slug>/avatar/<int:pk>/`.
- `apps/catalog/person_forms.py`: `PersonCreateForm`, `PersonEditForm`,
  `PersonContributeForm`; `BootstrapFormMixin` из `apps/core/forms.py`.
- `templates/catalog/person_detail.html` (`hero_photo.thumbnail.url`,
  строки 16–24), `templates/catalog/partials/person_actions.html`,
  `templates/catalog/partials/person_card.html` (без фото),
  `templates/catalog/person_list.html`, `templates/catalog/person_claim.html`.
- `templates/photos/photo_form.html` (строки 44–95, 144–156) — образец
  разметки Cropper.js и подключения вендора; `static/js/photo-crop.js` —
  образец скрипта (CROP_VERSION, CANVAS_MAX_SIDE, createImageBitmap).
- `static/vendor/cropperjs/cropper.min.{js,css}` (1.6.2), `static/vendor/README.md`.
- `static/css/sportmemo.css`: `.person-header__photo` (12.5rem квадрат,
  `object-fit: cover`), `.entity-card` (1105–1156).
- `apps/photos/views.py`: `_people_rights_context()` — считает
  `avatar_link_ids` через `can_set_avatar` для каждой отметки
  (`links = list(photo.photo_persons.all())` без предвыборки `person.user`).
- `apps/photos/services.py`: `process_photo()` (после `photo.save(...)`
  обновляет `display`, `width`, `height`, `phash`, `exif`),
  `PROCESSED_FIELDS`.
- `apps/photos/management/commands/photos_previews.py` — образец команды
  пересборки превью (`--all`, `--dry-run`, `--limit`).
- `apps/core/auth.py`: `post_action()`, `safe_next()`.
- Тесты: `tests/test_person_edit.py` (права: `can_edit_person`,
  `can_set_avatar`, `can_edit_photo_person`, `get_editable_person_or_404`),
  `tests/test_person_names.py` (`can_remove_name`),
  `tests/test_person_memberships.py` (`can_add_membership`),
  `tests/test_photo_people.py` (раздел `AVATAR_URL` с ~2170),
  `tests/factories.py` (`PhotoFactory`, `PersonFactory`, `UserFactory`,
  `ModeratorFactory`).

---

## 4. Шаги

### 1. [ ] **Чистые функции квадратного кропа аватара**

- `apps/photos/processing.py`:
  - константа `AVATAR_PREVIEW_SIZE = 600`;
  - `center_square_crop(size)` → dict в формате `crop_data` (версия 1,
    `x`, `y`, `width`, `height`, `rotate: 0`): сторона = `min(w, h)`,
    смещение по центру; если размер меньше `MIN_CROP_SIDE` — вернуть `{}`;
  - `normalize_avatar_crop(crop_data, size=None)` → dict: если
    `crop_data` пуст — `{}` (центр-квадрат применяет `apply_avatar_crop`);
    иначе `normalize_crop_data(crop_data, size=size)`; если результат
    прямоугольный и `size` передан — привести к квадрату по центру
    (сторона `min(width, height)`, `x += (width - side)//2`,
    `y += (height - side)//2`), затем ещё раз `normalize_crop_data`
    с `size`. Мусор — `{}` с предупреждением в лог, как у
    `normalize_crop_data`;
  - `apply_avatar_crop(image, crop_data)` → PIL.Image: `data =
    normalize_avatar_crop(crop_data, size=image.size)`; если пусто —
    вырезать центр-квадрат `center_square_crop(image.size)`; иначе
    `image.crop(...)` по квадрату;
  - `encode_avatar_preview(image)` → bytes: RGB (как `make_display`),
    ресайз до `AVATAR_PREVIEW_SIZE × AVATAR_PREVIEW_SIZE` (квадрат уже
    получен), JPEG quality 82, без EXIF и ICC.
- Модуль по-прежнему не импортирует модели, настройки и хранилище.
- Проверка: `uv run ruff check apps/photos/processing.py` и
  `uv run ruff format --check apps/photos/processing.py`.

Файлы:
- apps/photos/processing.py

### 2. [ ] **Схема `Person` и сервис аватара**

- `apps/catalog/models.py`:
  - функция `person_avatar_path(instance, filename)` →
    `people/avatar/YYYY/MM/<uuid>.jpg` (UUID-имя, как `_upload_path`
    в `photos/models.py`: дата через `timezone.now().strftime("%Y/%m")`,
    расширение `.jpg`; `uuid.uuid4().hex`);
  - на `Person` поля:
    - `avatar_crop = models.JSONField(_("рамка главного фото"), default=dict, blank=True, help_text=...)` — пустой словарь = центр;
    - `avatar_preview = models.ImageField(_("превью главного фото"), upload_to=person_avatar_path, max_length=255, blank=True, default="")` — хранилище по умолчанию (`default`), не `originals`;
  - в `Person.merge_into`: вместе с `avatar` перенести `avatar_crop` и
    `avatar_preview` (если у канона аватара нет; правило то же, что для
    `avatar` в `apps/catalog/models.py`, строки ~452–454);
- миграция `apps/catalog/migrations/0006_person_avatar.py` (номер
  проверить: последняя — `0005_alter_teammembership_position.py`);
- новый модуль `apps/catalog/avatars.py`:
  - `build_avatar_preview(person)` — если `person.avatar_id` пуст или
    у фото нет `display`, вернуть `None`; прочитать `person.avatar.display`
    из хранилища (`with person.avatar.display.storage.open(...) as f`),
    `Image.open`, `apply_avatar_crop`, `encode_avatar_preview`; сохранить
    `person.avatar_preview` через `ContentFile` под именем `avatar.jpg`
    (`save=False`), старый файл превью удалить до записи (производная,
    как в `photos_previews`); вернуть person. Ошибки чтения/декодирования
    (`OSError`, `UnidentifiedImageError`, `Image.DecompressionBombError`) —
    лог и `None`, не исключение;
  - `save_avatar_crop(person, photo, crop_data)` — `transaction.atomic()`;
    нормализовать `crop_data` через `normalize_avatar_crop`; если
    `person.avatar_id` пуст — `person.avatar = photo`; записать
    `avatar_crop`, вызвать `build_avatar_preview`, сохранить
    (`update_fields=["avatar", "avatar_crop", "avatar_preview", "updated_at"]`);
  - `reset_avatar_crop(person)` — `avatar_crop = {}`, пересчёт превью,
    сохранение (`update_fields=["avatar_crop", "avatar_preview", "updated_at"]`);
  - `set_avatar_photo(person, photo)` — `person.avatar = photo`,
    `avatar_crop = {}`, пересчёт превью, сохранение; используется из
    `person_avatar_set` и при слиянии фото;
  - `refresh_avatars_for_photo(photo)` — для всех
    `Person.objects.filter(avatar=photo)` (включая удалённых: их не
    показываем, но превью должно быть актуальным на случай восстановления)
    пересчитать превью; ошибка одного человека не прерывает проход, лог.
- `apps/catalog/views.py`: `person_avatar_set` заменить ручное
  `person.avatar = photo; person.save(...)` на `set_avatar_photo(person, photo)`
  (сброс кропа и пересчёт превью при смене главного фото).
- Проверка: `uv run python manage.py check`,
  `uv run python manage.py makemigrations --check --dry-run`,
  `uv run ruff check apps/catalog/`.

Файлы:
- apps/catalog/models.py
- apps/catalog/avatars.py
- apps/catalog/migrations/0006_person_avatar.py
- apps/catalog/views.py

### 3. [ ] **Права: доверенный не правит карточку с владельцем**

- `apps/catalog/person_rules.py`:
  - `can_edit_person()`: последнее условие заменить на
    `return bool(user.is_trusted) and person.is_published and person.owner_user is None`;
    docstring обновить: «Доверенный правит только опубликованную карточку
    без живого владельца: если человек подтвердил „это я“, витрину и
    сведения его карточки посторонний не меняет. Анонимизированный и
    неактивный аккаунт владельцем не считается (`Person.owner_user`
    возвращает `None`). Дополнение пустых полей остаётся в
    `can_contribute_person()`»;
  - `can_set_avatar()` остаётся `return can_edit_person(user, person)`
    (правило одно, вторая копия разошлась бы), docstring обновить
    ссылкой на владельца;
  - `get_editable_person_or_404()`: в выборку добавить
    `select_related("user")` (проверка владельца не должна давать запрос
    на каждую проверку).
- `apps/catalog/views.py`: `person_detail` — в
  `Person.public.select_related(...)` добавить `"user"`;
- `apps/photos/views.py`: `_people_rights_context()` — `links =
  list(photo.photo_persons.select_related("person", "person__user"))`,
  чтобы `can_set_avatar` для каждой отметки не делал запрос за владельцем;
- тесты, где доверенный правит опубликованного человека, добавить
  случай с живым владельцем (`Person.user = owner` через связь
  `User.person`): `can_edit_person(trusted, person_with_owner)` → `False`,
  `can_contribute_person(trusted, person_with_owner)` → `True`,
  `can_set_avatar(trusted, person_with_owner)` → `False`, а с
  анонимизированным владельцем (`anonymize_user(owner)` или
  `user.is_active = False`) → `True`;
  - проверить и обновить `tests/test_person_edit.py`
    (`test_trusted_can_edit_only_published`,
    `test_trusted_sets_avatar_only_on_published`),
    `tests/test_person_names.py` (`test_trusted_can_remove_only_on_published`),
    `tests/test_person_memberships.py`
    (`test_trusted_adds_any_team_on_published`) — существующие случаи
    без владельца должны остаться зелёными;
- Проверка: `uv run pytest tests/test_person_edit.py tests/test_person_names.py tests/test_person_memberships.py -q`.

Файлы:
- apps/catalog/person_rules.py
- apps/catalog/views.py
- apps/photos/views.py
- tests/test_person_edit.py
- tests/test_person_names.py
- tests/test_person_memberships.py

### 4. [ ] **Fallback главного фото с предпочтением одиночного снимка**

- новый модуль `apps/catalog/person_hero.py`:
  - `hero_photo(person, photos)` — `photos` — queryset видимых фото
    с этим человеком (`visible_photos().filter(photo_persons__person=person)`):
    1. если `person.avatar_id` и `person.avatar.is_public` — вернуть
       `person.avatar`;
    2. иначе первое по `PHOTO_ORDERING` фото, где человек отмечен один;
    3. иначе первое по `PHOTO_ORDERING` фото;
  - число отметок на фото считать **подзапросом**, а не `Count` по
    отфильтрованному join'у: `photos` уже отфильтрован по человеку, и
    `Count("photo_persons")` после этого join'а дал бы 1 для любого фото.
    Подзапрос:
    `PhotoPerson.objects.filter(photo=OuterRef("pk")).values("photo").annotate(n=Count("pk")).values("n")`,
    аннотация `people_count`, фильтр `people_count=1`;
  - импорт `PhotoPerson` из `apps.photos.models` внутри функции (цикл
    приложений);
  - docstring объясняет, почему fallback предпочитает одиночный снимок
    (центр группового фото — часто другой человек) и что это не заменяет
    рамку портрета.
- `apps/catalog/views.py`: в `person_detail` заменить блок выбора
  `hero_photo` на вызов `hero_photo(person, photos)`; импорт из
  `apps.catalog.person_hero`; поведение «аватар видим → он» сохраняется.
- Проверка: `uv run pytest tests/test_person_page.py -q` и
  `uv run ruff check apps/catalog/`.

Файлы:
- apps/catalog/person_hero.py
- apps/catalog/views.py

### 5. [ ] **Страница рамки: форма, представление, маршрут, шаблон, JS, CSS**

- `apps/catalog/person_forms.py`:
  - `AvatarCropForm(forms.Form)` — скрытое поле `crop_data` (строка JSON),
    `action` (`save` / `reset`, необязательное, по умолчанию `save`);
    `clean_crop_data()` — разобрать JSON, вернуть словарь или `{}`
    (мусор не ошибка: форма не должна падать на вводе из браузера);
    поле необязательное (при `reset` может быть пустым);
- `apps/catalog/urls.py`: маршрут
  `people/<uslug:slug>/avatar/` → `views.person_avatar_crop`,
  имя `person_avatar_crop` (рядом с `claim`, до/после — как принято,
  после `person_detail`);
- `apps/catalog/views.py`: `person_avatar_crop(request, slug)` —
  `@login_required`, `@require_http_methods(["GET", "POST"])`:
  - `person = get_avatar_person_or_404(request, slug)` (право
    `can_set_avatar`, посторонним 404);
  - `photos = visible_photos().filter(photo_persons__person=person)`;
  - `photo = hero_photo(person, photos)` — если `None`, вернуть 404
    (рамку ставить не на что);
  - GET: показать `person_avatar_crop.html` с `photo.display.url`,
    текущим `avatar_crop` (как `json` в data-атрибуте или скрытом поле),
    флагом «это fallback-фото, при сохранении станет главным»;
  - POST: `form = AvatarCropForm(request.POST)`; если валидна:
    `action == "reset"` → `reset_avatar_crop(person)`;
    иначе `save_avatar_crop(person, photo, form.cleaned_data["crop_data"])`;
    `messages.success` и редирект на `person.get_absolute_url()`;
    невалидная — 400 на той же странице;
  - `meta`: `page_meta(..., noindex=True, nofollow=True)`,
    `never_cache` на ответе (декоратор `never_cache`), крошки «Главная →
    человек → Главное фото»;
- `templates/catalog/person_avatar_crop.html`:
  - расширяет `base.html`, крошки;
  - `<img id="person-avatar-source" src="{{ photo.display.url }}" ...>`
    (оригинал не отдаётся), скрытое поле `crop_data`, скрытое `action`
    `save`, кнопка «Сохранить»;
  - отдельная форма POST с `action=reset` и кнопкой «Сбросить рамку»;
  - подсказка: «Рамка меняет только главное фото карточки, сам снимок
    не меняется»;
  - подключение `vendor/cropperjs/cropper.min.css` (в `extra_css`) и
    `cropper.min.js` + `static/js/person-avatar-crop.js` (в `extra_js`),
    по образцу `templates/photos/photo_form.html`;
  - тексты через `{% trans %}`;
- `static/js/person-avatar-crop.js`:
  - инициализация Cropper на `#person-avatar-source`: `aspectRatio: 1`,
    `viewMode: 1`, `checkOrientation: false` (как в `photo-crop.js`:
    `display` уже без EXIF-ориентации, вторая нормализация повернула бы
    кадр);
  - перед отправкой формы заполнить `crop_data` координатами из
    `cropper.getData(true)` (округлённые `x`, `y`, `width`, `height`,
    `rotate: 0`, `version: 1`) **в полном размере `display`**:
    координаты кропера пересчитать из размера холста в натуральный размер
    `display` (как `photo-crop.js` пересчитывает на полный кадр);
  - без JavaScript форма не открывает кропер: показывается подсказка
    «Без JavaScript рамку не изменить» и кнопка «Сбросить рамку»;
- `templates/catalog/partials/person_actions.html`: кнопка «Изменить
  главное фото» (ссылка на `catalog:person_avatar_crop`) при
  `can_set_avatar` и наличии `hero_photo`; передать флаг из
  `person_detail` (`can_set_avatar` уже считается в контексте? — добавить
  `"can_set_avatar": can_set_avatar(request.user, person)` и
  `"has_hero_photo": hero_photo is not None`);
- `static/css/sportmemo.css`: стили `.person-avatar-crop` (поле кропера,
  ограничение высоты на телефоне, кнопки).
- Проверка: `uv run python manage.py check`, `uv run pytest tests/test_person_edit.py -q`.

Файлы:
- apps/catalog/person_forms.py
- apps/catalog/views.py
- apps/catalog/urls.py
- templates/catalog/person_avatar_crop.html
- templates/catalog/partials/person_actions.html
- static/js/person-avatar-crop.js
- static/css/sportmemo.css

### 6. [ ] **Показ превью: страница человека, список `/people/`, `og:image`**

- `apps/catalog/views.py`:
  - `person_detail`: вычислить `hero_image_url` — если `person.avatar_id`
    и `person.avatar.is_public` и `person.avatar_preview` — `.url`
    превью; иначе `hero_photo.thumbnail.url` (если `hero_photo` есть),
    иначе `""`; передать в контекст;
  - `page_meta(image=...)`: если есть видимый `avatar_preview` —
    передать его (объект с `.url`), иначе `hero_photo.preview` как сейчас;
  - `person_claim` (строки ~930): использует свой `hero_photo` — заменить
    на общий `hero_photo(person, photos)` и `hero_image_url`, чтобы
    страница заявки не расходилась со страницей человека;
- `templates/catalog/person_detail.html`: `<img class="person-header__photo"
  src="{{ hero_image_url }}" ...>` вместо `hero_photo.thumbnail.url`;
  условие показа — `hero_photo` (есть фото) или `hero_image_url`;
- `apps/catalog/person_list.py`:
  - `card_images(people)` → `dict person_id → url`: батч без N+1:
    1. для людей с видимым `avatar` и `avatar_preview` — URL превью
       (объекты уже в `people`, `.url` без запроса);
    2. остальным — фото: одним запросом одиночные (подзапрос `Count` как
       в `person_hero`), вторым — первые видимые по `PHOTO_ORDERING`;
       `Photo.objects.in_bulk(ids)`; URL `photo.thumbnail.url`;
    3. люди без фото — пропустить (карточка без картинки);
  - импорты моделей `photos` внутри функции (цикл);
- `templates/catalog/partials/person_card.html`: если есть изображение —
  `<img class="entity-card__photo" src="..." alt="" loading="lazy"
  width="..." height="...">` перед `entity-card__body`;
- `apps/catalog/views.py`: `person_list` передаёт `card_images` в контекст
  (или `page_obj` обогащается: шаблон получает `card_images|get_item:person.pk`
  — подготовить готовый список объектов с полем `image_url`, чтобы шаблон
  ничего не искал: в `person_list` собрать `rows = [(person,
  image_url), ...]` и передать в шаблон; шаблон печатает готовое);
- `static/css/sportmemo.css`: `.entity-card__photo` — квадрат/соотношение
  как у `.person-header__photo` (`aspect-ratio: 1 / 1`, `object-fit:
  cover`, скругление `var(--sm-radius)`, верхние углы карточки).
- Проверка: `uv run pytest tests/test_person_list.py tests/test_person_page.py tests/test_seo.py -q`;
  тест на число запросов списка (фиксированное число при 24 людях).

Файлы:
- apps/catalog/views.py
- apps/catalog/person_list.py
- templates/catalog/person_detail.html
- templates/catalog/partials/person_card.html
- templates/catalog/person_list.html
- static/css/sportmemo.css

### 7. [ ] **Жизненный цикл: слияния, переобработка фото, бэкфилл**

- `apps/photos/models.py` (`Photo.merge_into`): после переноса
  `Person.avatar` на канон (`Person.objects.filter(avatar_id=self.pk)
  .update(avatar_id=target.pk)`) для затронутых людей сбросить
  `avatar_crop` (рамка относилась к `display` источника) и пересчитать
  превью через `refresh_avatars_for_photo(target)` (ленивый импорт
  `apps.catalog.avatars`);
- `apps/catalog/models.py` (`Person.merge_into`): `avatar_crop` и
  `avatar_preview` переносятся вместе с `avatar` (см. шаг 2 — проверить,
  что уже сделано там, здесь только слияние фото и проверка);
- `apps/photos/services.py` (`process_photo`): после
  `photo.save(update_fields=list(PROCESSED_FIELDS))` — ленивый импорт
  `refresh_avatars_for_photo` и вызов, если `photo` является аватаром
  хотя бы одного человека (`Person.objects.filter(avatar=photo).exists()`
  — один запрос; ошибка пересчёта не должна ломать обработку фото: лог);
- новая команда `apps/catalog/management/commands/people_avatars.py` по
  образцу `photos_previews`: `--all` (пересчитать все превью, даже
  существующие), `--dry-run`, `--limit`; идёт по
  `Person.objects.exclude(avatar__isnull=True).only("pk", "avatar",
  "avatar_crop", "avatar_preview")`; пропускает людей без `avatar.display`;
  ошибка одного человека не прерывает проход; печатает итог;
- Проверка: `uv run pytest tests/test_photo_dedup.py tests/test_catalog.py
  tests/test_photo_processing.py -q`, `uv run python manage.py people_avatars --dry-run`.

Файлы:
- apps/photos/models.py
- apps/catalog/models.py
- apps/photos/services.py
- apps/catalog/management/commands/people_avatars.py

### 8. [ ] **Тесты рамки портрета и прав**

- новый `tests/test_person_avatar.py`:
  - чистые функции (`normalize_avatar_crop`, `center_square_crop`,
    `apply_avatar_crop`, `encode_avatar_preview`): пустой кроп = центр,
    прямоугольник → квадрат, мусор → `{}`, размер 600×600;
  - сервис (`build_avatar_preview`, `save_avatar_crop`,
    `reset_avatar_crop`, `set_avatar_photo`, `refresh_avatars_for_photo`):
    превью создаётся, сброс возвращает центр, смена фото сбрасывает кроп,
    фото без `display` не падает;
  - права: автор, владелец, модератор, доверенный на опубликованной
    карточке без владельца — да; доверенный при живом владельце — нет
    (и `can_edit_person` тоже нет), при анонимизированном владельце — да;
    посторонний — 404; гость — редирект на вход;
  - представление: GET/POST `person_avatar_crop` (сохранение, сброс,
    подделанный JSON, `action=reset`, fallback-фото закрепляется как
    `avatar`), `noindex`/`never_cache`, невалидный POST — 400;
  - страница человека: fallback выбирает одиночное фото, а не групповое;
    `hero_image_url` = превью при видимом аватаре; `og:image` из превью;
  - список `/people/`: картинка в карточке, число запросов не растёт
    с порцией;
  - жизненный цикл: `Photo.merge_into` сбрасывает кроп и пересчитывает
    превью, `Person.merge_into` переносит кроп, `process_photo`
    пересчитывает превью, команда `people_avatars`;
- обновить тесты шага 3 (если ещё не все случаи покрыты);
- Проверка: `uv run pytest tests/test_person_avatar.py -q`, затем
  `make lint && make test` (после новых миграций — `make test-fresh`).

Файлы:
- tests/test_person_avatar.py
- tests/test_person_edit.py
- tests/test_photo_people.py

### 9. [ ] **Локализация, документация и bump версии**

- `make i18n`; проверить fuzzy-блоки в `locale/ru` и `locale/en`,
  заполнить переводы новых строк вручную (английский — вручную, без
  автоперевода), пустые `msgstr` выровнять;
- `KODA.md` и `AGENTS.md` (синхронно):
  - в «Текущее состояние» — новая версия и что сделано;
  - в «Правила для кода» — новое правило прав (`can_edit_person`: доверенный
    не правит карточку с живым владельцем; дополнение остаётся), правило
    `avatar_crop`/`avatar_preview` (рамка только для витрины, не
    `Photo.crop_data`), fallback одиночного фото, страница
    `/people/<slug>/avatar/`;
- `pyproject.toml`: версия 0.65.0 → 0.66.0; `uv lock`;
- Проверка: `make lint && make test`, `uv run python manage.py check`,
  `grep` по `KODA.md`/`AGENTS.md`, `grep` версии в `pyproject.toml`.

Файлы:
- locale/ru/LC_MESSAGES/django.po
- locale/en/LC_MESSAGES/django.po
- KODA.md
- AGENTS.md
- pyproject.toml
- uv.lock

---

## 5. Тесты (сводка)

- Чистые функции кропа: центр, квадрат из прямоугольника, мусор, размер
  превью 600.
- Сервис: превью, сброс, смена фото, фото без `display`.
- Права: автор / владелец / модератор / доверенный (с владельцем и без,
  анонимизированный владелец) / посторонний 404 / гость.
- Страница рамки: GET, POST save/reset, fallback закрепляется, 400.
- Страница человека и `og:image`: fallback-одиночное, превью.
- Список `/people/`: картинка, число запросов не растёт с порцией.
- Жизненный цикл: слияния, `process_photo`, команда `people_avatars`.

---

## 6. Риски и как их снимаем

| Риск | Как снимаем |
|---|---|
| Лишние запросы от `owner_user` в проверке прав | `select_related("user")` в `person_detail`, `get_editable_person_or_404`, `_people_rights_context`; тест на запросы |
| `Count` после join сузит число отметок | Подзапрос `OuterRef` по `PhotoPerson`, а не `Count` по отфильтрованному queryset |
| Старая рамка на новом снимке | `set_avatar_photo` и `Photo.merge_into` сбрасывают `avatar_crop` |
| Нет `display` у фото | `build_avatar_preview` возвращает `None` и не падает; страница рамки отдаёт 404 без фото |
| Пересчёт превью ломает обработку фото | Ошибка пересчёта ловится и логируется, `process_photo` продолжает работу |
| Битые файлы превью в хранилище | Команда `people_avatars` пересобирает; старый файл удаляется до записи |
| `can_edit_person` меняет поведение для доверенного | Тесты шага 3: случаи без владельца остаются зелёными, с владельцем — новые |

---

## 7. Ворота

- `can_edit_person(trusted, published_with_owner)` → `False`,
  `can_contribute_person(trusted, published_with_owner)` → `True`;
- рамка сохраняется и сбрасывается, превью 600×600 создаётся;
- fallback предпочитает одиночный снимок;
- список `/people/` показывает фото без N+1;
- `og:image` страницы человека — превью аватара;
- слияния и `process_photo` пересчитывают превью;
- `make lint && make test` зелёные, версия 0.66.0, `KODA.md` и `AGENTS.md`
  синхронны.

---

## 8. Прогресс

| # | Шаг | Статус |
|---|---|---|
| 1 | Чистые функции квадратного кропа аватара | [ ] |
| 2 | Схема `Person` и сервис аватара | [ ] |
| 3 | Права: доверенный не правит карточку с владельцем | [ ] |
| 4 | Fallback главного фото с предпочтением одиночного снимка | [ ] |
| 5 | Страница рамки: форма, представление, маршрут, шаблон, JS, CSS | [ ] |
| 6 | Показ превью: страница человека, список `/people/`, `og:image` | [ ] |
| 7 | Жизненный цикл: слияния, переобработка фото, бэкфилл | [ ] |
| 8 | Тесты рамки портрета и прав | [ ] |
| 9 | Локализация, документация и bump версии | [ ] |
