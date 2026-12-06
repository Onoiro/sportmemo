# Упрощение полей фото (вариант A)

## Зачем

Второй шаг загрузки просит слишком много: «Дата съёмки», «Заголовок» и «Подпись»
стоят рядом, а человек не понимает, что куда писать. Наблюдения владельца
(2026-12-06):

- `taken_date` не заполнена ни у одного фото (0 из 51 в локальной базе),
  при этом на фильтры и навигацию не влияет — используется только `year`;
- «Заголовок» и «Подпись» — два поля об одном и том же, и выбор между ними
  непонятен.

## Решения варианта A

- `title` и `taken_date` **остаются в модели и админке**, из пользовательских
  форм уходят. Миграций нет, данные не теряются, откат простой.
- Публичный текст фото — одно правило: подпись, а если пуста — прежний
  заголовок. Живёт в модели (`Photo.display_caption`), шаблоны и SEO его
  только печатают.
- «Дата съёмки» остаётся в выводе страницы фото, если заполнена (модератор
  может внести её в админке) — убираем только ввод.
- Правило неполноты: «Год, Команда, Событие, Подпись, Источник».
  «Подпись» заполнена, если есть подпись **или** заголовок.
- `seed_demo`, слияние дубликатов и поисковый индекс (`title + caption`)
  не трогаем: это данные и поиск, а не ввод.
- Версия — patch (UX), через `semver-checker` перед коммитом.

## Ветка

Работа начинается от `master`: этап 6.4 (действия на странице фото) уже влит,
правки пересекаются с его шаблоном страницы фото.

Черновик правок, сделанный до утверждения плана, лежит в `stash@{0}`
(сообщение «simplify-photo-fields: незавершённые правки»). Он не проверен
тестами: можно взять оттуда через `git stash pop` или начать заново по шагам
ниже.

## Шаги

1. [ ] **Единое правило текста фото и неполноты**
   - Файлы:
     - `apps/photos/models.py` — свойства `display_caption` и `alt_text`;
       `__str__` через `display_caption`.
     - `apps/photos/caption.py` — «подпись пуста» через `display_caption`.
     - `apps/photos/completeness.py` — убрать `taken_date` и `title` из
       пунктов; `caption` считается заполненной при любом из двух текстов;
       `empty_fields_q()` без `taken_date`.

2. [ ] **Формы: убрать заголовок и дату из ввода**
   - Файлы:
     - `apps/photos/forms.py` — `PhotoDetailsForm`: `field_order`,
       `Meta.fields`, `labels`, `help_texts`, `widgets`, `_check_year`;
       `PhotoContributeForm`: `CONTRIBUTE_FIELDS`, `_COMPLETENESS_KEYS`,
       `_check_taken_date`, `save()`, `_fresh_photo()`.

3. [ ] **Представления, SEO и микроразметка**
   - Файлы:
     - `apps/photos/views.py` — крошки, `<title>`, `description`,
       `_caption_from_comment`.
     - `apps/core/schema.py` — `ImageObject.name` и `description`.

4. [ ] **Шаблоны: один текст вместо двух**
   - Файлы:
     - `templates/photos/photo_detail.html`
     - `templates/photos/partials/card.html`
     - `templates/photos/my_photos.html`
     - `templates/photos/photo_details.html`
     - `templates/photos/contribute.html`
     - `templates/photos/person_form.html`
     - `templates/photos/partials/details_fields.html` (проверка якоря)

5. [ ] **Тесты**
   - Файлы:
     - `tests/test_photo_upload.py`
     - `tests/test_photo_contribute.py`
     - `tests/test_photo_identify.py`
     - `tests/test_photos.py`
     - `tests/test_photo_actions.py`, `tests/test_meta_tags.py`,
       `tests/test_seo.py`, `tests/test_search_index.py`,
       `tests/test_photo_dedup.py` — прогнать и поправить упавшее.

6. [ ] **Локализация и документация**
   - Файлы:
     - `locale/ru`, `locale/en` — `make i18n`, снять `fuzzy`.
     - `README.md` — описание второго шага.
     - `KODA.md`, `AGENTS.md` — правило про одно текстовое поле.

7. [ ] **Проверка и коммит**
   - `make lint && make test`; ручная проверка страниц; bump версии
     (patch) и коммит.
