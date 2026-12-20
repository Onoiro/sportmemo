# SportMemo — единая карточка человека, шаг 4: проверка заявки «Это я»

Дата создания: 2026-12-20
Статус: **на утверждении** (владелец, 2026-12-20)
Мастер-план: [`person-card-unified.md`](person-card-unified.md)
Предшественник: [`person-card-unified-3-claim.md`](person-card-unified-3-claim.md)
(шаг 3 закрыт в 0.57.0)
Ветка: `feature/person-card-unified` (та же, шаг 4; перед стартом проверить,
что дерево чистое, версия 0.57.0, ветка содержит шаг 3)
База: версия 0.57.0, тесты 2876
Финал: bump **0.57.0 → 0.58.0 (minor)** + `uv lock`

> **Для новой сессии.** После утверждения владельцем вести реализацию строго
> по шагам, не переходя к следующему до проверки текущего. Файл плана
> поддерживается в актуальном состоянии: `[ ]` → `[x]` по мере выполнения.
> Отмечать шаг выполненным только после `grep`-проверки, что правки реально
> есть в целевых файлах, и после коммита. После новой миграции обязательно
> `make test-fresh`: иначе тестовая база останется со старой схемой.
> Перед коммитом — `make lint` и `make test`.

---

## 1. Цель и границы

**Проблема.** Шаг 3 дал заявку «Это я», но модератор не может принять по ней
обоснованное решение: в очереди `/moderation/claims/` он видит только имя
человека и ник заявителя (`display_name` или email), а заявка — это один клик
без каких-либо сведений. Кнопка «Это я» на странице человека тоже не объясняет,
что произойдёт, и срабатывает сразу по клику: её легко нажать случайно.

**Цель.**

1. Заявка спрашивает у заявителя короткий рассказ о себе (поле `message`) и
   показывает модератору всё, что нужно для решения: email, ссылку на аккаунт,
   дату регистрации, подтверждение email, активность, сообщение заявителя.
2. Кнопка «Это я» ведёт на отдельную страницу подтверждения с объяснением,
   краткой карточкой человека, полем «Расскажите о себе» и кнопкой отправки.
3. Появляется служебная страница аккаунта `/moderation/users/<pk>/` для
   модератора: заявки, фото, комментарии, команды, события и жалобы этого
   пользователя — чтобы оценить заявителя, а не только его ник.

**Что входит:**

- поле `PersonClaim.message` + миграция + админка (только чтение) + фабрика;
- форма `ClaimForm` (сообщение обязательно, пробельное — пустое, лимит 1000);
- страница подтверждения заявки `GET/POST /people/<slug>/claim/` с объяснением,
  краткой карточкой человека, формой и состоянием (открытая заявка, причина
  прошлого отклонения);
- кнопка «Это я» на странице человека становится ссылкой на эту страницу;
- карточка заявки в очереди: email, ссылка на аккаунт, дата регистрации,
  подтверждение email, счётчики активности, сообщение заявителя, подсказка
  в лиде очереди;
- страница аккаунта модератора `/moderation/users/<pk>/` с правилами
  видимости по области модератора;
- ссылки на страницу аккаунта в очередях (черновики, люди, жалобы, заявки),
  на публичных страницах объектов (фото, команда, событие, человек — только
  модератору) и в админке; для анонимизированного аккаунта ссылки нет;
- задача P4-15 в бэклоге: автоматическое присвоение статуса доверенного
  автора (отдельное решение, не реализуется в этом плане);
- тексты `/rules/` и профиля, локализация, `KODA.md` / `AGENTS.md`, мастер-план,
  бэклог, версия;
- тесты: модель, форма, правила, страница подтверждения, очередь, страница
  аккаунта, доступ, тексты, локализация.

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Публичный профиль пользователя | Не нужен: аккаунт приватный, страница аккаунта — служебная для модератора |
| Страница «Мои заявки» в профиле | Пока достаточно статуса на карточке человека; появится, если заявок станет много |
| Отзыв связи «это я» из интерфейса | Отвязка — ручное действие админки; отдельная кнопка не нужна, пока нет обращений |
| Проверка личности по документам, видео, телефону | Проект работает по упрощённой модели; решение принимает модератор по данным и переписке |
| Мгновенное письмо модераторам о новой заявке | Очередь и ежедневный дайджест уже есть |
| Автоподтверждение по домену почты | Связь меняет права, решает человек |
| Несколько карточек на аккаунт, заявка «опекун» | Решения мастер-плана № 11 и шаг 5, не здесь |
| Редактирование сообщения заявки после отправки | Заявку можно подать заново после отклонения; правка открытой заявки не нужна |
| Второй способ подтверждения (код на email) | Обсуждать отдельно, если модератор упрётся в массовые сомнительные заявки |
| Автоматическое присвоение статуса доверенного автора | Бэклог P4-15: отдельная задача со своим правилом и порогами (идея владельца 2026-12-20) |

---

## 2. Решения владельца (2026-12-20)

1. **Заявка спрашивает, почему человек — это он.** Сообщение обязательно:
   без него модератор всё равно начнёт с письма. Текст видит только модератор.
2. **Кнопка «Это я» ведёт на страницу подтверждения.** Объяснение, что
   произойдёт, краткие сведения карточки, поле сообщения и отдельная кнопка
   отправки — случайный клик заявку не отправляет. JavaScript не требуется.
3. **Очередь показывает данные заявителя.** Email, ссылка на аккаунт, дата
   регистрации, подтверждение email, счётчики фото и комментариев, сообщение.
   Модератор может написать заявителю и посмотреть, что он делал в архиве.
4. **Страница аккаунта — в полном объёме.** Служебная страница модератора
   `/moderation/users/<pk>/`: основные данные, заявки, фото, комментарии,
   команды и события, жалобы пользователя.
5. **Страница аккаунта закрыта ролью, а не областью.** У пользователя нет вида
   спорта; фото и черновики на странице показываются с учётом области
   модератора (чужой черновик не раскрывается).
6. **Ссылка на аккаунт стоит там, где модератор видит автора и принимает
   решение:** очередь черновиков (фото, команды, события), очередь людей,
   карточка жалобы (заявитель и автор цели), карточка заявки «это я». Плюс
   в админке: ссылка из карточки пользователя и колонка/ссылка «Аккаунт
   автора» в списках объектов. На публичных страницах и в письмах ссылки
   на аккаунт нет: аккаунт приватный, email видит только модератор.
7. **Автоматическое присвоение статуса доверенного автора — в бэклог**
   (P4-15), не в этот план: правило и пороги требуют отдельного решения
   владельца. Ссылка на аккаунт в очередях нужна уже сейчас, потому что
   модератор решает, доверять ли автору, и смотрит его вклад.

**Уточнения этого плана (решения, которые нужно соблюдать в коде):**

- **`PersonClaim.message` — `TextField(blank=True)` в модели.** `blank=True`
  нужен, чтобы миграция не требовала значения для старых заявок; обязательность
  обеспечивает форма `ClaimForm`. Сервис `submit_claim()` пишет `message.strip()`
  и сам обязательность не проверяет: правило «что считать пустым» живёт
  в форме, как у `QueueRejectForm`.
- **Страница подтверждения — тот же адрес `people/<slug>/claim/`.** GET
  показывает объяснение и форму, POST отправляет заявку. Отдельный адрес
  подтверждения не заводим: кнопка на карточке уже ведёт на этот адрес
  (`ClaimState.action_url`), старые ссылки и письма не ломаются.
- **Кнопка на странице человека — ссылка, а не форма.** Случайный клик
  открывает страницу с объяснением, а не создаёт заявку. `post_action` для
  `person_claim` больше не используется: представление становится обычным
  `login_required` + `require_http_methods(["GET", "POST"])`, аноним уходит
  на вход с `next`, равным GET-адресу страницы заявки (он открывается после
  входа — петли нет).
- **Страница подтверждения доступна, только когда `claim_state.can_submit`.**
  Открытая заявка — редирект на карточку с сообщением «Заявка уже на
  рассмотрении.»; занятая карточка, черновик, своя карточка — редирект
  с «Эту карточку сейчас нельзя заявить.». Невалидный POST отвечает 400 на той
  же странице с введёнными значениями (правило проекта для форм).
- **Кнопка и причина прошлого отклонения на странице подтверждения берутся
  из `claim_state_for()`.** Вторая проверка прав в представлении разошлась бы
  с шаблоном и с POST.
- **Карточка очереди не делает запрос на заявку.** Активность заявителя
  (фото, комментарии), подтверждение email и данные пользователя собираются
  пачкой по `user_id` всех заявок порции: число запросов не растёт с порцией.
  Правило — в `build_cards()`, а не в шаблоне и не в представлении.
- **Все значения карточки — готовые.** Шаблон печатает `applicant`,
  `applicant_email`, `applicant_email_status`, `applicant_activity`,
  `applicant_joined`, `applicant_url`, `message_text`, `person_url`,
  `edit_url`, `blocker` и ничего не сравнивает со статусами. `applicant_url`
  пуст, только если заявителя нет.
- **Страница аккаунта — служебная: `noindex, nofollow`, `never_cache`, 403
  не-модератору, 404 несуществующему.** Её адрес не раскрывает объект архива,
  поэтому 403 честнее 404 — то же правило, что у страницы очереди.
- **На странице аккаунта email показывается модератору** (как и в карточке
  заявки): без него решение и переписка невозможны. Публично email не
  появляется нигде: страница закрыта ролью и `noindex`.
- **Фото на странице аккаунта — с учётом области модератора.** Опубликованные
  и не удалённые видны всем модераторам; черновики и скрытые — только
  модератору своей области (админ и суперадмин видят всё). Правило живёт
  в `apps/moderation/users.py`; шаблон получает готовые строки и ссылки.
- **Люди в списках страницы аккаунта — через `public_name`, а не
  `display_name`.** Служебная страница не повод раскрывать скрытую фамилию;
  в списке заявок фамилия, как и в очереди, может идти отдельной строкой.
- **Своя заявка модератора на странице его аккаунта видна** (это его данные),
  но решает её по-прежнему другой модератор: правило очереди не меняется.
- **Никаких новых прав.** Страница аккаунта ничего не меняет и только читает;
  заявки решаются прежними `approve_claim()` / `reject_claim()`.
- **Анонимизированный аккаунт** на странице аккаунта показывается без `mailto`
  и без email: «Аккаунт удалён», остальные данные — как есть (заявки, фото,
  комментарии остаются историей).
- **Сообщение заявки в письме и дайджесте не печатается.** Письмо заявителю
  о решении не меняется; дайджест по-прежнему даёт имя и заявителя, а полный
  текст доступен в очереди. Это осознанно: письмо читают с телефона, а длинный
  текст в строке сводки не читается.
- **Ссылка на аккаунт в карточках очередей — готовое поле карточки, а не
  условие в шаблоне.** `QueueCard` / `PersonCard` / `ReportCard` получают
  `author_url` / `reporter_url` (и `target_author_url` у жалобы), которое
  считает `apps/moderation/users.py` или соответствующий модуль очереди.
  Шаблон печатает ссылку, если поле не пустое. Для анонимизированного
  аккаунта, удалённого пользователя и пустого автора ссылки нет: страница
  аккаунта показала бы «Аккаунт удалён» и не дала бы ничего, а лишний
  переход в очереди только мешает.
- **Автор в карточках очередей по-прежнему печатается через
  `display_name or email`.** Это рабочая страница модератора, закрытая
  ролью и `noindex`; ссылка на аккаунт её не расширяет. Правило
  `user_label()` не применяется: модератору нужен email, чтобы написать
  человеку.
- **В админке ссылка на страницу аккаунта — только для чтения и только
  как удобство суперадмина.** Пользователи в админке доступны суперадмину;
  ссылка ведёт на `moderation:user_detail` и открывается в том же браузере,
  где модераторская сессия. Права страница проверяет сама.

---

## 3. Что уже есть и используется

- `apps/moderation/models.py`: `PersonClaim` (`user`, `person`, `status`,
  `reason`, `decided_by`, `decided_at`, `history`), `PersonClaimStatus`
  (`new`, `approved`, `rejected`), частичный `UniqueConstraint` на открытую
  заявку пары; `Report` и `ModerationAction` как образцы.
- `apps/moderation/claims.py`: `person_has_owner()`, `open_claim_for()`,
  `latest_claim_for()`, `is_claimable()`, `submit_claim()`, `claim_blocker()`,
  `ClaimState` / `claim_state_for()`, `owner_label()`, `is_own_claim()`,
  `is_open_claim()`, `open_claims()`, `pending_claims()`,
  `claim_applicant_label()`, `ClaimCard`, `build_card()`, `claims_page()`.
- `apps/moderation/services.py`: `approve_claim()`, `reject_claim()` — менять
  не нужно; журнал и письмо уже работают.
- `apps/moderation/views.py`: `claims_list()`, `claim_decide()` — образец
  доступа и блокировки строки; `people_list()` / `person_decide()` — образец
  очереди без вида спорта.
- `apps/moderation/urls.py`: `moderation/claims/`, `moderation/claims/<pk>/`.
- `templates/moderation/claims.html`, `partials/claim_card.html`,
  `partials/reject_form.html`; `templates/partials/navbar.html` (пункт
  «Заявки «это я»» уже есть).
- `apps/catalog/views.py`: `person_detail()` (уже кладёт `claim_state`
  и `owner_label` в контекст), `person_claim()` (сейчас только POST через
  `@post_action`), `get_visible_or_404()`; `team_detail()`, `event_detail()`
  — публичные страницы с `can_edit` в контексте.
- `apps/photos/views.py`: `photo_detail()` — публичная страница фото,
  `uploaded_by` уже предвыбран для блока происхождения.
- `templates/photos/photo_detail.html`, `templates/catalog/team_detail.html`,
  `templates/catalog/event_detail.html`, `templates/catalog/person_detail.html`
  — шаблоны публичных страниц, куда встанет ссылка на аккаунт автора для
  модератора.
- `templates/partials/moderation_notice.html` — образец служебного блока,
  видимого только автору и модератору.
- `apps/catalog/urls.py`: `people/<uslug:slug>/claim/` уже есть.
- `templates/catalog/partials/person_claim.html`: форма-кнопка «Это я»
  и состояния заявки; `templates/catalog/person_detail.html` подключает партиал.
- `apps/core/auth.py`: `post_action()`, `safe_next()` (с callable-fallback).
- `apps/moderation/forms.py`: `QueueRejectForm`, `ReportForm` — образцы форм
  с `BootstrapFormMixin` и `clean_*`.
- `apps/core/forms.py`: `BootstrapFormMixin`.
- `apps/core/authors.py`: `user_label()`, `target_author()`.
- `apps/core/emails.py`: `send_user_email()`, `site_url()`.
- `apps/moderation/emails.py`, `tasks.py`: письмо заявителю о решении
  и постановка задачи — менять не нужно.
- `apps/accounts/models.py`: `User` (`email`, `display_name`, `date_joined`,
  `role`, `is_trusted`, `moderated_sports`, `person`, `anonymized_at`,
  `is_active`), `UserRole`, `can_moderate()`, `moderated_sport_ids()`.
- `allauth.account.models.EmailAddress`: `verified`, `primary` — подтверждение
  email для карточки заявителя и страницы аккаунта.
- `apps/photos/models.py`: `Photo` (`uploaded_by`, `status`, `deleted_at`,
  `merged_into`, `display_caption`, `is_public`, `get_absolute_url()`).
- `apps/comments/models.py`: `Comment` (`author`, `text`, `status`, generic-FK
  цели, `author_label`).
- `apps/catalog/models.py`: `Team`, `Event` (`created_by`, `status`,
  `get_absolute_url()`), `Person` (`public_name`, `owner_user`, `is_claimed`).
- `apps/moderation/reports.py`: `Report` (`reporter`, `reason`, `status`,
  `get_reason_display()`), `targets_for()` — образец загрузки целей пачкой;
  `target_author` уже импортирован из `apps/core/authors.py`.
- `apps/moderation/queue.py`: `QueueCard` (`author`), `build_card()`,
  `author_for()`, `queue_page()`; `templates/moderation/partials/queue_card.html`
  печатает автора строкой `{{ card.author }} · дата`.
- `apps/moderation/people.py`: `PersonCard` (`author`), `build_card()`,
  `author_for()`, `people_page()`; `templates/moderation/partials/person_card.html`
  печатает автора той же строкой.
- `apps/moderation/reports.py`: `ReportCard` (`reporter`), `reporter_label()`,
  `build_card()`, `reports_page()`; `templates/moderation/partials/report_card.html`
  печатает заявителя.
- Админки: `apps/accounts/admin.py` (`UserAdmin`), `apps/photos/admin.py`
  (`PhotoAdmin`, поле `uploaded_by`), `apps/catalog/admin.py` (`TeamAdmin`,
  `EventAdmin`, `PersonAdmin`, поле `created_by`).
- `templates/accounts/profile.html`, `templates/core/rules.html` — тексты
  про заявку «Это я».
- `static/css/sportmemo.css`: блоки `.person-claim*`, `.claim-card*`,
  `.person-card*`, `.profile-facts`, `.detail-section`.
- Тесты: `tests/test_person_claim.py` (модель, правила, сервис, очередь,
  решение, слияние), `tests/test_person_page.py` (`TestPersonClaimOnPage`),
  `tests/test_profile.py`, `tests/test_rules_texts.py`,
  `tests/test_moderation_digest.py`.
- `tests/factories.py`: `PersonClaimFactory`, `PersonFactory`, `UserFactory`,
  `ModeratorFactory`.

---

## 4. Модель доступа и сценарии

| Кто | Кнопка «Это я» | Страница подтверждения | Очередь заявок | Страница аккаунта |
|---|---|---|---|---|
| Гость | нет | редирект на вход с `next` | редирект на вход | редирект на вход |
| Вошедший, карточка свободна | ссылка «Это я» | открывается, отправляет заявку | нет | нет |
| Вошедший, заявка открыта | статус «на рассмотрении» | редирект на карточку с сообщением | нет | нет |
| Вошедший, заявка отклонена | причина и ссылка «Это я» | открывается, причина показана, можно подать заново | нет | нет |
| Вошедший, карточка занята / черновик / своя карточка | нет | редирект на карточку с сообщением | нет | нет |
| Модератор | по тем же правилам | по тем же правилам | да, кроме своей заявки | да, любой аккаунт |
| Администратор / суперадмин | по тем же правилам | по тем же правилам | да | да |
| Не-модератор | — | — | 403 | 403 |

Правила:

- Страница подтверждения проверяет право через `claim_state_for()`; POST
  повторяет проверку через `submit_claim()`, поэтому подделанный POST
  не создаёт заявку.
- `person_claim` берёт объект через `get_visible_or_404()`: постороннему
  черновик — 404, а не 403 (то же правило, что у правки).
- Страница аккаунта закрыта ролью: не-модератор получает 403, несуществующий
  номер — 404. Страница `noindex, nofollow` и `never_cache`.
- Фото на странице аккаунта: опубликованные — всем модераторам; черновики
  и скрытые — модератору области фото; админ/суперадмин — всё. Ссылка на
  фото — на публичную страницу, если оно публичное; на правку — если это
  черновик и модератор вправе его видеть; удалённое и слитое — без ссылки.
- Комментарии, команды и события показываются с учётом того же права:
  публичное — ссылка на страницу, неопубликованное — ссылка на правку только
  при праве, иначе текст без ссылки.
- Email на странице аккаунта и в карточке заявки видит только модератор
  (страницы закрыты ролью и `noindex`); публично email не выводится нигде.
- Ссылка на страницу аккаунта появляется там, где модератор видит автора:
  очередь черновиков, очередь людей, карточка жалобы (заявитель и автор
  цели), карточка заявки; в админке — из карточки пользователя и рядом
  с полем автора у фото, команды, события и человека. Для анонимизированного
  аккаунта, отсутствующего автора и заявителя-анонима ссылки нет: показывать
  нечего. На публичных страницах и в письмах ссылки нет.

---

## 5. Шаги

### 1. [x] Поле `PersonClaim.message`: модель, миграция, админка, фабрика

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/models.py`;
  - `apps/moderation/migrations/0005_personclaim_message.py` (сгенерировать
    `make migrations`);
  - `apps/moderation/admin.py`;
  - `tests/factories.py`;
  - `tests/test_person_claim.py`.
- Содержание:
  - в `PersonClaim` добавить поле
    `message = models.TextField(_("сообщение заявителя"), blank=True)` —
    `blank=True` для старых заявок и миграции; обязательность даёт форма;
  - миграция `AddField` без data-миграции: у старых заявок пустая строка;
  - `PersonClaimAdmin`: добавить `message` в `readonly_fields`;
  - `PersonClaimFactory` в `tests/factories.py`: добавить
    `message="Это я, играл в команде в 1990-е."` (по умолчанию непустое,
    тесты пустого сообщения задают `message=""` явно);
  - тесты модели: значение по умолчанию — пустая строка; сообщение
    сохраняется; `PersonClaimAdmin.readonly_fields` содержит `message`.
- Критерий: `make migrations` не оставляет неприменённых изменений,
  `make test-fresh` зелёный, целевые тесты зелёные.

### 2. [ ] Форма заявки и передача сообщения в сервис

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/forms.py`;
  - `apps/moderation/claims.py`;
  - `tests/test_person_claim.py`.
- Содержание:
  - в `apps/moderation/forms.py`:
    - константа `MAX_CLAIM_MESSAGE_LENGTH = 1000`;
    - `ClaimForm(BootstrapFormMixin, forms.Form)`:
      - `message = forms.CharField(label=_("Расскажите о себе"), max_length=MAX_CLAIM_MESSAGE_LENGTH, widget=forms.Textarea(attrs={"rows": 4, "placeholder": _("Город, команда, годы, как вас знают в архиве.")}), help_text=_("Это увидит только модератор. Пара слов поможет проверить заявку."))`;
      - `clean_message`: `strip()`, пустое → `ValidationError(_("Напишите пару слов о себе: модератору нужно понять, что карточка ваша."))`;
      - ошибки показываются в шаблоне вручную (как в других формах проекта), `novalidate` не обязателен, но `required` у поля есть;
  - в `apps/moderation/claims.py`:
    - `submit_claim(user, person, message="")`: сохраняет `message=message.strip()`
      в создаваемую заявку; при гонке (`IntegrityError`) возвращает уже
      открытую заявку (её сообщение не перезаписывается);
    - обязательность сообщения в сервисе не дублируется: это правило формы
      (как `QueueRejectForm` и `reject_claim`), а сервис принимает строку;
  - тесты: `ClaimForm` — пустое и пробельное сообщение невалидно, слишком
    длинное невалидно, нормальное обрезается по краям, ошибка содержит
    подсказку; `submit_claim` сохраняет сообщение, обрезает пробелы,
    повторная подача не перезаписывает сообщение существующей заявки.
- Критерий: целевые тесты зелёные.

### 3. [ ] Страница подтверждения заявки и ссылка «Это я»

- Навыки: `koda-coder`.
- Файлы:
  - `apps/catalog/views.py`;
  - `apps/catalog/urls.py`;
  - `templates/catalog/person_claim.html` (новый);
  - `templates/catalog/partials/person_claim.html`;
  - `static/css/sportmemo.css`;
  - `tests/test_person_page.py`;
  - `tests/test_person_claim.py`.
- Содержание:
  - `person_claim(request, slug)` в `apps/catalog/views.py`:
    - декораторы: `@login_required`, `@never_cache`,
      `@require_http_methods(["GET", "POST"])`; `@post_action` убрать;
    - `person = get_visible_or_404(Person, request=request, slug=slug)`;
    - `state = claims.claim_state_for(request.user, person)`;
      - `state.key == claims.STATE_PENDING` → `messages.info(_("Заявка уже
        на рассмотрении."))` и `redirect(person.get_absolute_url())`;
      - `not state.can_submit` → `messages.error(_("Эту карточку сейчас нельзя
        заявить."))` и `redirect(person.get_absolute_url())`;
    - GET: `form = ClaimForm()`, контекст: `person`, `form`, `state`
      (для причины прошлого отклонения), `hero_photo` (главное фото по
      правилу карточки: `person.avatar`, если видим, иначе первое видимое
      фото с человеком — либо проще: `person.avatar`, если он видим; правило
      одно с `person_detail`, вынести хелпер не обязательно, но не
      дублировать условие — взять `person.avatar if person.avatar_id and
      person.avatar.is_public else None`), `first_membership` (первая
      команда из `person.memberships.select_related("team")`, если есть),
      `next_url = person.get_absolute_url()`, `meta` с `noindex=True,
      nofollow=True`, крошки «Главная → <public_name> → Заявка «Это я»»;
    - POST: `form = ClaimForm(request.POST)`; невалидна — `render` того же
      шаблона со `status=400`; валидна —
      `claim = claims.submit_claim(request.user, person, form.cleaned_data["message"])`;
      `claim is None` → `messages.error(_("Эту карточку сейчас нельзя
      заявить."))`; иначе `messages.success(_("Заявка отправлена. Модератор
      проверит её и может написать вам на почту."))`; редирект
      `safe_next(request, person.get_absolute_url())`;
  - `apps/catalog/urls.py`: маршрут остаётся `people/<uslug:slug>/claim/`,
    комментарий обновить: GET — страница подтверждения, POST — отправка;
  - `templates/catalog/partials/person_claim.html`:
    - при `claim_state.can_submit` — ссылка
      `<a class="btn btn-outline-secondary btn-sm" href="{{ claim_state.action_url }}">`
      с иконкой `bi-person-check` и текстом «Это я» (форма больше не нужна);
    - подпись под ссылкой: «Если на карточке вы — нажмите и расскажите
      о себе. Заявку проверит модератор.» (коротко, без обещаний);
    - при `claim_state.message` и `claim_state.reason` — как сейчас
      (статус и причина отклонения);
    - скрытый `next` в партиале больше не нужен;
  - `templates/catalog/person_claim.html` (новый, по образцу
    `person_edit.html` / `report_form.html`):
    - заголовок «Заявка «Это я»»;
    - лид: «Если карточка ниже — это вы, подтвердите заявку. Модератор
      проверит её и свяжет карточку с вашим аккаунтом. После подтверждения
      вы сможете править карточку сами.»;
    - краткая карточка человека: фото (если есть), `person.public_name`,
      годы жизни (`birth_year`/`death_year` в той же логике, что шапка
      карточки), первая команда (если есть); фамилия — только `public_name`
      и `last_name`, как в очереди, без `display_name`;
    - предупреждение: «Если вы не уверены, что это ваша карточка, не
      отправляйте заявку.»;
    - если `state.reason` (прошлая заявка отклонена) — блок «Прошлая заявка
      отклонена: {{ state.reason }}»;
    - форма `method="post" action="{% url 'catalog:person_claim' person.slug %}"`
      с `{% csrf_token %}`, скрытым `next` (`{{ next_url }}`), полем
      `form.message` (label, textarea, help_text, ошибки), кнопкой
      «Отправить заявку» и ссылкой «Отмена» на карточку;
    - вложенных форм нет; без JavaScript форма работает;
  - `static/css/sportmemo.css`: `.person-claim__card` (превью: фото + имя +
    годы + команда), `.person-claim__notice` (предупреждение и причина),
    `.person-claim__form` — минимально, не ломая существующие
    `.person-claim*` и `.person-edit*`;
  - тесты:
    - обновить `tests/test_person_page.py` (`TestPersonClaimOnPage`):
      - кнопка на свободной карточке — ссылка на
        `reverse("catalog:person_claim", args=[person.slug])`;
      - POST создаёт заявку с `message` (через страницу подтверждения:
        GET → POST) и возвращает на карточку;
      - GET страницы подтверждения — 200, содержит объяснение, `public_name`,
        поле `message`, кнопку «Отправить заявку»;
      - повторный GET при открытой заявке → редирект на карточку с
        сообщением «Заявка уже на рассмотрении.»;
      - POST без сообщения / с пробельным → 400, заявка не создана;
      - POST при занятой карточке → редирект с «Эту карточку сейчас нельзя
        заявить.», заявка не создана;
      - отклонённая заявка: страница подтверждения показывает причину и
        принимает новую заявку;
      - посторонний черновик — 404 на GET и POST;
      - аноним на GET → вход с `next`, равным адресу страницы заявки
        (GET-адрес открывается после входа);
      - `next` из формы проверяется от открытого редиректа;
    - обновить `tests/test_person_claim.py`: вызовы `submit_claim` без
      сообщения допустимы (сервис не требует), тесты, создающие заявку через
      POST страницы человека, передают `message`; тест «GET is 405» заменён
      тестом страницы подтверждения;
  - тест `tests/test_profile.py` (`test_profile_has_no_claim_form_but_points_
    to_person_page`) — проверить, что не сломался: ссылки `/claim/` в профиле
    по-прежнему нет.
- Критерий: целевые тесты зелёные, `make lint` чист.

### 4. [ ] Страница аккаунта для модератора

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/users.py` (новый);
  - `apps/moderation/views.py`;
  - `apps/moderation/urls.py`;
  - `templates/moderation/user_detail.html` (новый);
  - `static/css/sportmemo.css`;
  - `tests/test_moderation_user.py` (новый).
- Содержание:
  - `apps/moderation/users.py` — правила и сборка данных (модели через
    `apps.get_model` / `get_user_model` внутри функций, как в `claims.py`):
    - `email_status(user)` → «email подтверждён» / «email не подтверждён» /
      «аккаунт удалён» (по `anonymized_at`; подтверждение — `EmailAddress`
      с `verified=True`; запрос пачкой, если вызывается для списка);
    - `account_status(user)` → «активен» / «отключён» / «аккаунт удалён»;
    - `scope_label(user)` → «все виды спорта» для админа/суперадмина,
      «—» без области, иначе названия видов спорта через запятую
      (`user.moderated_sports.all()`);
    - `_visible_photos_qs(user, moderator)`:
      - `Photo.objects.filter(uploaded_by=user)`;
      - для модератора без области — только `status=published,
        deleted_at__isnull=True`; для области — плюс черновики/скрытые
        с `sport_id__in`; для админа/суперадмина — всё;
      - для счётчика «всего» — вся выборка по правилу, чтобы не раскрывать
        чужие черновики;
    - `_photo_row(photo, moderator)` → датакласс `PhotoRow` с готовыми
      полями: `title` (`photo.display_caption` или «Без подписи»), `status`
      (`photo.get_status_display()` / «Удалено» / «Слито»), `url` (публичная
      страница, если фото публичное и не удалено/не слито; `photos:photo_edit`,
      если черновик виден модератору; иначе пустая строка), `created_at`;
    - `_comment_row(comment)` → `CommentRow`: `text` (обрезанный до 200
      символов с многоточием), `status` (`get_status_display()`), `target`
      (подпись цели и ссылка, если цель доступна: публичная или модератору
      области; удалённая цель — текст «объект удалён» без ссылки),
      `created_at`;
    - `_claim_row(claim)` → `ClaimRow`: `person_name` (`public_name`),
      `last_name` (отдельно, как в очереди), `person_url` (если человек
      жив и опубликован), `status` (`get_status_display()`), `created_at`,
      `decided_at`, `decided_by` (подпись модератора или пусто), `reason`;
    - `_report_row(report)` → `ReportRow`: `reason` (`get_reason_display()`),
      `status` (`get_status_display()`), `target` (подпись цели и ссылка
      по тому же правилу, что у комментария), `created_at`;
    - `_team_row(team)` / `_event_row(event)` → строки с `name`, `status`,
      `url` (публичная страница или правка при праве), `created_at`;
    - `AccountCard` (датакласс): `summary` (`UserSummary`: `pk`,
      `display_name`, `email`, `email_url` (пусто у анонимизированного),
      `joined`, `email_status`, `account_status`, `role_label`, `is_trusted`,
      `scope_label`, `person_name`, `person_url`, `claims_total`,
      `photos_total`, `photos_published`, `comments_total`, `reports_total`,
      `teams_total`, `events_total`), списки `claims`, `photos`, `comments`,
      `reports`, `teams`, `events` (последние 10–20, свежие сверху),
      и флаги `has_*` (или шаблон проверяет пустоту списка — как в
      существующих шаблонах);
    - `account_card(user, moderator)` — собирает карточку: `EmailAddress`
      одним запросом, счётчики `Count`, последние списки с `select_related`;
      число запросов не растёт с числом заявок и объектов;
    - `user_summary(user)` — облегчённая сводка для карточки заявки
      (используется в шаге 6, чтобы не дублировать правила);
  - `apps/moderation/views.py`:
    - `moderation_user_detail(request, pk)`: `@login_required`,
      `@never_cache`, `@require_GET`; не-модератор → `PermissionDenied`;
      `User = get_user_model()`, `user_obj = User.objects.filter(pk=pk).first()`,
      нет → `Http404`; `card = users.account_card(user_obj, request.user)`;
      контекст: `account=user_obj`, `card`, `meta` с `noindex=True,
      nofollow=True`, крошки «Главная → Заявки «это я» → <имя>» (имя —
      `display_name` или email; для анонимизированного — «Удалённый
      пользователь»); шаблон `moderation/user_detail.html`;
  - `apps/moderation/urls.py`: `path("moderation/users/<int:pk>/",
    views.moderation_user_detail, name="user_detail")` — рядом с заявками,
    список заявок не перехватывается (префиксы разные);
  - `templates/moderation/user_detail.html`:
    - шапка: имя, плашка статуса аккаунта, email ссылкой `mailto:` (если
      есть), дата регистрации, статус email, роль, доверенный автор,
      область модератора, связанная карточка человека (ссылка или «не
      связан»);
    - секции (заголовок, счётчик, список или пустая подпись):
      «Заявки «это я»» (человек, статус, дата, причина, решил),
      «Фото» (заголовок/подпись, статус, дата, ссылка),
      «Комментарии» (текст, цель, статус, дата),
      «Команды и события» (название, статус, дата, ссылка),
      «Жалобы» (причина, цель, статус, дата);
    - ссылка «Назад к заявкам» на `moderation:claims`;
    - никаких кнопок решений: страница только читает;
  - `static/css/sportmemo.css`: `.moderation-user__*` — шапка и секции;
    переиспользовать `.profile-facts`, `.detail-section`, `.people-queue`
    где уместно, не ломая существующие стили;
  - тесты (`tests/test_moderation_user.py`):
    - аноним → редирект на вход; обычный пользователь → 403; модератор → 200;
    - несуществующий pk → 404;
    - `noindex` и `nofollow` в разметке; `never_cache` (заголовок кэша);
    - показывает email, дату регистрации, статус email, роль, доверенного,
      область, связанную карточку;
    - анонимизированный аккаунт: «Аккаунт удалён», нет `mailto`, email
      не печатается;
    - заявки: открытые, подтверждённые и отклонённые видны, причина и
      решивший модератор напечатаны, скрытая фамилия — через `public_name`
      и отдельную строку фамилии (как в очереди);
    - фото: опубликованные видны модератору любой области; черновик своей
      области — виден; черновик чужой области — не виден и не считается;
      удалённое — без ссылки; ссылка на публичное фото ведёт на страницу;
    - комментарии: текст и цель; скрытый комментарий виден с подписью
      статуса; цель-черновик чужой области — без ссылки;
    - жалобы, команды, события — показываются и не падают на удалённой цели;
    - число запросов не растёт: `assertNumQueries` на странице с одной и
      несколькими заявками/фото (один порог, например ≤ 20 запросов).
- Критерий: целевые тесты зелёные, `make lint` чист.

### 5. [ ] Ссылки на аккаунт в очередях, на публичных страницах и в админке

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/users.py`;
  - `apps/moderation/queue.py`;
  - `apps/moderation/people.py`;
  - `apps/moderation/reports.py`;
  - `templates/moderation/partials/queue_card.html`;
  - `templates/moderation/partials/person_card.html`;
  - `templates/moderation/partials/report_card.html`;
  - `apps/photos/views.py`;
  - `apps/catalog/views.py`;
  - `templates/photos/photo_detail.html`;
  - `templates/catalog/team_detail.html`;
  - `templates/catalog/event_detail.html`;
  - `templates/catalog/person_detail.html`;
  - `templates/partials/moderator_author_link.html` (новый);
  - `apps/core/admin_mixins.py`;
  - `apps/accounts/admin.py`;
  - `apps/photos/admin.py`;
  - `apps/catalog/admin.py`;
  - `static/css/sportmemo.css`;
  - `tests/test_moderation_queue.py`, `tests/test_moderation_people.py`,
    `tests/test_reports_ui.py`, `tests/test_moderation_user.py`,
    `tests/test_photos.py`, `tests/test_team_page.py`,
    `tests/test_event_page.py`, `tests/test_person_page.py`,
    `tests/test_admin.py`.
- Содержание:
  - `apps/moderation/users.py`:
    - `account_url(user) -> str`: `reverse("moderation:user_detail",
      args=[user.pk])`, если пользователь есть и не анонимизирован; иначе
      пустая строка. Одна точка правила для очередей, страниц и админки;
    - `moderator_account_url(request, author) -> str`: пустая строка для
      не-модератора, для анонима и для автора без пользователя; иначе
      `account_url(author)`. Нужна публичным страницам: шаблон не должен
      сам решать, показывать ли ссылку;
  - очереди:
    - `QueueCard` получает `author_url: str = ""`; `build_card()` заполняет
      его через `users.account_url(getattr(obj, spec.author_field, None))`;
    - `PersonCard` получает `author_url: str = ""`; `build_card()` заполняет
      через `users.account_url(person.created_by)`;
    - `ReportCard` получает `reporter_url: str = ""`, `target_author: str = ""`,
      `target_author_url: str = ""`; `build_card()` берёт заявителя
      (`users.account_url(report.reporter)`) и автора цели
      (`target_author(target)` — уже импортирован в `reports.py`):
      подпись автора — `display_name or email`, ссылка — `account_url(author)`;
      для анонимной жалобы и отсутствующей цели поля пустые;
    - шаблоны `queue_card.html`, `person_card.html`, `report_card.html`:
      подпись автора/заявителя становится ссылкой при непустом `*_url`,
      иначе печатается текстом; в карточке жалобы добавляется строка
      «Автор объекта: …» со ссылкой, если `target_author` не пуст;
  - публичные страницы (ссылка видна только модератору):
    - новый партиал `templates/partials/moderator_author_link.html`:
      если `author_account_url` не пуст — строка
      `<p class="moderator-author-link"><i class="bi bi-person-badge"></i>
      <a href="{{ author_account_url }}">{% trans "Аккаунт автора" %}</a></p>`;
    - `photo_detail()`: в контекст `author_account_url =
      users.moderator_account_url(request, photo.uploaded_by)` (автор уже
      предвыбран); партиал выводится рядом с блоком действий/плашкой,
      под шапкой; подпись в шаблоне — «Аккаунт загрузившего»;
    - `team_detail()`, `event_detail()`, `person_detail()`: добавить
      `select_related("created_by")` (если ещё не выбран) и
      `author_account_url = users.moderator_account_url(request, obj.created_by)`;
      партиал выводится в шаблоне под шапкой/рядом с действиями;
    - обычный пользователь и гость не видят ссылку и не получают лишних
      запросов: `moderator_account_url()` для них возвращает пустую строку
      без обращения к базе;
    - `static/css/sportmemo.css`: `.moderator-author-link` — мелкая
      служебная строка, не спорит с основными действиями;
  - админка:
    - в `apps/core/admin_mixins.py` добавить `account_link(user)`:
      `format_html('<a href="{}">{}</a>', url, _("Аккаунт"))` при непустом
      `users.account_url(user)`, иначе `—`;
    - `UserAdmin` (`apps/accounts/admin.py`): readonly-метод
      `moderation_account` с `@admin.display(description=_("Страница
      аккаунта"))`, возвращает ссылку на `moderation:user_detail` (для
      админки — всегда при существующем pk, включая анонимизированного:
      суперадмину нужна история); добавить в `readonly_fields` и в
      `fieldsets` («Профиль» рядом с `person`);
    - `PhotoAdmin`: readonly-метод `author_account` (`obj.uploaded_by`),
      в `readonly_fields`, в `fieldsets` («Права» после `uploaded_by`)
      и в `list_display` (колонка «Аккаунт автора»);
    - `TeamAdmin`, `EventAdmin`, `PersonAdmin`: тот же метод по
      `created_by`, в `readonly_fields`, в `fieldsets` («Служебное» после
      `created_by`), в `list_display` (у `EventAdmin` и `PersonAdmin`
      колонки `created_by` сейчас нет — ссылка будет отдельной колонкой);
  - тесты:
    - карточка очереди черновиков: при авторе-пользователе в шаблоне есть
      ссылка на `moderation:user_detail`, у анонимизированного автора —
      нет; `author_url` пуст при `author=None`;
    - карточка очереди людей: ссылка на аккаунт автора, у человека без
      автора — пусто;
    - карточка жалобы: ссылка на заявителя, строка «Автор объекта» со
      ссылкой на автора цели, анонимная жалоба и удалённая цель не падают;
      анонимизированный заявитель/автор — без ссылки;
    - публичные страницы фото, команды, события, человека: модератор видит
      ссылку на аккаунт автора, обычный пользователь и гость — нет
      (`/moderation/users/` в разметке отсутствует); анонимизированный
      автор — ссылки нет;
    - админка: у пользователя есть ссылка на страницу аккаунта; у фото,
      команды, события и человека — ссылка рядом с автором; у объекта без
      автора и у анонимизированного автора — «—»;
    - число запросов на публичной странице для гостя не выросло
      (`assertNumQueries` или сравнение).
- Критерий: целевые тесты зелёные, `make lint` чист.

### 6. [ ] Карточка заявки в очереди: данные заявителя и сообщение

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/claims.py`;
  - `templates/moderation/claims.html`;
  - `templates/moderation/partials/claim_card.html`;
  - `static/css/sportmemo.css`;
  - `tests/test_person_claim.py`.
- Содержание:
  - `apps/moderation/claims.py`:
    - `ClaimCard` расширить полями: `applicant_url` (адрес
      `moderation:user_detail` или пустая строка, если заявителя нет),
      `applicant_email`, `applicant_email_url` (`mailto:` или пустая строка
      у анонимизированного/без email), `applicant_joined` (дата регистрации),
      `applicant_email_status` (готовая подпись из `users.email_status()`),
      `applicant_activity` (готовая строка «Фото: N · Комментариев: M»),
      `message_text` (`claim.message` или «Заявитель не оставил пояснения.»);
    - `build_cards(claims_list)` — пачкой: `user_ids`, `EmailAddress`
      (verified по `user_id`), `Photo` и `Comment` с
      `values("uploaded_by_id").annotate(Count("pk"))` /
      `values("author_id").annotate(Count("pk"))`; один запрос на каждый
      показатель на порцию, а не на карточку;
    - `build_card(claim)` оставить как обёртку `build_cards([claim])[0]`
      (или переписать `claims_page` на `build_cards`, а `build_card`
      удалить, если он больше нигде не нужен — проверить `grep`);
    - `claims_page(user, request)` использует `build_cards(page_obj.object_list)`;
    - `claim_applicant_label()` остаётся для дайджеста (не менять);
  - `templates/moderation/partials/claim_card.html`:
    - блок заявителя:
      - «Заявитель: <a href="{{ card.applicant_url }}">{{ card.applicant }}</a>»
        (если `applicant_url` пуст — текст);
      - email ссылкой `mailto:` (если `applicant_email_url` не пуст);
      - «на сайте с {{ card.applicant_joined|date:"j E Y" }}»,
        `{{ card.applicant_email_status }}`, `{{ card.applicant_activity }}`;
    - блок сообщения: `<p class="claim-card__message">{{ card.message_text }}</p>`
      (с сохранением переносов строк через CSS `white-space: pre-line`);
    - ссылки: «Карточка», «Редактировать», «Аккаунт заявителя» (если
      `applicant_url`), как сейчас;
    - блокировка и формы подтверждения/отклонения не меняются;
  - `templates/moderation/claims.html`: лид дополнить подсказкой:
    «Проверьте сообщение заявителя, его аккаунт и карточку. Если сомневаетесь,
    напишите заявителю на почту.»;
  - `static/css/sportmemo.css`: `.claim-card__applicant`,
    `.claim-card__meta`, `.claim-card__message` (рамка/фон как у цитаты,
    `white-space: pre-line`, `overflow-wrap: anywhere`);
  - тесты (`tests/test_person_claim.py`):
    - карточка содержит email, `applicant_url` на `moderation:user_detail`,
      дату регистрации, статус email, строку активности, сообщение;
    - сообщение с переносами строк печатается (в разметке есть текст);
    - пустое сообщение даёт подпись «Заявитель не оставил пояснения.»;
    - заявка без заявителя (`user=None`) не падает и даёт пустые
      `applicant_url`/`applicant_email_url` и подпись «заявитель неизвестен»;
    - анонимизированный заявитель: статус «аккаунт удалён», нет `mailto`;
    - `assertNumQueries` на странице с несколькими заявками: число запросов
      не растёт с числом карточек (сравнить 1 и 3 заявки с порогом или
      равенством);
    - обновить существующие тесты очереди, если они ожидают прежний набор
      полей `ClaimCard`.
- Критерий: целевые тесты зелёные, `make lint` чист.

### 7. [ ] Тексты, письма и локализация

- Навыки: `koda-coder`.
- Файлы:
  - `templates/core/rules.html`;
  - `templates/accounts/profile.html`;
  - `templates/moderation/email/claim_decision.txt` (при необходимости);
  - `locale/ru/LC_MESSAGES/django.po`;
  - `locale/en/LC_MESSAGES/django.po`;
  - `tests/test_rules_texts.py`;
  - `tests/test_profile.py`.
- Содержание:
  - `/rules/`: строку про заявку «Это я» обновить под новое поведение:
    «Если ваша карточка уже есть в архиве, откройте её и нажмите «Это я».
    Расскажите о себе: город, команда, годы. Заявку проверит модератор и
    может написать вам на почту. После подтверждения вы правите свою
    карточку сами: сведения, команды, варианты имени и биографию. Фамилию
    несовершеннолетнего по-прежнему открывает только модератор.»;
  - профиль: «Если ваша карточка уже есть в архиве, откройте её, нажмите
    «Это я» и расскажите о себе — модератор проверит заявку.» (убрать
    «отправьте заявку», если формулировка расходится с кнопкой);
  - письмо о решении: проверить текст `claim_decision.txt` — при
    подтверждении он уже говорит «Заявка подтверждена…», при отклонении
    показывает причину; менять только если после новых текстов появится
    расхождение (например, упомянуть, что можно подать заново после
    исправления — по желанию, не обязательно);
  - `make i18n`: извлечь строки, снять/проверить fuzzy-блоки, заполнить
    `locale/en/LC_MESSAGES/django.po` вручную (без автоперевода), для
    русского каталога выровнять пустые `msgstr` по `msgid`, скомпилировать;
  - обновить `tests/test_rules_texts.py` и `tests/test_profile.py` под новые
    формулировки.
- Критерий: `make i18n` не оставляет fuzzy и пустых переводов в en,
  целевые тесты зелёные, `make lint` чист.

### 8. [ ] Документация, бэклог, версия и финальная проверка

- Навыки: `koda-coder`, `semver-checker`.
- Файлы:
  - `KODA.md`;
  - `AGENTS.md`;
  - `.koda/plans/person-card-unified.md`;
  - `.koda/backlog.md`;
  - `pyproject.toml`;
  - `uv.lock`.
- Содержание:
  - `KODA.md` и `AGENTS.md` синхронно:
    - в разделе про заявку «это я» добавить: поле `message` (обязательное
      в форме), страница подтверждения `GET/POST /people/<slug>/claim/`,
      кнопка-ссылка, карточка очереди с email/аккаунтом/активностью/
      сообщением, страница аккаунта `/moderation/users/<pk>/` (закрыта
      ролью, `noindex`, фото с учётом области);
    - добавить правило о ссылках на аккаунт: очереди (черновики, люди,
      жалобы, заявки), публичные страницы объектов — только модератору,
      админка; для анонимизированного аккаунта ссылки нет; на публичных
      страницах и в письмах для обычных пользователей ссылки нет;
    - в «Текущем состоянии» обновить версию 0.58.0 и описание шага 4;
    - в «Публичном интерфейсе» и «Правилах для кода» — новые правила:
      сообщение обязательно в форме, а не в сервисе; страница аккаунта
      служебная; email только модератору; карточка очереди собирает
      активность пачкой; ссылка на аккаунт — через `account_url()` /
      `moderator_account_url()`;
  - мастер-план `person-card-unified.md`: отметить шаг 4 (ссылка на план
    и статус «готово»);
  - `.koda/backlog.md`:
    - отметить доработку P2-7б (проверка заявки) — добавить строку или
      примечание со ссылкой на план;
    - добавить **P4-15** в «Идеи этапа 4 (не подэтапы)»: автоматическое
      присвоение статуса доверенного автора (`User.is_trusted`) по числу
      опубликованных вкладов без отклонений. Идея владельца 2026-12-20:
      пользователь, у которого опубликованы несколько фото, пара событий
      и команда, не должен и дальше ждать модератора. В задаче описать
      пороги (сколько объектов и какие типы), окно и сброс при отклонении,
      запись решения (журнал/история), уведомление модератора и
      возможность отзыва статуса; правило — отдельным сервисом в
      `apps/moderation`, а не в представлениях. Приоритет P2, берётся
      отдельным решением после первых данных;
  - `semver-checker`: bump **0.57.0 → 0.58.0 (minor)** (новая возможность
    и миграция), `uv lock`, строка `Bump version: 0.57.0 → 0.58.0 (minor)`
    в сообщении финального коммита;
  - финальная проверка: `make lint`, `make test-fresh` (новая миграция),
    `make test`; проверить `git diff --stat` и что план отмечен `[x]`.
- Критерий: `make lint` и `make test` зелёные, версия 0.58.0 в
  `pyproject.toml` и `uv.lock`, документация синхронна, план закрыт.

---

## 6. Порядок и зависимости

1. Шаг 1 (модель) → шаг 2 (форма и сервис): без поля и формы нечего
   сохранять.
2. Шаг 2 → шаг 3 (страница подтверждения): форма нужна представлению.
3. Шаг 4 (страница аккаунта) можно делать независимо от шага 3: она не
   зависит от страницы подтверждения, но нужна шагам 5 и 6 (ссылки на
   аккаунт).
4. Шаг 5 (ссылки на аккаунт в очередях, на публичных страницах и в админке)
   — после шага 4: нужен маршрут `moderation:user_detail` и
   `users.account_url()`.
5. Шаг 6 (карточка очереди) — после шага 4 и шага 1 (сообщение и сводка
   заявителя).
6. Шаг 7 (тексты и локализация) — после 3, 5 и 6, чтобы тексты описывали
   готовое поведение.
7. Шаг 8 — последний: документация, бэклог (включая P4-15), версия,
   финальные прогоны.

**Проверка после каждого шага:** `grep` по целевым файлам, что правки есть,
затем `make lint` и целевые тесты; коммит шага с простым английским
заголовком (`feat: ...` / `fix: ...`). Новые миграции — только на шаге 1,
поэтому `make test-fresh` обязателен после него (и перед финальным
прогоном).

**Решения по открытым вопросам (владелец, 2026-12-20):**

- Ссылка на страницу аккаунта нужна не только в карточке заявки: она
  стоит в очередях (черновики, люди, жалобы), на публичных страницах
  объектов для модератора и в админке — чтобы модератор мог открыть
  аккаунт автора и по опубликованным материалам, в том числе доверенного
  автора, который не попадает в очередь.
- Раздел «Жалобы» на странице аккаунта остаётся: он помогает оценить
  заявителя.
