# План: пагинация галерей, порядок блоков главной и жесты лайтбокса

## Зачем

После плана [`recent-photos-lightbox.md`](recent-photos-lightbox.md) (0.51.0) владелец
проверил результат в браузере и нашёл четыре проблемы (2026-12-08):

1. **«Вы недавно смотрели» стоит выше «Последних фотографий».** Вспомогательная
   навигация разрывает главный контент: человек сначала видит «недавнее», потом ленту.
2. **После «Показать ещё» вместо 25-го фото появляется пустое место.** Причина
   найдена: `#gallery-more` лежит **внутри** `#photo-grid` (`grid.html`), то есть
   является ячейкой CSS-grid. htmx дописывает карточки в конец сетки
   (`beforeend`), а кнопку заменяет на её старом месте (`hx-swap-oob`) — между
   24-м и 25-м фото. Это дефект вёрстки, а не задумка.
3. **Нужен просмотр всех фото постранично**, по 24 на страницу, а не бесконечная
   догрузка. Адрес страницы сохраняется и пересылается, кнопка «назад» работает
   ожидаемо, нет скачков высоты и пустых ячеек.
4. **В лайтбоксе не работает перетаскивание увеличенного фото.** Диагноз:
   на `<img>` не отключён нативный HTML5 drag — `pointercancel` обрывает
   `dragStart` через несколько пикселей. Плюс зум идёт к центру, а не к курсору,
   нет границ сдвига, поэтому жест ощущается «нестандартным».

Решения владельца:

- пагинация **везде**, где есть галерея фото;
- лайтбокс — **свой фикс**; вариант с внешней библиотекой (PhotoSwipe 5) записать
  в бэклог и вернуться к нему, если фикс не устроит.

## Что уже есть в проекте

- `page_obj` уже строится на всех шести страницах через `paginate()`
  (`apps/core/shortcuts.py`), порция — `PHOTO_PAGE_SIZE = 24`.
- Готовый компонент пагинации: тег `{% pagination page_obj %}`
  (`apps/core/templatetags/pagination.py` + `templates/partials/pagination.html`),
  используется в списках команд и событий. `{% querystring page=N %}` из Django 5.2
  сохраняет остальные параметры адреса.
- `page_meta()` уже закрывает страницы 2+ от индексации (`noindex`) и ставит
  `canonical` на первую. Менять SEO-правило не нужно.
- `gallery_query` нужен был **только** htmx-фрагменту `photos:grid`: фрагмент
  не знает, с какой страницы его позвали. При пагинации сервер каждый раз
  строит выборку заново по адресу, поэтому `gallery_query` и `gallery_filter()`
  удаляются.

## Решения

- **«Показать ещё» и htmx-фрагмент удаляются полностью.** Вместе с ними уходят
  `static/js/gallery.js`, маршрут `/photos/grid/`, представление `grid()`,
  `gallery_query`, `gallery_filter()` и CSS `.photo-gallery__more`.
  htmx остаётся в проекте: на нём работают комментарии.
- **Один партиал вместо двух.** `grid_items.html` сливается в `grid.html`:
  обёртка с `id="photo-grid"` и цикл карточек. Параметр `page_obj` из партиала
  уходит — пагинацию рисует страница.
- **`gallery_query` не заменяется ничем.** На страницах команды, события, человека
  и года фильтр задан самим адресом страницы (`/teams/<slug>/?page=2`), а на
  `/photos/identify/` фильтр `?team=` уже лежит в `request.GET` и сохраняется
  `{% querystring %}`.
- **Блок «Вы недавно смотрели» — после галереи и пагинации**, на всех страницах
  главной. Это навигация по памяти, внизу она не мешает.
- **Лайтбокс чиним своим кодом, без библиотеки.** Минимальный набор:
  отключить нативный drag, зум к точке курсора/пальца, ограничить сдвиг краями
  изображения. Предел зума остаётся натуральным размером картинки, но не больше
  4×: увеличивать сильнее значит показывать мыло.
- **PhotoSwipe 5 — в бэклог (P3-29)**, не в этот план.

## Шаги

1. [x] **Пагинация на всех страницах с галереей**
    - Навыки: `koda-coder`
    - `templates/photos/partials/grid.html`: оставить только обёртку
      `div.photo-grid#photo-grid` и цикл
      `{% include "photos/partials/card.html" %}`; убрать `page_obj`,
      `gallery_query`, `data-loaded-text`/`data-end-text`/`data-error-text`,
      `#gallery-status` и комментарии про htmx.
    - `templates/photos/partials/grid_items.html`: удалить, содержимое
      перенесено в `grid.html`.
    - В шести шаблонах заменить include и добавить пагинацию:
      - `templates/core/home.html` — `{% load pagination %}`, include без
        `page_obj`/`gallery_query`, `{% pagination page_obj %}` под сеткой;
      - `templates/core/year_detail.html` — то же перед блоком «События года»;
      - `templates/catalog/team_detail.html` — внутри секции «Фотографии команды»;
      - `templates/catalog/event_detail.html` — внутри секции «Фотографии события»;
      - `templates/catalog/person_detail.html` — внутри секции «Фотографии»;
      - `templates/photos/identify.html` — под сеткой, после блока фильтра.
    - Убрать `gallery_query` из контекста:
      - `apps/catalog/views.py` — три места (`team_detail`, `event_detail`,
        `person_detail`) и функцию `gallery_filter()`;
      - `apps/core/views.py` — `year_detail`, лишний импорт `QueryDict`;
      - `apps/photos/views.py` — `identify` (блок `gallery_query = filters.query.copy()`).
    - Проверка: на странице 25+ фото видна навигация с номерами, `?page=2`
      отдаёт следующие 24, фильтр `?team=` на «Помогите опознать» сохраняется
      при переходе по страницам.
    - Файлы:
      - `templates/photos/partials/grid.html`
      - `templates/photos/partials/grid_items.html` (удалить)
      - `templates/core/home.html`
      - `templates/core/year_detail.html`
      - `templates/catalog/team_detail.html`
      - `templates/catalog/event_detail.html`
      - `templates/catalog/person_detail.html`
      - `templates/photos/identify.html`
      - `apps/catalog/views.py`
      - `apps/core/views.py`
      - `apps/photos/views.py`
      - `tests/test_home.py`
      - `tests/test_photo_gallery.py`
      - `tests/test_photo_identify.py`
      - `tests/test_public_lists.py` (проверить, что не сломано)

2. [x] **Удаление htmx-подгрузки галереи**
    - Навыки: `koda-coder`
    - `apps/photos/urls.py`: убрать маршрут `photos/grid/` и комментарий о нём.
    - `apps/photos/views.py`: удалить представление `grid()` и импорты, которые
      стали не нужны (`ruff` покажет `F401`); проверить, что `Q`,
      `identify_photos`, `visible_photos`, `with_people_flag`, `paginate`,
      `PHOTO_ORDERING`, `PHOTO_PAGE_SIZE` ещё используются другими
      представлениями.
    - `static/js/gallery.js`: удалить.
    - `templates/base.html`: убрать `<script src=".../gallery.js">`.
    - `static/js/comments.js`, `static/js/photo-crop.js`: убрать из шапок
      комментариев ссылку на `gallery.js` (файла больше нет), правило про
      gettext оставить.
    - `static/css/sportmemo.css`: удалить `.photo-gallery__more` и
      `.htmx-indicator`, если после проверки `grep` они используются только
      галереей.
    - Тесты:
      - `tests/test_photo_gallery.py`: удалить класс `TestGridFragment`
        (16 тестов проверяли внутренний механизм), переписать
        `TestGalleryOnPages` на пагинацию (номера страниц, `?page=2`,
        отсутствие «Показать ещё»);
      - `tests/test_photo_dedup.py`: `test_not_in_gallery` перевести с
        `reverse("photos:grid")` на главную;
      - `tests/test_photo_identify.py`: четыре обращения к фрагменту
        перевести на страницу `/photos/identify/`; тест `?identify=1`
        удалить — параметра больше нет;
      - `tests/test_home.py`: убрать проверку `js/gallery.js` и тест
        «скрипт галереи загружается после htmx».
    - Проверка: `grep -rn "photos:grid\|gallery.js\|gallery-more\|Показать ещё"`
      по `apps/`, `templates/`, `static/`, `tests/` пуст.
    - Файлы:
      - `apps/photos/urls.py`
      - `apps/photos/views.py`
      - `static/js/gallery.js` (удалить)
      - `templates/base.html`
      - `static/js/comments.js`
      - `static/js/photo-crop.js`
      - `static/css/sportmemo.css`
      - `tests/test_photo_gallery.py`
      - `tests/test_photo_dedup.py`
      - `tests/test_photo_identify.py`
      - `tests/test_home.py`

3. [x] **Порядок блоков на главной**
    - Навыки: `koda-coder`
    - `templates/core/home.html`: перенести `<section class="home-recent">`
      **после** `<section class="home-latest">` (и после пагинации).
    - Тест в `tests/test_home.py`: индекс `home-latest` в HTML меньше индекса
      `home-recent`.
    - Файлы:
      - `templates/core/home.html`
      - `tests/test_home.py`

4. [x] **Лайтбокс: рабочие жесты**
    - Навыки: `koda-coder`
    - `static/js/photo-lightbox.js`:
      - отключить нативный drag: обработчик `dragstart` с `preventDefault()`,
        `image.draggable = false`, в CSS `-webkit-user-drag: none`;
      - хранить базовые размеры картинки (`baseWidth`/`baseHeight`) после
        `updateLimits()`, не сбрасывая зум;
      - зум к точке: `zoomAt(factor, clientX, clientY)` пересчитывает `offset`
        так, чтобы точка под курсором/пальцем осталась на месте; кнопки и
        клавиши зовут его с центром stage;
      - `clampOffsets()`: предел сдвига —
        `max(0, (baseSize * scale − stageContentSize) / 2)` по каждой оси,
        `apply()` вызывает его перед записью `transform`;
      - перетаскивание начинается только при `scale > 1` и только основным
        указателем (`event.isPrimary`), чтобы второй палец pinch не ломал drag;
      - pinch масштабирует вокруг середины между пальцами;
      - двойной клик: если увеличен — сброс, иначе `zoomAt(2, clientX, clientY)`;
      - `resize` окна пересчитывает пределы;
      - курсор `grab`/`grabbing` только когда сдвиг реально возможен.
    - `templates/photos/photo_detail.html`: `draggable="false"` у картинки
      лайтбокса.
    - `static/css/sportmemo.css`: `-webkit-user-drag: none` и `touch-action: none`
      у `.photo-lightbox__image`.
    - Тест в `tests/test_photos.py`: у картинки лайтбокса стоит
      `draggable="false"`.
    - Проверка в браузере: колесо увеличивает вокруг курсора, при ~1.7×
      перетаскивание двигает фото до края без пустот, двойной клик приближает
      к точке, Esc и «Сбросить» возвращают исходный вид, на телефоне pinch
      работает.
    - Файлы:
      - `static/js/photo-lightbox.js`
      - `templates/photos/photo_detail.html`
      - `static/css/sportmemo.css`
      - `tests/test_photos.py`

5. [x] **Бэклог, документация, переводы, версия**
    - Навыки: `koda-coder`, `semver-checker`
    - `.koda/backlog.md`: завести **P3-29** — «Лайтбокс на PhotoSwipe 5, если
      своего фикса мало»: зависимость в `static/vendor/` (JS + CSS, sha256 в
      `static/vendor/README.md`), `data-pswp-width/height`, две темы, замена
      своего скрипта. Критерий возврата — жесты после фикса всё ещё неудобны.
    - `.koda/plans/recent-photos-lightbox.md`: приписать в «Результат», что
      механизм «показать ещё» заменён пагинацией, ссылка на этот план.
    - `KODA.md` / `AGENTS.md` (синхронно): раздел «Публичный интерфейс» —
      пагинация вместо htmx-догрузки, один партиал галереи, удалённый
      `photos:grid`, порядок блоков главной, жесты лайтбокса. Убрать
      упоминания `gallery.js`, `gallery_query`, «показать ещё».
    - `README.md`: убрать строку `/photos/grid/` из таблицы маршрутов,
      переписать разделы про галерею и страницу года (24 фото + пагинация).
    - `make i18n`: удалить осиротевшие строки, снять fuzzy, проверить пустые
      `msgstr`.
    - `make lint && make test` (полный прогон, не два одновременно).
    - `semver-checker`: ожидается **minor** (0.51.0 → 0.52.0): поведение
      галерей меняется, появляется постраничный просмотр. Удаление
      `/photos/grid/` публичным контрактом не считается — это внутренний
      htmx-фрагмент; если навык сочтёт иначе, обсудить с владельцем.
    - Коммит на ветке `feature/gallery-pagination-lightbox-fixes`,
      squash-merge в `master`.
    - Файлы:
      - `.koda/backlog.md`
      - `.koda/plans/recent-photos-lightbox.md`
      - `KODA.md`
      - `AGENTS.md`
      - `README.md`
      - `locale/ru/LC_MESSAGES/django.po`
      - `locale/en/LC_MESSAGES/django.po`
      - `pyproject.toml`
      - `uv.lock`

## Что осознанно не делаем

- **Внешней библиотеки лайтбокса сейчас нет.** PhotoSwipe — P3-29, решение
  отложено до проверки своего фикса.
- **Отдельной страницы «Весь архив»** по-прежнему нет: пагинация главной
  закрывает сценарий «посмотреть все фото», не заводя второй раздел.
- **Бесконечной прокрутки** нет: она и была источником пустых ячеек, а
  постраничный адрес полезнее.
- **Индексации страниц 2+** не будет: `page_meta()` оставляет `noindex` и
  `canonical` на первой — это общее правило проекта для пагинации.
