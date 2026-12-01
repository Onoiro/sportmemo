# SportMemo — тема «Бейсбол», шаги 1–3: палитра и декор

Дата создания: 2026-11-29
Статус: **план готов, работа не начата**
Свод решений: [`baseball-theme-design.md`](baseball-theme-design.md) — читать первым
Версия на входе: **0.36.0**, ветка `master`, 1922 теста
Ожидаемый бамп: **minor** (новая возможность интерфейса)

> **Для новой сессии.** Работа состоит из трёх шагов, каждый — отдельный коммит
> в ветке `feature/baseball-theme`. Шаг 4 (фото стадиона) сюда **не входит**:
> он ждёт outpaint и решения по правам. Пока фото нет, тема проверяется
> на цвете и декоре.

---

## 0. Что уже есть и что не трогаем

```
templates/base.html            инлайн-скрипт темы в <head>, строки 8–24
templates/partials/navbar.html кнопка [data-theme-toggle], строки 47–53
static/js/theme.js             81 строка, один тумблер light/dark
static/css/sportmemo.css       2376 строк, переменные + компоненты
tests/test_home.py             строки 109–131: тема и порядок скрипта
```

Не меняем: сетку, расположение элементов, шрифтовую пару
(`--sm-font-serif` / `--sm-font-sans`), поведение htmx и Alpine.

---

## 1. Шаг 1 — палитра и вторая ось переключателя

### 1.1. Инварианты

- Тема меняет переменные и декор, но **не сетку**.
- `theme-sepia` остаётся классом по умолчанию на `<html>`: тест
  `test_theme_attribute_and_scripts` проверяет его наличие.
- Строка `sportmemo-theme` остаётся в `<head>`: тест
  `test_theme_script_runs_before_head_end` ищет её до `</head>`.
- Обе комбинации проверяются: `light+baseball` и `dark+baseball`.

### 1.2. Файлы

| Файл | Что делаем |
|---|---|
| `static/css/theme-baseball.css` | новый: переменные двух режимов и декор шагов 1–3 |
| `templates/base.html` | подключить CSS; дописать инлайн-скрипт на второй ключ |
| `static/js/theme.js` | второй тумблер оформления |
| `templates/partials/navbar.html` | кнопка переключения оформления |
| `tests/test_home.py` | тест на `sportmemo-style` в `<head>` |

### 1.3. Разметка и скрипт

Инлайн-скрипт в `<head>` читает **два** ключа:

```js
var mode = localStorage.getItem("sportmemo-theme");   // light | dark
var style = localStorage.getItem("sportmemo-style");  // sepia | baseball
if (mode !== "light" && mode !== "dark") {
    mode = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
if (style !== "sepia" && style !== "baseball") style = "sepia";
root.setAttribute("data-bs-theme", mode);
root.classList.toggle("theme-sepia", style === "sepia");
root.classList.toggle("theme-baseball", style === "baseball");
```

Существующие значения в `localStorage` — `"sepia"` и `"dark"` от старой схемы.
Обратная совместимость: `"dark"` читается как режим `dark`, стиль при этом
`sepia`. Миграция не нужна, но проверяется руками: у пользователя со старой
настройкой сайт открывается в тёмной сепии, как раньше.

`theme.js` получает вторую функцию `toggleStyle()` и общий `apply()`.
Кнопка режима остаётся `[data-theme-toggle]`, новая — `[data-style-toggle]`.
`aria-pressed` на обеих.

### 1.4. Кнопка в navbar

Рядом с существующей кнопкой режима, тоже `btn btn-outline-secondary btn-sm`
с одной иконкой: ромб (`bi bi-diamond`). Полный текст — в `title`
и `visually-hidden`: «Оформление: архив / бейсбол».

**Проверить на 320 px.** Если две иконки плюс бренд и toggler не помещаются,
кнопка оформления переезжает в dropdown пользователя первой строкой
(и остаётся видимой гостю рядом с «Войти»). Решение принимается по факту,
не заранее.

### 1.5. CSS: порядок и специфичность

`theme-baseball.css` подключается **после** `sportmemo.css`:

```html
<link rel="stylesheet" href="{% static 'css/sportmemo.css' %}">
<link rel="stylesheet" href="{% static 'css/theme-baseball.css' %}">
```

Селекторы:

```css
html[data-bs-theme="light"].theme-baseball { /* дневной матч */ }
html[data-bs-theme="dark"].theme-baseball  { /* вечерний матч */ }
```

Тёмный блок общей сепии написан как `html[data-bs-theme="dark"]` без класса
и по специфичности равен `html[data-bs-theme="dark"].theme-baseball`
с точностью наоборот: класс даёт +1, значит наш блок сильнее. Но файл идёт
вторым — двойная защита. **Не писать `html.theme-baseball[data-bs-theme]`**:
читается хуже и легко ошибиться в порядке.

### 1.6. Палитра

Значения — из свода, раздел 2. Ключевое:

```css
--bs-body-bg: #f4efe2;      --bs-body-color: #23291f;
--bs-primary: #4a6b4e;      /* кнопки: белый текст 5.99:1 */
--sm-link: #7a2a2f;         /* 8.31:1 */
--sm-stitch: #b3262e;       /* декор, не текст-на-красном */
--sm-dirt: #b08d63;         /* только фон */
--sm-field-deep: #2f4a38;
```

Ночь: фон `#171a12`, текст `#e8e4d6`, акцент `#6e8a66` (тёмный текст
на кнопке), шов `#e4696f`, ссылки `#d9c6a4`.

`btn-danger` в бейсбольной теме — кирпичный `#8e3b22`, чтобы отличался
от шва. Проверка: «Удалить» и «Сохранить» рядом должны различаться не только
оттенком, но и весом (опасное — outline, основное — filled).

### 1.7. Приёмка шага 1

- [x] `make lint && make test` — 1922 теста зелёные
- [x] главная в `sepia+light`, `sepia+dark`, `baseball+light`, `baseball+dark`
- [x] переключение режима не сбрасывает оформление и наоборот
- [x] перезагрузка сохраняет оба выбора, мигания нет
- [x] старая настройка `"dark"` открывает тёмную сепию
- [x] 320 px: navbar не ломается
- [x] контраст кнопок и ссылок не ниже AA (замеры в своде, § 2)

---

## 2. Шаг 2 — декор

Только в `.theme-baseball`. В сепии не появляется ничего.

### 2.1. Шов-разделитель

Класс `.stitch-divider` на `<hr>`: SVG в data-URI, красный шов, высота 12 px,
`background-repeat: repeat-x`. Применяется точечно, не глобально:

- страница фото — между галереей и комментариями;
- главная — между hero и плитками.

Глобальная замена всех `<hr>` запрещена: `dropdown-divider` в меню
пользователя должен остаться тонкой линией.

### 2.2. Мяч-спиннер

`.ball-spinner` — круг с двумя швами, `animation: ball-spin 1s linear infinite`.
Применяется вместо `spinner-border` в:

- `templates/photos/partials/grid_items.html` — кнопка «Показать ещё»;
- плашка `processing` в кабинете (`templates/photos/partials/card.html`
  или `status_badge.html` — уточнить по факту).

Вне бейсбольной темы остаётся штатный `spinner-border`: класс-замена
не должна ломать сепию. Реализация — оба элемента в разметке или CSS-переменная
формы, выбор по факту; предпочтительно одна разметка плюс разный CSS.

### 2.3. Ромб-маркер

`ul.diamond-list li::before` — ромб через `transform: rotate(45deg)`.
Применяется к спискам правил и подсказок, не ко всем `ul` подряд.
`::marker` не используем: стилизуется непредсказуемо в разных браузерах.

### 2.4. Подскок карточки

```css
@media (hover: hover) and (pointer: fine) {
  .theme-baseball .photo-card:hover { transform: translateY(-2px); }
}
```

Обязательно внутри `@media (hover: hover)`: на тач-устройствах hover
залипает после тапа. `transition` — `transform` и `box-shadow`, 150 мс.
Под `prefers-reduced-motion: reduce` — без движения, только тень.

### 2.5. Приёмка шага 2

- [x] декор виден только в бейсболе, сепия не изменилась
- [x] `prefers-reduced-motion: reduce` в DevTools: анимаций нет
- [x] тач-эмуляция: карточка не «залипает» поднятой
- [x] `dropdown-divider` остался тонкой линией
- [x] `:focus-visible` на кнопках и ссылках виден

---

## 3. Шаг 3 — табло, карточка человека, «Сезон»

### 3.1. Табло статистики

`.archive-stats` (`templates/core/home.html`) получает оформление табло:
тёмно-зелёная плашка, цифры в окошках, `font-variant-numeric: tabular-nums`.
Только в бейсболе; в сепии блок остаётся как сейчас.

Счётчик просмотров на странице фото — то же оформление, но **без**
перелистывания цифр: значение меняется на каждой странице.

Перелистывание — только для `.archive-stats` на главной: `transform`
на колонке цифр при первом появлении в вьюпорте, `IntersectionObserver`,
один раз. Под `prefers-reduced-motion` — сразу конечное значение.

### 3.2. Страница человека как карточка

`templates/catalog/person_detail.html`: класс `.person-card` на `<header>`.
Двойная рамка со скошенным углом (`border` + `::before` с `clip-path`),
«ленточка» с именем — `::after` с фоном `--sm-dirt`.

**Текст остаётся текстом**: никаких картинок вместо имени, `public_name`
в разметке как есть. `clip-path` только на декоративных псевдоэлементах,
не на ссылках и не на кнопках.

Позиция выводится только при наличии: `TeamMembership.position` — свободный
текст, по годам разная. Пустое поле не печатает строку.

### 3.3. «Сезон 1994»

`templates/core/year_detail.html` — заголовок через `blocktranslate`
(«Сезон {{ year }}»). Строка новая, значит `make i18n` и перевод в `locale/en`.
Русский каталог — выровнять по `msgid`, снять `fuzzy`, если появится.

### 3.4. Приёмка шага 3

- [x] табло не «прыгает» при обновлении числа (tabular-nums)
- [x] карточка человека: текст копируется, скринридер читает имя
- [x] печать A4 (`@media print`): карточка без фона и теней
- [x] «Сезон» переведён, `make i18n` не оставил `fuzzy`
- [x] обе темы, оба режима

---

## 4. Общие проверки перед каждым коммитом

```bash
make lint && make test
```

Ручная проверка в браузере — обязательна, тесты CSS не ловят:

1. главная, страница фото, страница человека, `/years/1994/`;
2. четыре комбинации: `sepia+light`, `sepia+dark`, `baseball+light`,
   `baseball+dark`;
3. 320 px и 1440 px;
4. DevTools → Rendering → `prefers-reduced-motion: reduce`;
5. DevTools → устройство с тач-эмуляцией (проверка hover).

## 5. Коммиты и версия

| Шаг | Заголовок коммита |
|---|---|
| 1 | `feat: add the baseball theme palette and style switch` |
| 2 | `feat: add baseball decorations to the theme` |
| 3 | `feat: style the scoreboard and the person card` |

Бамп: **minor** на шаге 1 (новая возможность), дальше `patch` не нужен —
всё в одной ветке, версия поднимается один раз перед squash-merge.
Строка версии в финальном коммите: `Bump version: 0.36.0 → 0.37.0 (minor)`.

Ветка: `feature/baseball-theme` от `master`. Merge — squash, как принято
в проекте, затем `git branch -D` после `git diff --stat`.

## 6. Риски

| Риск | Что делать |
|---|---|
| Тёмная сепия частично перекрашивается | селекторы с `.theme-baseball`, проверка `sepia+dark` после каждого шага |
| Тест `test_theme_attribute_and_scripts` падает | `theme-sepia` по умолчанию на `<html>` остаётся |
| Мигание при загрузке | весь выбор читается в инлайн-скрипте до отрисовки |
| Navbar тесен на 320 px | кнопка оформления переезжает в dropdown |
| `prefers-reduced-motion` забыт | отдельный пункт приёмки на шагах 2 и 3 |
| `clip-path` ломает фокус | только псевдоэлементы, никогда — интерактив |

## 7. Что остаётся за рамками

- Шаг 4 (фото стадиона) — после outpaint и прав.
- Логотип — отложен владельцем.
- `og:image`-карточка на сервере — в бэклог.
- Схема поля как навигация (идея 24) — после шага 3, отдельным решением:
  это новая разметка главной, а не оформление.
