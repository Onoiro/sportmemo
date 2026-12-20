# SportMemo — единая карточка человека, шаг 5: заявка «Это я» на черновике

Дата создания: 2026-12-20
Статус: **на утверждении** (владелец, 2026-12-20)
Мастер-план: [`person-card-unified.md`](person-card-unified.md)
Предшественник: [`person-card-unified-4-claim-verification.md`](person-card-unified-4-claim-verification.md)
(шаг 4 закрыт в 0.58.0)
Ветка: `feature/person-card-unified` (та же, шаг 5; перед стартом проверить,
что дерево чистое, HEAD `9042787`, версия 0.58.0)
База: версия 0.58.0, тесты 2957
Финал: bump **0.58.0 → 0.59.0 (minor)** + `uv lock`

> **Для новой сессии.** После утверждения владельцем вести реализацию строго
> по шагам, не переходя к следующему до проверки текущего. Файл плана
> поддерживается в актуальном состоянии: `[ ]` → `[x]` по мере выполнения.
> Отмечать шаг выполненным только после `grep`-проверки, что правки реально
> есть в целевых файлах, и после коммита. Миграций схемы в этом плане нет,
> поэтому `make test-fresh` не нужен — достаточно `make test`.
> Перед коммитом — `make lint` и `make test`.

---

## 1. Цель и границы

**Проблема.** Заявка «Это я» подаётся только на опубликованную карточку
(`is_claimable()` и `claim_state_for()` требуют `is_published`,
`claim_blocker()` блокирует подтверждение черновика). При этом частый
сценарий: человек загрузил фото из своего архива, отметил на нём себя как
нового человека — карточка создана черновиком (обычный автор не доверенный),
и на своей же странице он не видит кнопки «Это я». Пока модератор не
опубликует карточку, связать аккаунт нельзя, а модератору при публикации
приходится угадывать, что автор снимка и есть человек на нём.

**Цель.**

1. Заявку «Это я» можно подать на черновик карточки человека (а не только
   на опубликованную), если карточка свободна. Доступ к черновику уже
   отсекает `get_visible_or_404()`: кнопку видит только автор и модератор,
   посторонний получает 404.
2. Подтверждение заявки на черновике публикует карточку тем же решением:
   `approve_claim()` вызывает `publish_object()`, и в журнале появляются
   две записи — `PUBLISH` по человеку и `CLAIM_APPROVED` по заявке.
3. Модератор в очереди заявок видит пометку «Черновик: подтверждение
   опубликует карточку», чтобы решение было осознанным, а на странице
   подтверждения заявитель видит, что карточка ещё не опубликована.

**Что входит:**

- правила заявки в `apps/moderation/claims.py`: черновик и опубликованная
  карточка доступны, скрытая/отклонённая/удалённая (включая слитую) — нет;
- `claim_blocker()`: убрать блокер «Карточка не опубликована», добавить
  причины для удалённой, скрытой и отклонённой карточки;
- `approve_claim()`: публикация черновика через `publish_object()` в той же
  транзакции, с отдельной записью журнала `PUBLISH` по человеку;
- `ClaimCard.draft_note` и пометка в карточке очереди заявок;
- `claim_page_note()` и уведомление на странице подтверждения заявки;
- сообщение модератору после подтверждения: для черновика — «карточка
  опубликована и связана с аккаунтом»;
- тесты правил, сервиса, представления, очереди, шаблонов и страницы
  человека;
- локализация, `KODA.md` / `AGENTS.md`, мастер-план, версия.

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Автоматическая связь автора фото с новым человеком | Автор фото не обязательно тот, кто на снимке; решает модератор |
| Выбор видимости имени при подтверждении заявки | Карточка публикуется как есть: `name_visibility` не меняется. Если у черновика «только имя», фамилию открывает модератор отдельным действием (форма правки / очередь людей) — инвариант № 8 |
| Заявка на скрытую или отклонённую карточку | Скрытие и отклонение — решение модератора; новая заявка его не обходит |
| Пометка черновика в письме-дайджесте | Дайджест даёт ссылку на очередь, где пометка есть; строку сводки не расширяем |
| Изменения схемы и миграции | Не нужны: используются существующие `Person.status`, `deleted_at` и `ModerationAction` |
| Своя заявка модератора | Правило не меняется: свою заявку решает другой модератор |

---

## 2. Решения владельца (2026-12-20)

1. **Заявка «Это я» разрешена на черновике.** Сценарий «загрузил фото —
   отметил себя — подал заявку» частый, и лишний шаг ожидания модератора
   здесь ни к чему: подтверждение заявки и публикация карточки — одно
   решение.
2. **Подтверждение черновика публикует карточку через `publish_object()`.**
   Это отдельная запись `ModerationAction(PUBLISH)` по человеку, чтобы журнал
   остался правдой: решение и опубликовало карточку, и связало аккаунт.
3. **В карточке очереди заявок — пометка «черновик».** Модератор должен
   понимать до нажатия, что подтверждение опубликует карточку.

**Уточнения этого плана (решения, которые нужно соблюдать в коде):**

- **Разрешённые статусы карточки — `draft` и `published`.** Скрытая
  (`hidden`) и отклонённая (`rejected`) карточки заявить нельзя; удалённая
  и слитая — тоже (`merge_into()` помечает источник `deleted_at`, поэтому
  проверки `person.is_deleted` достаточно). Проверка живёт в одной функции
  `_card_claimable(person)` в `claims.py`, её спрашивают `is_claimable()` и
  `claim_state_for()`; `claim_blocker()` даёт отдельные понятные причины.
- **`is_claimable()` не проверяет, кто видит черновик.** Это делает
  `get_visible_or_404()` в представлении: постороннему черновик — 404
  на GET и POST. `is_claimable()` отвечает только на вопрос «можно ли
  подать заявку на эту карточку» и вызывается из шаблона и сервиса, где
  объект уже видим.
- **`claim_blocker()` больше не блокирует черновик.** Вместо «Карточка не
  опубликована.» он даёт причины: «Карточка удалена.», «Карточка скрыта
  модератором.», «Карточка отклонена.»; занятость и проверки заявителя
  остаются как есть.
- **Публикация — в той же транзакции, до установки связи.**
  `approve_claim()` внутри `transaction.atomic()`: если
  `person.status == Status.DRAFT`, вызвать `publish_object(person, moderator)`;
  если он вернул `False` — вернуть `False`, ничего не связывать (транзакция
  откатит начатое). Затем `user.person = person`, `person.is_claimed = True`,
  статус заявки, журнал `CLAIM_APPROVED` и письмо через `on_commit`.
- **Видимость имени при подтверждении не меняется.** `publish_object()` не
  трогает `name_visibility`: карточка публикуется с той видимостью, что
  была. Это защита несовершеннолетних (инвариант № 8); модератор может
  открыть фамилию отдельным действием.
- **Журнал: две записи, два объекта.** `publish_object()` пишет `PUBLISH`
  по `Person`, `approve_claim()` — `CLAIM_APPROVED` по `PersonClaim`.
  Тест проверяет обе записи и что на опубликованной карточке записи
  `PUBLISH` нет.
- **Пометка в очереди — готовое поле `ClaimCard.draft_note`.** Пустая строка
  для не-черновика; для черновика — «Черновик: подтверждение опубликует
  карточку.». Шаблон печатает блок, если поле непустое, и ничего не
  сравнивает со статусом.
- **Уведомление на странице подтверждения — готовый текст
  `claims.claim_page_note(person)`.** Для черновика — «Карточка ещё не
  опубликована: модератор опубликует её вместе с подтверждением заявки.»,
  иначе пустая строка. Представление `person_claim` кладёт его в контекст
  как `draft_notice`; шаблон печатает, если непусто.
- **Сообщение после подтверждения в `claim_decide` зависит от того, был ли
  черновик.** Для черновика — «Заявка подтверждена: карточка опубликована
  и связана с аккаунтом.», для опубликованной — прежнее «Заявка
  подтверждена: карточка связана с аккаунтом.». Признак запоминается до
  вызова сервиса (`was_draft`).
- **Дайджест не меняем.** Строка сводки по-прежнему даёт имя и заявителя,
  ссылка ведёт в очередь, где пометка уже есть.
- **Партиал на странице человека не меняем.** Подпись под кнопкой «Это я»
  общая и верна для черновика; уведомление о публикации показывается на
  странице подтверждения, куда ведёт кнопка.

---

## 3. Что уже есть и используется

- `apps/moderation/claims.py`: `person_has_owner()`, `open_claim_for()`,
  `latest_claim_for()`, `is_claimable()` (сейчас требует `is_published`),
  `submit_claim()`, `claim_blocker()` (сейчас блокирует черновик),
  `ClaimState` / `claim_state_for()` (сейчас для черновика `STATE_NONE`),
  `owner_label()`, `is_own_claim()`, `is_open_claim()`, `open_claims()`,
  `pending_claims()`, `claim_applicant_label()`, `ClaimCard`, `_person_url()`
  (для черновика уже `None`), `build_cards()`, `claims_page()`.
- `apps/moderation/services.py`: `publish_object()` (проверяет
  `_require_rights`, отказывает на удалённом и уже опубликованном, вызывает
  `obj.publish(moderator=user)` и пишет `ModerationAction(PUBLISH)`),
  `approve_claim()` (сейчас отказывает по `claim_blocker()`), `reject_claim()`.
- `apps/moderation/views.py`: `claim_decide()` — блокировка строки,
  проверка `claim_blocker()`, вызов `services.approve_claim()`, сообщение
  успеха; `claims_list()`.
- `apps/moderation/models.py`: `PersonClaim`, `PersonClaimStatus`,
  `ModerationActionType.PUBLISH`, `ModerationActionType.CLAIM_APPROVED`.
- `apps/core/models.py`: `Status` (`draft`, `published`, `hidden`,
  `rejected`), `StatusModel.publish()`, `SoftDeleteModel.is_deleted`,
  `MergeableModel.merge_into()` (помечает источник `deleted_at`).
- `apps/core/shortcuts.py`: `get_visible_or_404()` — черновик человека
  видят только автор (`created_by`) и модератор, остальным 404.
- `apps/catalog/views.py`: `person_detail()` (кладёт `claim_state`),
  `person_claim()` (GET — страница подтверждения, POST — отправка;
  `get_visible_or_404()`, `claim_state_for()`, `ClaimForm`,
  `submit_claim()`).
- `templates/catalog/person_claim.html` — страница подтверждения (лид,
  краткая карточка, предупреждение, причина прошлого отклонения, форма).
- `templates/catalog/partials/person_claim.html` — кнопка «Это я» и статусы
  на странице человека.
- `templates/moderation/claims.html`, `partials/claim_card.html` — очередь
  заявок; карточка печатает `name`, `last_name`, заявителя, сообщение,
  ссылки и `blocker` (если блокер — вместо кнопки «Подтвердить»).
- `static/css/sportmemo.css`: блоки `.claim-card*`, `.person-claim*`.
- `tests/test_person_claim.py`: `TestIsClaimable`, `TestSubmitClaim`,
  `TestClaimBlocker`, `TestClaimStateFor`, `TestApproveClaim`,
  `TestClaimsQueue`, `TestClaimsTemplate`, `TestClaimDecideApprove`;
  `tests/test_person_page.py`: `TestPersonClaimOnPage` (включая
  `test_draft_is_404_for_stranger`).
- `tests/factories.py`: `PersonFactory` (по умолчанию `status=draft`),
  `PersonClaimFactory` (по умолчанию `person` опубликован).

---

## 4. Модель доступа и сценарии

| Кто | Карточка-черновик | Кнопка «Это я» | Страница подтверждения | Очередь заявок | Подтверждение |
|---|---|---|---|---|---|
| Гость | 404 на странице человека | — | редирект на вход с `next` | редирект на вход | — |
| Посторонний вошедший | 404 | нет | 404 (GET и POST) | нет | — |
| Автор черновика | видит (свой черновик) | ссылка «Это я», если карточка свободна | 200, уведомление о черновике, POST создаёт заявку | нет | — |
| Модератор | видит | по тем же правилам (свою заявку решает другой) | по тем же правилам | видит заявку с пометкой «Черновик» | подтверждение публикует карточку и связывает аккаунт |
| Вошедший, карточка занята / заявка открыта | — | нет / статус | редирект с сообщением | нет | — |
| Скрытая / отклонённая / удалённая карточка | видна только автору/модератору, кроме удалённой | нет | редирект «Эту карточку сейчас нельзя заявить.» | открытая заявка видна, но с блокером | блокер: карточка скрыта / отклонена / удалена |

Правила:

- Заявка разрешена на карточке в статусе `draft` или `published`, если она
  не удалена и не занята, а у заявителя нет своей карточки и открытой
  заявки на эту.
- Доступ к черновику отсекает `get_visible_or_404()`; `is_claimable()` и
  `claim_state_for()` состояние карточки проверяют, но видимость — нет.
- Подтверждение заявки на черновике публикует карточку через
  `publish_object()` в той же транзакции; отказ публикации отменяет
  подтверждение (заявка остаётся открытой, связь не ставится).
- Публикация и связь — два решения в журнале: `PUBLISH` по человеку и
  `CLAIM_APPROVED` по заявке.
- Видимость имени при подтверждении не меняется.
- Скрытую и отклонённую карточки заявить нельзя; уже поданная на них заявка
  остаётся в очереди, но подтвердить её нельзя — только отклонить.

---

## 5. Шаги

### 1. [x] Правила заявки для черновика и готовые тексты

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/claims.py`;
  - `tests/test_person_claim.py`.
- Содержание:
  - импортировать `from apps.core.models import Status` (это `core`,
    цикла нет — модуль уже импортирует `apps.core.shortcuts`);
  - ввести приватную функцию `_card_claimable(person) -> bool`:
    `not person.is_deleted and person.status in (Status.DRAFT, Status.PUBLISHED)`;
  - `is_claimable()`: заменить `if not person.is_published: return False` на
    `if not _card_claimable(person): return False`; остальные проверки
    (вошедший, не анонимизированный, без своей карточки, свободная
    карточка, нет открытой заявки) не меняются; докстринг обновить: черновик
    разрешён, скрытая/отклонённая/удалённая — нет;
  - `claim_state_for()`: после `person_has_owner()` заменить
    `if not person.is_published: return _state_none()` на
    `if not _card_claimable(person): return _state_none()`; порядок
    «открытая заявка → занятость → состояние карточки → прошлое отклонение
    → доступно» сохранить;
  - `claim_blocker()`: убрать `if not person.is_published`; добавить
    проверки по порядку:
    - `if person.is_deleted: return str(_("Карточка удалена."))`;
    - `if person.status == Status.HIDDEN: return str(_("Карточка скрыта модератором."))`;
    - `if person.status == Status.REJECTED: return str(_("Карточка отклонена."))`;
    занятость (`person_has_owner(person) and person.owner_user != applicant`)
    и проверки заявителя остаются;
  - `ClaimCard`: добавить поле `draft_note: str` (в конец датакласса);
    в `build_cards()` заполнять
    `str(_("Черновик: подтверждение опубликует карточку."))` при
    `person.status == Status.DRAFT`, иначе `""`;
  - добавить функцию `claim_page_note(person) -> str`: для
    `person.status == Status.DRAFT` возвращает
    `str(_("Карточка ещё не опубликована: модератор опубликует её вместе с подтверждением заявки."))`,
    иначе `""`;
  - тесты в `tests/test_person_claim.py`:
    - `TestIsClaimable`: `test_draft_card_cannot_be_claimed` →
      `test_draft_card_can_be_claimed` (assert True); добавить
      `test_hidden_card_cannot_be_claimed`, `test_rejected_card_cannot_be_claimed`,
      `test_deleted_card_cannot_be_claimed`;
    - `TestSubmitClaim`: `test_draft_card_returns_none` →
      `test_draft_card_creates_claim`; добавить отказы для скрытой,
      отклонённой и удалённой карточки;
    - `TestClaimBlocker`: `test_draft_card` →
      `test_draft_card_has_no_blocker` (`is None`); добавить
      `test_deleted_card`, `test_hidden_card`, `test_rejected_card` (тексты
      блокеров);
    - `TestClaimStateFor`: `test_draft_card_gets_none` →
      `test_draft_card_is_available` (`STATE_AVAILABLE`, `can_submit`,
      `action_url` оканчивается на `/claim/`); добавить hidden/rejected/deleted
      → `STATE_NONE`;
    - `TestClaimsQueue`: `test_card_has_draft_note_for_draft` (draft_note
      непустой, `blocker == ""`), `test_card_has_no_draft_note_for_published`
      (`draft_note == ""`);
    - тест `claim_page_note`: для черновика непустая строка, для
      опубликованной — пустая.
- Критерий: `uv run pytest tests/test_person_claim.py -q` зелёный.

### 2. [x] Публикация черновика при подтверждении заявки

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/services.py`;
  - `apps/moderation/views.py`;
  - `tests/test_person_claim.py`.
- Содержание:
  - `approve_claim()`:
    - внутри `with transaction.atomic()`, до установки связи:
      ```
      if person.status == Status.DRAFT and not publish_object(person, moderator):
          return False
      ```
    - затем прежние шаги: `applicant.person = person`,
      `applicant.save(update_fields=["person"])`,
      `person.is_claimed = True`,
      `person.save(update_fields=["is_claimed", "updated_at"])`, статус
      заявки, журнал `CLAIM_APPROVED`, письмо через `transaction.on_commit`;
    - докстринг дополнить: черновик публикуется через `publish_object()` в
      той же транзакции; публикация пишет отдельную запись `PUBLISH` по
      человеку; `name_visibility` не меняется; отказ публикации возвращает
      `False` и ничего не связывает;
  - `claim_decide()` в `apps/moderation/views.py`:
    - импортировать `from apps.core.models import Status`;
    - перед вызовом `services.approve_claim()` запомнить
      `was_draft = claim.person.status == Status.DRAFT`;
    - сообщение успеха: при `was_draft` —
      `_("Заявка подтверждена: карточка опубликована и связана с аккаунтом.")`,
      иначе прежнее `_("Заявка подтверждена: карточка связана с аккаунтом.")`;
  - тесты в `tests/test_person_claim.py`:
    - `TestApproveClaim`:
      - `test_unpublished_person_is_blocked` заменить на
        `test_draft_person_is_published_and_linked`: заявка на черновике
        подтверждается; `person.status == Status.PUBLISHED`,
        `person.moderated_by == moderator`, `person.moderated_at` не пуст,
        `applicant.person_id == person.pk`, `person.is_claimed`, заявка
        `APPROVED`, письмо одно, в журнале по заявке одна запись
        `CLAIM_APPROVED`, по человеку одна запись `PUBLISH` с
        `moderator == moderator`;
      - `test_published_person_is_not_published_again`: на опубликованной
        карточке записей `PUBLISH` по человеку нет (только `CLAIM_APPROVED`
        по заявке);
      - `test_hidden_person_is_blocked`, `test_rejected_person_is_blocked`,
        `test_deleted_person_is_blocked`: `approve_claim` возвращает `False`,
        заявка остаётся `NEW`, связь не ставится, журнал и письмо не пишутся;
      - `test_publish_failure_returns_false`: `monkeypatch.setattr(
        services, "publish_object", lambda *a, **k: False)`; на черновике
        `approve_claim` возвращает `False`, заявка `NEW`, `applicant.person`
        пуст, `person.is_claimed` False, `person.status == DRAFT`, журнала и
        письма нет;
    - `TestClaimDecideApprove`:
      - `test_approve_draft_publishes_and_shows_message`: POST approve на
        черновике — карточка опубликована, ответ содержит «Заявка
        подтверждена: карточка опубликована и связана с аккаунтом.»;
      - существующий `test_approve_links_account_and_logs` (опубликованная
        карточка) остаётся с прежним сообщением.
- Критерий: целевые тесты зелёные.

### 3. [x] Интерфейс: пометка в очереди и уведомление на странице подтверждения

- Навыки: `koda-coder`.
- Файлы:
  - `apps/catalog/views.py`;
  - `templates/catalog/person_claim.html`;
  - `templates/moderation/partials/claim_card.html`;
  - `static/css/sportmemo.css`;
  - `tests/test_person_page.py`;
  - `tests/test_person_claim.py`.
- Содержание:
  - `person_claim()` в `apps/catalog/views.py`: в контекст добавить
    `"draft_notice": claims.claim_page_note(person)`;
  - `templates/catalog/person_claim.html`: после лида (перед краткой
    карточкой) вывести
    `{% if draft_notice %}<p class="person-claim__notice">{{ draft_notice }}</p>{% endif %}`;
  - `templates/moderation/partials/claim_card.html`: после строки фамилии
    (перед заявителем) вывести
    `{% if card.draft_note %}<p class="claim-card__draft"><i class="bi bi-file-earmark" aria-hidden="true"></i> {{ card.draft_note }}</p>{% endif %}`;
  - `static/css/sportmemo.css`: `.claim-card__draft` — цвет
    `var(--bs-secondary-color)`, размер `0.875rem`, отступ `0.25rem 0 0`;
  - тесты:
    - `tests/test_person_page.py` (`TestPersonClaimOnPage`):
      - `test_draft_author_sees_claim_link`: автор черновика (`draft_person`
        создан `user`) видит на странице черновика ссылку на
        `reverse("catalog:person_claim", args=[draft_person.slug])`;
      - `test_draft_confirmation_page_shows_draft_notice`: автор черновика
        открывает GET страницы заявки — 200, содержит текст про «не
        опубликована», поле `message` и кнопку «Отправить заявку»;
      - `test_draft_post_creates_claim`: автор черновика отправляет POST с
        сообщением — заявка создана (`user`, `person`, `NEW`), редирект на
        карточку; на странице черновика появился статус «Заявка на
        рассмотрении»;
      - существующий `test_draft_is_404_for_stranger` остаётся зелёным;
    - `tests/test_person_claim.py` (`TestClaimsTemplate`):
      - `test_draft_card_shows_draft_note_and_approve_button`: заявка на
        черновике — в HTML есть «Черновик: подтверждение опубликует карточку.»,
        есть `value="approve"`, нет текста блокера.
- Критерий: целевые тесты зелёные, `make lint` чист.

### 4. [x] Локализация, документация и версия

- Навыки: `koda-coder`, `semver-checker`.
- Файлы:
  - `locale/ru/LC_MESSAGES/django.po`, `locale/en/LC_MESSAGES/django.po`
    (+ `.mo` после `make i18n`);
  - `KODA.md`, `AGENTS.md`;
  - `.koda/plans/person-card-unified.md`;
  - `pyproject.toml`, `uv.lock`.
- Содержание:
  - `make i18n`; проверить fuzzy-блоки и снять флаги; для русского
    выровнять по `msgid`, для английского заполнить переводы вручную
    (новые строки: `Карточка удалена.`, `Карточка скрыта модератором.`,
    `Карточка отклонена.`, `Черновик: подтверждение опубликует карточку.`,
    `Карточка ещё не опубликована: модератор опубликует её вместе с
    подтверждением заявки.`, `Заявка подтверждена: карточка опубликована и
    связана с аккаунтом.`);
  - `KODA.md`:
    - правило `is_claimable()` / `claim_state_for()`: карточка в статусе
      `draft` или `published`, не удалённая; скрытая, отклонённая и слитая
      нельзя;
    - правило `claim_blocker()`: черновик не блокируется; блокеры —
      удалённая, скрытая, отклонённая, занятая;
    - правило `approve_claim()`: черновик публикуется `publish_object()` в
      той же транзакции, отдельная запись `PUBLISH` по человеку и
      `CLAIM_APPROVED` по заявке; `name_visibility` не меняется; отказ
      публикации отменяет подтверждение;
    - карточка заявки в очереди: готовое поле `draft_note` с пометкой
      «Черновик: подтверждение опубликует карточку.»;
    - страница подтверждения: готовый текст `claim_page_note()` для
      черновика;
    - в разделе про страницу человека («Вошедший без связи на свободной
      опубликованной карточке видит ссылку «Это я»…») — уточнить: на
      свободной карточке, которую он видит, в том числе на черновике;
    - в «Текущем состоянии» — версия 0.59.0, число тестов, шаг 5;
  - `AGENTS.md` — те же правила на английском (синхронизация обязательна);
  - `.koda/plans/person-card-unified.md`: в статусе после шага 4 добавить
    строку о шаге 5 — план
    [`person-card-unified-5-claim-draft.md`](person-card-unified-5-claim-draft.md),
    закрыт в 0.59.0;
  - `semver-checker`: bump **0.58.0 → 0.59.0 (minor)** (новая возможность:
    заявка на черновике и публикация при подтверждении; миграций нет),
    `uv lock`, в сообщение коммита строку `Bump version: 0.58.0 → 0.59.0
    (minor)`.
- Критерий: `make lint`, `make test` зелёные; локализация скомпилирована;
  `KODA.md` и `AGENTS.md` совпадают по смыслу.

### 5. [x] Финальная проверка в браузере

- Навыки: `koda-coder`.
- Файлы: нет (проверка, при находках — правки в файлы шагов 1–3).
- Сценарий:
  1. Вошедший пользователь — автор черновика человека (создан на его фото).
     Открыть страницу черновика: видна ссылка «Это я».
  2. Открыть страницу подтверждения: видно уведомление, что карточка ещё не
     опубликована; отправить заявку с сообщением.
  3. Модератор (не заявитель): `/moderation/claims/` — заявка с пометкой
     «Черновик: подтверждение опубликует карточку», кнопка «Подтвердить».
  4. Подтвердить: сообщение «Заявка подтверждена: карточка опубликована и
     связана с аккаунтом.»; карточка человека открывается публично и
     показывает метку владельца; у заявителя `user.person` — эта карточка.
  5. Проверить журнал: по человеку запись `PUBLISH`, по заявке —
     `CLAIM_APPROVED`; письмо заявителю пришло (в dev — console backend).
- Критерий: сценарий проходит без замечаний; после правок — `make lint` и
  `make test`.

---

## 6. Для новой сессии

1. Прочитать этот план и раздел «Правила для кода» в `KODA.md` (блоки про
   `claims.py`, `approve_claim()`, очередь заявок).
2. Проверить ветку `feature/person-card-unified`, чистое дерево, HEAD
   `9042787`, версию 0.58.0.
3. Идти строго по шагам 1–5; каждый шаг — коммит после `make lint` и
   `make test`. Миграций нет, `make test-fresh` не нужен.
4. После шага 4 обновить `KODA.md`, `AGENTS.md` и мастер-план.
5. Шаг 5 — ручная проверка в браузере; при находках вернуться к нужному
   шагу, исправить, повторить проверку.
