# SportMemo — единая карточка человека, шаг 3: заявка «Это я» (P2-7б)

Дата создания: 2026-12-19
Статус: **утверждён** (владелец, 2026-12-19)
Мастер-план: [`person-card-unified.md`](person-card-unified.md)
Предшественник: [`person-card-unified-2-form.md`](person-card-unified-2-form.md) (закрыт, 0.56.3)
Ветка: `feature/person-card-unified` (та же, новая не создаётся). Сейчас ветка
отстаёт от `master` на один коммит `35cf1f4` (правки UI: порядок блоков
карьеры, размер варианта имени) — перед началом влить `master` в ветку или
пересоздать её от `master`: `run-plan.sh` существующую ветку не обновляет.
База: версия 0.56.3, дерево чистое
Финал: bump **0.56.3 → 0.57.0 (minor)** + `uv lock`

Правки UI в `master` от 2026-12-19 план не затрагивает: он не меняет порядок
блоков карьеры и стили вариантов имени.

> **Для новой сессии.** После утверждения владельцем вести реализацию строго
> по шагам, не переходя к следующему до проверки текущего. Файл плана
> поддерживается в актуальном состоянии: `[ ]` → `[x]` по мере выполнения.
> Отмечать шаг выполненным только после `grep`-проверки, что правки реально
> есть в целевых файлах, и после коммита. После новой миграции обязательно
> `make test-fresh`: иначе тестовая база останется со старой схемой.

---

## 1. Цель и границы

**Цель.** Любой вошедший видит на странице человека кнопку «Это я» и может
попросить связать аккаунт с карточкой. Заявку разбирает модератор в отдельной
очереди: подтверждение ставит `User.person`, `Person.is_claimed = True` и пишет
решение в журнал, отклонение — с обязательной причиной. После подтверждения
права владельца уже работают из шага 2 (`is_person_owner`, полная правка своей
карточки). Анонимизация аккаунта снимает связь и флаг, слияние дубликатов
переносит заявки и связь на канон.

**Что входит:**

- модель `moderation.PersonClaim` (заявитель, человек, статус, причина, решение
  модератора, дата) + миграция + история `simple_history`;
- частичная уникальность: одна открытая заявка на пару «пользователь — человек»;
- правила подачи и состояния заявки в `apps/moderation/claims.py` (одна точка для
  страницы, POST-представления, очереди и дайджеста);
- кнопка «Это я» и состояния «Заявка на рассмотрении» / «Заявка отклонена»
  на странице человека; метка владельца в шапке карточки;
- очередь `/moderation/claims/` и решение `/moderation/claims/<pk>/` по образцу
  `/moderation/people/`; подтверждает любой модератор, кроме заявителя;
- сервис решения `approve_claim()` / `reject_claim()` в
  `apps/moderation/services.py`; типы журнала `claim_approved` / `claim_rejected`;
- письмо заявителю о решении (подтверждение или причина отклонения) фоновой
  задачей, по образцу письма заявителю жалобы;
- анонимизация: `user.person = None` (уже есть), `person.is_claimed = False`,
  открытые заявки закрываются без журнала модератора;
- слияние дубликатов `Person`: перенос заявок и связи «это я» на канон;
- секция заявок в ежедневном дайджесте модератора;
- админка `PersonClaim` только для чтения (аудит);
- тексты `/rules/`, подсказка в профиле, локализация, `KODA.md` / `AGENTS.md`,
  бэклог (P2-7б → готово);
- тесты прав, состояний, очереди, решений, письма, анонимизации и слияния.

**Что не входит:**

| Отложено | Почему / куда |
|---|---|
| Смена `name_visibility` владельцем | Решение № 10 мастер-плана: только модератор |
| Заявка «опекун» для детей и родителей | Шаг 4 мастер-плана |
| Несколько карточек на один аккаунт | Решение № 11 мастер-плана |
| Отзыв заявки заявителем | Не требуется: модератор отклоняет, повторная подача после отклонения разрешена |
| Комментарий заявителя «почему это я» | Кнопка без лишних полей: ветерану с телефона проще, а решает модератор по карточке |
| Автоподтверждение по домену почты или ссылке | Безопасность: связь меняет права, решает человек |
| Мгновенное письмо модераторам о новой заявке | Очередь + ежедневный дайджест, как у черновиков людей |
| Видимость скрытой карточки владельцу | Заявка подаётся на опубликованную; скрытие — отдельное решение модератора |
| Кнопка «Это я» в профиле | Заявка живёт на странице человека; профиль только подсказывает, где её подать |
| HTMX, модальные окна как основа | Решение № 15 мастер-плана: серверный рендеринг, формы работают без JS |
| Правка заявки в админке | Решение принимает сервис из очереди; админка только смотрит |

---

## 2. Решения мастера и уточнения для шага

Из мастер-плана (решения № 12–14, таблица прав раздела 3):

1. Модель `PersonClaim`: пользователь, человек, статус, дата, решение модератора,
   причина; история через `simple_history`.
2. Кнопка «Это я» на странице человека для вошедшего без связи; повторная заявка
   и заявка на уже занятую карточку не создаются.
3. Очередь заявок по образцу `/moderation/people/`; подтверждает любой модератор;
   своя заявка — как у людей: её решает другой модератор.
4. Подтверждение: `user.person = person`, `person.is_claimed = True`, запись
   в журнал; отклонение — с обязательной причиной.
5. Метка в публичной карточке: «Карточку ведёт сам человек» (читателю) /
   «Это я — подтверждено модератором» (владельцу).
6. Анонимизация обнуляет связь и `is_claimed`.
7. Три способности независимы: `is_trusted`, `is_moderator`, владелец карточки.
   Владелец не получает прав модератора и не видит чужих черновиков.

**Уточнения этого плана (решения, которые нужно соблюдать в коде):**

- **Модель живёт в `apps/moderation/models.py`.** Заявка существует только ради
  решения модератора, как `Report`; очередь, сервис и журнал уже в `moderation`.
  FK на `catalog.Person` — строкой (`"catalog.Person"`), без импорта каталога:
  цикла приложений нет. Миграция `moderation/0004_personclaim.py` зависит от
  `catalog` и `accounts` автоматически.
- **Статусов три: `new`, `approved`, `rejected`.** `in_review` не заводим:
  заявка простая, «взять в работу» не нужно, а лишнее состояние удлиняет
  проверки и даёт модератору ложное ощущение занятости.
- **Одна открытая заявка на пару «пользователь — человек»** закреплена частичным
  `UniqueConstraint(fields=["user", "person"], condition=Q(status="new"))`.
  После отклонения новую заявку подать можно: опечатку или изменившиеся
  обстоятельства человек исправит сам, а модератор снова увидит заявку в очереди.
- **Занятая карточка — это `person.is_claimed` или существующая связь
  `User.person`.** Правило живёт в `person_has_owner()` (`claims.py`), а не
  в шаблоне: `is_claimed` без связи (ручная правка в админке, битые данные)
  тоже считается занятостью, ошибка в сторону «не даём подать» исправляется
  модератором, обратная — утечкой прав.
- **Владелец в коде — `Person.owner_user`** (свойство модели): безопасное
  обратное `OneToOne`, возвращает `None`, если связи нет, пользователь
  неактивен или анонимизирован. `is_person_owner()` из шага 2 остаётся
  проверкой права и не дублирует это свойство.
- **Подача заявки — только на опубликованную карточку.** Черновик не виден
  посторонним, а подтверждение связи со скрытой карточкой обошло бы решение
  модератора: `claim_blocker()` отказывает, если человек не опубликован.
- **Подтверждение проверяет заявителя и карточку заново.** За время ожидания
  пользователь мог получить другую карточку, а карточку мог занять другой
  аккаунт. Проверка — `claim_blocker()` в `claims.py`, её вызывают и очередь
  (для подсказки), и сервис (для решения); второй копии правила нет.
- **Журнал пишется по заявке**, а не по человеку: решение — это решение по
  заявке (`claim_approved` / `claim_rejected`), а изменение `Person.is_claimed`
  уже попадает в историю `Person`. Это то же правило, что у `Report`.
- **Письмо заявителю обязательно** (по образцу письма заявителю жалобы): без
  него человек не узнает ни о подтверждении, ни о причине отказа. Ошибка почты
  не отменяет решение; задача повторяет отправку.
- **Очередь заявок общая для всех модераторов**: у `Person` нет вида спорта
  (инвариант № 1), фильтр области не применяется, плашки «Вам не назначены
  виды спорта» нет — она бы соврала.
- **Своя заявка исключается из списка и даёт 404 в действии** до проверки
  «ещё новая» — то же правило, что у людей и жалоб: иначе своя уже решённая
  заявка ответила бы «Уже обработано» и подсказала бы, что адрес существует.
- **Админка `PersonClaim` только для чтения**: добавление, изменение и удаление
  запрещены, решение идёт только через сервис; журнал и история дают аудит.
- **Дайджест получает секцию заявок** и собирает её из `pending_claims()` —
  той же выборки, что и страница: письмо и очередь не должны расходиться.
- **Слияние переносит заявки и связь.** Связь «это я» переносится на канон,
  если канон свободен; если у канона уже есть владелец, связь источника
  остаётся (редкий случай, разбирается вручную), заявки переносятся всегда.
- **Анонимизация закрывает открытые заявки** со статусом `rejected` и причиной
  «Аккаунт удалён», без записи в журнал `ModerationAction`: это не решение
  модератора. Подтверждённые и отклонённые заявки остаются историей.

---

## 3. Что уже есть и используется

- `User.person` — `OneToOneField` на `Person` (`related_name="user"`), связь
  назначается вручную в админке; `User.is_anonymized`, `User.is_moderator`,
  `User.can_moderate(obj)`; `User.moderated_sport_ids()`.
- `Person.is_claimed` — булев флаг «это я подтверждено», сейчас нигде не
  участвует в правах; `Person.public_name`, `is_full_name_public`,
  `is_published`; `Person._merge_relations()` — перенос фото, членств, имён
  и аватара при слиянии дубликатов.
- `apps/catalog/person_rules.py`: `is_person_owner()`, `can_edit_person()`,
  `can_contribute_person()`, `get_editable_person_or_404()`,
  `get_contributable_person_or_404()` — владелец уже входит в полную правку
  (шаг 2), отдельно настраивать права не нужно.
- `apps/catalog/views.py`: `person_detail()` — контекст прав, карьеры, метатегов;
  `person_update()` — единая страница правки; `get_visible_or_404()`.
- `templates/catalog/person_detail.html` — шапка `.person-header`, партиал
  действий `catalog/partials/person_actions.html`, блоки «Чего не хватает»,
  «Карьера», «Биография».
- `apps/moderation/models.py`: `Report`, `ModerationAction`,
  `ModerationActionType`; `apps/moderation/services.py`: `log_action()`,
  `_require_rights()`, `publish_object()`, `resolve_report()`,
  `reject_report()`, образец блокировки строки и `transaction.on_commit`.
- `apps/moderation/people.py` — образец очереди без вида спорта: `_pending_qs()`,
  `pending_people()`, `is_pending_person()`, `is_own_person()`, `PersonCard`,
  `people_page()`, исключение своих через `Q(created_by__isnull=True) | ~Q(...)`.
- `apps/moderation/views.py`: `people_list()` и `person_decide()` — образец
  представлений очереди и решения (`@post_action`, `select_for_update`,
  `PermissionDenied`, 404 для своего и чужого, «Уже обработано»).
- `templates/moderation/people.html`, `partials/person_card.html`,
  `partials/reject_form.html`, `apps/moderation/forms.py` (`QueueRejectForm`,
  `ModerationRejectForm` — причина обязательна и обрезается).
- `apps/moderation/emails.py` (`notify_reporter_decision()`,
  `send_user_email()`, `site_url()`, `notify_moderator_digest()`),
  `apps/moderation/tasks.py` (`_send_with_retries()`,
  `enqueue_report_decision_email()`), шаблоны писем в
  `templates/moderation/email/`.
- `apps/moderation/digest.py` — секции `new`, `overdue`, `reports`; шаблон
  `templates/moderation/email/digest_notification.txt`; ссылки в письме.
- `apps/core/auth.py`: `post_action(fallback)`, `safe_next(request, fallback)` —
  проверка `next` и возврат анонима на GET-адрес.
- `apps/accounts/services.py`: `anonymize_user()` — единственная точка стирания;
  `user.person = None` уже есть, `person.is_claimed` и заявки не трогаются.
- `templates/partials/navbar.html` — меню модератора: «Очередь», «Люди»,
  «Жалобы» (счётчиков нет намеренно).
- `templates/core/rules.html`, `templates/accounts/profile.html` (комментарий
  «кнопки «Это я» нет, заявка не реализована» устареет), `tests/test_profile.py`
  (`test_no_claim_button_while_claim_is_not_implemented`), `tests/test_rules_texts.py`.
- `apps/moderation/admin.py`: `ReportAdmin`, `ModerationActionAdmin` (образец
  админки только для чтения); `apps/catalog/admin.py` — `PersonAdmin`.
- `tests/factories.py` (`UserFactory`, `ModeratorFactory`, `PersonFactory`),
  `tests/conftest.py` (`user`, `other_user`, `moderator`),
  `tests/test_moderation_people.py`, `tests/test_report_email.py`,
  `tests/test_account_deletion.py`, `tests/test_moderation_digest.py`.

---

## 4. Модель доступа и сценарии

| Кто | Видит кнопку «Это я» | Подать заявку | Видит очередь | Решает заявку |
|---|---|---|---|---|
| Гость | нет | нет (POST → вход) | нет | нет |
| Вошедший без связи, карточка свободна | да | да | нет | нет |
| Вошедший, заявка на рассмотрении | нет, статус «на рассмотрении» | нет (повтор не создаётся) | нет | нет |
| Вошедший, заявка отклонена | да, с причиной | да (новая заявка) | нет | нет |
| Вошедший, уже связанный с карточкой | нет (метка владельца) | нет | нет | нет |
| Вошедший, карточка занята другим | нет | нет | нет | нет |
| Модератор | по тем же правилам, если у него нет связи | да | да (кроме своей) | да, кроме своей заявки |
| Администратор / суперадмин | по тем же правилам | да | да | да |

Правила:

- Право на решение проверяет сервис: `user.can_moderate(claim.person)`. У `Person`
  нет вида спорта, поэтому любой модератор проходит проверку; вызов всё равно
  нужен — он отсекает того, кто перестал быть модератором между открытием
  страницы и POST.
- Страница очереди закрыта ролью: не-модератор получает 403 (служебная страница,
  её адрес ничего не раскрывает). Чужая и несуществующая заявка в действии — 404
  (номер угадывается по порядку).
- Своя заявка: исключается из списка и даёт 404 в действии до проверки статуса.
- Заявитель без связи (`user.person_id is None`) — обязательное условие подачи:
  одна карточка на аккаунт (решение № 11).
- Анонимизированный пользователь заявку подать не может; его открытые заявки
  закрыты при анонимизации.

---

## 5. Шаги

### 1. [x] Модель `PersonClaim`, миграция, админка, фабрика

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/models.py`;
  - `apps/moderation/migrations/0004_personclaim.py` (сгенерировать `make migrations`);
  - `apps/moderation/admin.py`;
  - `tests/factories.py`;
  - `tests/test_person_claim.py` (новый);
  - `tests/test_admin.py`.
- Содержание:
  - `PersonClaimStatus(TextChoices)`: `NEW = "new"` («новая»),
    `APPROVED = "approved"` («подтверждена»),
    `REJECTED = "rejected"` («отклонена»);
  - `PersonClaim(TimeStampedModel)`:
    - `user` — FK на `settings.AUTH_USER_MODEL`, `null=True`, `blank=True`,
      `on_delete=SET_NULL`, `related_name="person_claims"` (как `Report.reporter`:
      строка аккаунта остаётся, а заявка переживает анонимизацию);
    - `person` — FK `"catalog.Person"`, `on_delete=CASCADE`,
      `related_name="claims"`;
    - `status` — `CharField(max_length=20, choices=PersonClaimStatus.choices,
      default=NEW, db_index=True)`;
    - `reason` — `TextField(blank=True)` (причина отклонения, её видит заявитель);
    - `decided_by` — FK на `settings.AUTH_USER_MODEL`, `null=True`, `blank=True`,
      `on_delete=SET_NULL`, `related_name="decided_person_claims"`;
    - `decided_at` — `DateTimeField(null=True, blank=True)`;
    - `history = HistoricalRecords()`;
    - `Meta`: `verbose_name`, `verbose_name_plural`, `ordering=["-created_at"]`,
      `constraints=[UniqueConstraint(fields=["user", "person"],
      condition=Q(status=PersonClaimStatus.NEW), name="unique_open_person_claim")]`,
      `indexes=[Index(fields=["status"]), Index(fields=["person", "status"])]`;
    - `__str__` — человек, статус, заявитель;
  - в `ModerationActionType` добавить
    `CLAIM_APPROVED = "claim_approved"` («заявка «это я» подтверждена») и
    `CLAIM_REJECTED = "claim_rejected"` («заявка «это я» отклонена»);
  - `PersonClaimAdmin(BaseHistoryAdmin)`: `list_display`, `list_filter` по статусу
    и датам, `search_fields` по человеку и заявителю, `autocomplete_fields`
    (`user`, `person`, `decided_by`), `readonly_fields` на все поля,
    `has_add_permission` / `has_change_permission` / `has_delete_permission` —
    `False`: решение идёт только через сервис;
  - `PersonClaimFactory` в `tests/factories.py`: `user=SubFactory(UserFactory)`,
    `person=SubFactory(PersonFactory, status=Status.PUBLISHED)`, `status=NEW`,
    `decided_by=None`, `decided_at=None`, `reason=""`;
  - тесты модели: значения по умолчанию, частичная уникальность (вторая открытая
    заявка той же пары — `IntegrityError`; после `rejected` новая создаётся),
    история пишется при смене статуса, `__str__`, админка не даёт добавить
    и изменить заявку.
- Критерий: `make migrations` не оставляет неприменённых изменений,
  `make test-fresh` зелёный, целевые тесты зелёные.

### 2. [x] Правила заявки: владелец, занятость, подача, состояние

- Навыки: `koda-coder`.
- Файлы:
  - `apps/catalog/models.py` (свойство `Person.owner_user`);
  - `apps/moderation/claims.py` (новый, по образцу `people.py`);
  - `tests/test_person_claim.py`.
- Содержание:
  - `Person.owner_user` — свойство: безопасно читает обратное `OneToOne`
    (`try/except ObjectDoesNotExist`), возвращает `None`, если связи нет,
    пользователь неактивен или анонимизирован; иначе — пользователя;
  - `apps/moderation/claims.py`:
    - модели через `apps.get_model`/`get_user_model` внутри функций (как
      `people.py`), чтобы `moderation` не тянул `catalog`/`accounts` на уровне
      модуля;
    - `person_has_owner(person)` — `person.is_claimed` или существующая связь
      `User.objects.filter(person=person).exists()`;
    - `open_claim_for(user, person)` — открытая заявка этой пары или `None`;
    - `latest_claim_for(user, person)` — последняя заявка пары (для состояния
      и причины отклонения);
    - `is_claimable(user, person)` — вошедший, не анонимизирован,
      `user.person_id is None`, `person.is_published`, не `person_has_owner`,
      нет открытой заявки;
    - `submit_claim(user, person)` — если не `is_claimable`, вернуть `None`;
      создать заявку; при гонке (`IntegrityError` частичного индекса) вернуть
      существующую открытую; вернуть созданную;
    - `claim_blocker(claim)` — готовая причина, по которой подтвердить нельзя
      (или `None`): заявитель отсутствует / неактивен / анонимизирован;
      у заявителя уже есть карточка; человек не опубликован; карточка занята
      другим аккаунтом (`person_has_owner` и `person.owner_user` не заявитель);
    - `claim_state_for(user, person)` → `ClaimState` (датакласс): `key`
      (`available` / `pending` / `rejected` / `none`), `message` (готовая
      подпись), `reason` (причина отклонения), `can_submit`, `action_url`;
      правила: гость → `none`; владелец → `none`; у пользователя другая
      карточка → `none`; последняя заявка `new` → `pending`; карточка занята
      → `none`; человек не опубликован → `none`; последняя заявка `rejected`
      → `rejected` с причиной и `can_submit=True`; иначе `available`;
    - `is_own_claim(claim, user)` — `claim.user_id == user.pk`, аноним — `False`;
    - `is_open_claim(claim)` — `claim.status == NEW`;
    - `open_claims()` — все `new`, старые сверху (`created_at`, `pk`),
      `select_related("person", "user")`;
    - `pending_claims(user)` — `open_claims()` без своих:
      `Q(user__isnull=True) | ~Q(user=user)` (заявки без заявителя не теряются);
    - `claim_applicant_label(claim)` — `display_name` или `email` (модераторская
      страница, `noindex`), при отсутствии заявителя — «заявитель неизвестен»;
  - тесты: `owner_user` (нет связи, активный, неактивный, анонимизированный);
    `person_has_owner`; `is_claimable` (каждое условие по отдельности);
    `submit_claim` (создание, повтор → `None`, занятая карточка, черновик,
    другая карточка у пользователя, анонимизированный, гонка `IntegrityError`);
    `claim_blocker` (каждый случай); `claim_state_for` (все ключи и порядок
    приоритетов); `open_claim_for` / `latest_claim_for`; `pending_claims`
    исключает свои и сохраняет заявки без заявителя.
- Критерий: unit-тесты зелёные; `claim_state_for` покрывает все состояния
  раздела 4.

### 3. [x] Письмо заявителю о решении

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/emails.py`;
  - `apps/moderation/tasks.py`;
  - `templates/moderation/email/claim_decision.txt` (новый);
  - `tests/test_claim_email.py` (новый);
  - `tests/test_report_email.py` (проверка, что обобщение не сломало жалобы).
- Содержание:
  - `notify_claim_decision(claim)`:
    - заявитель `None`, неактивен, анонимизирован или без email → вернуть 0;
    - тема: «Заявка «Это я» подтверждена: <имя>» / «Заявка «Это я» отклонена:
      <имя>» (имя — `person.public_name`, скрытая фамилия не попадает);
    - шаблон `moderation/email/claim_decision.txt`; контекст: `claim`,
      `person`, `approved` (bool), `reason`, `person_url`, `edit_url`
      (страница правки карточки — только при подтверждении), `contact_email`
      (`settings.SPORTMEMO_CONTACT_EMAIL`);
    - текст: при подтверждении — «Заявка подтверждена, теперь вы можете
      дополнять и править карточку» + ссылки; при отклонении — причина и
      контактный адрес;
    - ошибку не глотает (`send_user_email`): письмо — единственный канал,
      которым заявитель узнаёт решение;
  - задачи в `tasks.py`:
    - обобщить `_send_with_retries()` параметрами модели и подписи (жалобы
      и заявки используют одну реализацию; поведение жалоб не меняется);
    - `send_claim_decision_email_task` (bind, `max_retries=3`, бэкофф тот же);
    - `enqueue_claim_decision_email(claim)` — единственная точка постановки;
  - тесты: подтверждение (тема, ссылки, адресат), отклонение (причина в тексте),
    анонимизированный/неактивный заявитель — 0 писем, сбой почты не глотается
    в `notify_claim_decision` и повторяется задачей, `enqueue_*` ставит задачу,
    тесты писем жалоб зелёные.
- Критерий: целевые тесты зелёные.

### 4. [ ] Сервис решения и журнал

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/services.py`;
  - `tests/test_person_claim.py`.
- Содержание:
  - `approve_claim(claim, moderator) -> bool`:
    - `_require_rights(claim.person, moderator)` (область у `Person` не
      проверяется — инвариант № 1, но роль отсекается);
    - `claim.status != NEW` → `False`;
    - `claims.claim_blocker(claim)` не `None` → `False` (вторая линия защиты
      после проверки в очереди: гонка и подделанный POST);
    - в `transaction.atomic()`: `user.person = person`,
      `user.save(update_fields=["person"])`; `person.is_claimed = True`,
      `person.save(update_fields=["is_claimed", "updated_at"])`;
      `claim.status = APPROVED`, `decided_by = moderator`,
      `decided_at = timezone.now()`, `reason = ""`,
      `save(update_fields=[...])`;
    - `log_action(claim, moderator, ModerationActionType.CLAIM_APPROVED)`;
    - `transaction.on_commit(lambda: enqueue_claim_decision_email(claim))`;
    - вернуть `True`;
  - `reject_claim(claim, moderator, reason) -> bool`:
    - `_require_rights(claim.person, moderator)`;
    - пустая или пробельная причина → `ValueError` (как у `reject_object` /
      `reject_report`);
    - `claim.status != NEW` → `False`;
    - `status = REJECTED`, `decided_by`, `decided_at`, `reason`;
      `save(update_fields=[...])`;
    - `log_action(claim, moderator, CLAIM_REJECTED, reason)`;
    - `transaction.on_commit(...)` письмо;
    - вернуть `True`;
  - журнал пишется по заявке (`ContentType` `PersonClaim`), не по человеку:
    решение — это решение по заявке; изменение `Person.is_claimed` фиксирует
    история `Person`;
  - тесты: подтверждение ставит связь, флаг, статус, модератора и дату, пишет
    журнал и ставит письмо; отклонение требует причину, пишет статус и журнал
    с причиной; повторное решение → `False`; не-модератор →
    `PermissionDenied`; заявитель уже связан / анонимизирован / карточка
    занята / не опубликована → `False`, ничего не меняется; откат транзакции
    не оставляет письма (проверка `on_commit` на eager-режиме — по образцу
    тестов жалоб).
- Критерий: целевые тесты зелёные.

### 5. [ ] Страница человека: кнопка «Это я», состояние, метка владельца

- Навыки: `koda-coder`.
- Файлы:
  - `apps/core/auth.py`;
  - `apps/catalog/views.py`;
  - `apps/catalog/urls.py`;
  - `apps/moderation/claims.py` (`owner_label`);
  - `templates/catalog/person_detail.html`;
  - `templates/catalog/partials/person_claim.html` (новый);
  - `static/css/sportmemo.css`;
  - `tests/test_person_page.py`;
  - `tests/test_person_claim.py`.
- Содержание:
  - `safe_next()` / `post_action()`: разрешить `fallback` как callable —
    вызывать `fallback(request, *args, **kwargs)`; существующие вызовы
    со строкой не меняются. Нужно для POST-адреса с `slug`, чтобы аноним без
    `next` возвращался на страницу человека, а не на общий маршрут;
  - `person_detail()`: в контекст добавить:
    - `claim_state = claims.claim_state_for(request.user, person)`;
    - `owner_label = claims.owner_label(request.user, person)`: владельцу —
      «Это я — подтверждено модератором», остальным — «Карточку ведёт сам
      человек» только при `person.is_claimed and person.owner_user`, иначе
      пустая строка;
  - маршрут `people/<uslug:slug>/claim/` → `views.person_claim`,
    name `catalog:person_claim` (рядом с `edit/` и `contribute/`, после
    `person_detail`);
  - `person_claim(request, slug)`:
    - `@post_action(callable-fallback)` — аноним уходит на вход с `next`,
      равным странице человека; GET получает 405;
    - объект через `get_visible_or_404(Person, request=request, slug=slug)`
      (постороннему черновик — 404);
    - если `claims.open_claim_for(request.user, person)` уже есть —
      `messages.info` «Заявка уже на рассмотрении.»;
    - иначе `claims.submit_claim(request.user, person)`: создана —
      `messages.success` «Заявка отправлена. Модератор проверит её.»;
      не создана — `messages.error` «Эту карточку сейчас нельзя заявить.»;
    - редирект на `safe_next(request, person.get_absolute_url())`;
  - `templates/catalog/person_detail.html`:
    - в `.person-header__body` после заголовка — метка `owner_label`
      (`<p class="person-header__owner">`), если она не пуста;
    - подключить партиал `catalog/partials/person_claim.html` с `claim_state`
      (после `person_actions`, до «Чего не хватает»);
  - `person_claim.html`:
    - если `claim_state.can_submit` — одна POST-форма на
      `{% url 'catalog:person_claim' person.slug %}` с `{% csrf_token %}`,
      скрытым `next` (`request.get_full_path`) и кнопкой «Это я»; под кнопкой
      короткая подпись «Заявку проверит модератор»;
    - если есть `message` — показать текстом; при `rejected` — причина
      отклонения отдельной строкой и та же кнопка для повторной подачи;
    - вложенных форм нет, JavaScript не нужен;
  - `static/css/sportmemo.css`: минимальные стили `.person-header__owner`
    (плашка рядом с именем) и `.person-claim` (отступы), не ломая существующие
    `.person-header` и `.person-actions`;
  - тесты: гость не видит кнопки; вошедший без связи на свободной
    опубликованной карточке видит кнопку и POST создаёт заявку (редирект назад,
    сообщение); повторный POST не создаёт вторую; на карточке с владельцем
    кнопки нет; у пользователя с другой карточкой кнопки нет; при открытой
    заявке — «Заявка на рассмотрении» и нет кнопки; после отклонения — причина
    и кнопка; владелец видит «Это я — подтверждено модератором», остальные
    на карточке с владельцем — «Карточку ведёт сам человек»; POST на черновик
    посторонним — 404; аноним POST → редирект на вход с `next`; `next`
    проверяется от открытого редиректа; GET на адрес заявки → 405.
- Критерий: целевые тесты зелёные, `make lint` чист.

### 6. [ ] Очередь заявок для модераторов

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/claims.py` (`ClaimCard`, `build_card`, `claims_page`);
  - `apps/moderation/views.py`;
  - `apps/moderation/urls.py`;
  - `templates/moderation/claims.html` (новый);
  - `templates/moderation/partials/claim_card.html` (новый);
  - `templates/moderation/partials/reject_form.html`;
  - `templates/partials/navbar.html`;
  - `static/css/sportmemo.css`;
  - `tests/test_person_claim.py`.
- Содержание:
  - маршруты (список до маршрута решения):
    `moderation/claims/` → `claims_list`, name `moderation:claims`;
    `moderation/claims/<int:pk>/` → `claim_decide`,
    name `moderation:claim_decide`;
  - `claims.py`:
    - `ClaimCard` (датакласс с готовыми полями): `pk`, `name` (`public_name`),
      `last_name` (отдельной строкой, как в очереди людей: модератор решает,
      что открывает), `applicant`, `created_at`, `person_url` (только если
      человек жив и опубликован; иначе `None`), `edit_url` (страница правки
      человека), `blocker` (готовая причина или пустая строка);
    - `build_card(claim)`;
    - `claims_page(user, request)` — `pending_claims(user)` с предвыборкой,
      пагинация 12 (старые сверху), карточки;
  - `views.py`:
    - `claims_list`: `login_required`, `never_cache`, `require_GET`;
      не-модератор → `PermissionDenied`; контекст: `page_obj`, `cards`,
      `reject_form = QueueRejectForm()`, `meta` с `noindex, nofollow`,
      крошки «Главная → Заявки «это я»»;
    - `claim_decide`: `@post_action("moderation:claims")`, не-модератор →
      `PermissionDenied`; `next_url = safe_next(request, "moderation:claims")`;
      `transaction.atomic()` + `select_for_update()` на заявке; нет заявки →
      404; `not request.user.can_moderate(claim.person)` → 404;
      `claims.is_own_claim(claim, request.user)` → 404 **до** проверки
      статуса; `not claims.is_open_claim(claim)` → `messages.info`
      «Уже обработано» и редирект;
    - `action == "approve"`: `blocker = claims.claim_blocker(claim)`;
      если есть — `messages.error(blocker)` и редирект, статус не меняется;
      иначе `services.approve_claim(claim, request.user)`; успех — «Заявка
      подтверждена: карточка связана с аккаунтом.»;
    - `action == "reject"`: `QueueRejectForm`; невалидна — `messages.error`
      и редирект (заявка не тронута); иначе `services.reject_claim(claim,
      request.user, reason)`; успех — «Заявка отклонена, заявитель увидит
      причину.»;
    - неизвестное действие → 400; `decided` `False` → «Уже обработано»
      (или повторная проверка `claim_blocker` для честного текста гонки);
  - шаблоны:
    - `claims.html` по образцу `people.html`: заголовок «Заявки «это я»»,
      лид «Заявки на связь аккаунта с карточкой человека. Очередь общая:
      человек не привязан к виду спорта», пустое состояние «Заявок нет» /
      «Все заявки разобраны»; плашки про область нет;
    - `claim_card.html`: человек (`card.name`, `card.last_name` отдельной
      строкой), заявитель, дата, ссылки на карточку и правку (если есть);
      при `card.blocker` — предупреждение вместо кнопки «Подтвердить»;
      форма «Подтвердить» (POST `action=approve`), форма отклонения через
      `reject_form` с `reject_hint` «Напишите, почему карточка не может
      принадлежать этому аккаунту. Причину увидит заявитель.»;
    - `reject_form.html`: добавить необязательный параметр `reject_hint`;
      если передан — печатать его вместо текста про неполную подпись;
      существующие вызовы в очередях черновиков и людей не меняются;
  - `navbar.html`: в меню модератора добавить «Заявки «это я»» (иконка
    `bi-person-check`) рядом с «Люди»; обновить комментарий о порядке;
  - `sportmemo.css`: стили карточки заявки (переиспользовать `.person-card`
    и `.people-queue`, где достаточно; добавить `.claim-card__*` при
    необходимости);
  - тесты: список (только `new`, старые сверху, своя скрыта, заявка без
    заявителя видна, модератор без видов спорта видит всё), не-модератор 403,
    аноним → вход; approve (связь, флаг, статус, журнал, письмо, редирект
    назад, сообщение); reject без причины → ошибка и заявка не тронута; reject
    с причиной; своя заявка → 404; чужая/несуществующая → 404; не-новая →
    «Уже обработано»; blocker (карточка занята, заявитель уже связан) →
    сообщение и статус не меняется; GET на адрес решения → 405; `next`
    проверяется от открытого редиректа; в шаблоне одна форма подтверждения
    и `<details>` для отклонения.
- Критерий: целевые тесты зелёные.

### 7. [ ] Анонимизация и слияние дубликатов

- Навыки: `koda-coder`.
- Файлы:
  - `apps/accounts/services.py`;
  - `apps/catalog/models.py`;
  - `tests/test_account_deletion.py`;
  - `tests/test_person_claim.py` (или тесты слияния рядом с `test_photo_dedup.py`).
- Содержание:
  - `anonymize_user()`:
    - до обнуления запомнить связанного человека (`person = user.person`);
    - после сохранения пользователя: если `person` — `person.is_claimed = False`,
      `person.save(update_fields=["is_claimed", "updated_at"])`;
    - открытые заявки пользователя перевести в `REJECTED` с причиной
      «Аккаунт удалён», `decided_at = timezone.now()`, `decided_by = None`;
      сохранять через `save()`, чтобы история `PersonClaim` получила след;
      журнал `ModerationAction` не пишется — это не решение модератора;
      импорт `PersonClaim` внутри функции (как `EmailAddress`);
    - подтверждённые и отклонённые заявки остаются историей;
  - `Person._merge_relations(target)`:
    - `_merge_claims(target)`: перенести все `PersonClaim` источника к цели
      (импорт `apps.get_model("moderation.PersonClaim")` внутри метода);
      если у цели уже есть открытая заявка того же пользователя — удалить
      дубль-источник, иначе перенести заявку; закрытые заявки переносятся
      как есть;
    - `_merge_owner(target)`: если у источника есть `owner_user` и у цели
      нет владельца (`not target.is_claimed and target.owner_user is None`) —
      перенести связь `user.person = target`, поставить `target.is_claimed =
      True`; если цель занята — связь источника не трогаем (редкий случай,
      разбирается модератором вручную);
  - тесты: анонимизация снимает `user.person` (уже есть), `is_claimed`
    становится `False`, открытые заявки становятся `rejected` с причиной
    «Аккаунт удалён», журнал не пишется, подтверждённая заявка остаётся;
    слияние переносит заявки, переносит связь и флаг на канон, при занятом
    каноне связь источника остаётся, дубликат открытой заявки не ломает
    `UniqueConstraint`.
- Критерий: целевые тесты зелёные, слияние людей не падает на новых связях.

### 8. [ ] Дайджест модератора

- Навыки: `koda-coder`.
- Файлы:
  - `apps/moderation/digest.py`;
  - `apps/moderation/emails.py`;
  - `templates/moderation/email/digest_notification.txt`;
  - `tests/test_moderation_digest.py`.
- Содержание:
  - `Digest` получает поле `claims: DigestSection`; `sections` —
    `(new, overdue, claims, reports)` (порядок как в меню: очередь, люди
    в `new`/`overdue`, заявки, жалобы);
  - `_claim_section(user, moment)`: `claims.pending_claims(user)` (без своих
    заявок), старые сверху, `DIGEST_ITEM_LIMIT`; строки `DigestLine`:
    `kind="claim"`, `kind_label` «Заявка «это я»», `title` — `public_name`,
    `url` — абсолютный адрес `/moderation/claims/`, `author` —
    `claim_applicant_label(claim)`, `author_label` «заявитель», `created_at`,
    `age`; `total` — полное число;
  - `notify_moderator_digest()`: в контекст добавить `claims_url`
    (`site_url(reverse("moderation:claims"))`);
  - шаблон письма: строка «Заявки «это я»: {{ claims_url }}» рядом с очередью,
    людьми и жалобами;
  - тесты: пустой дайджест без заявок; заявка попадает в секцию; своя заявка
    не попадает; заявка без заявителя попадает; `subject` и `total` учитывают
    секцию; письмо содержит ссылку; существующие тесты секций обновить
    (`sections` теперь четыре).
- Критерий: целевые тесты зелёные.

### 9. [ ] Тексты, профиль, локализация, документация

- Навыки: `koda-coder`, `semver-checker` (проверить тип бампа перед финалом).
- Файлы:
  - `templates/core/rules.html`;
  - `templates/accounts/profile.html`;
  - `tests/test_rules_texts.py`;
  - `tests/test_profile.py`;
  - `locale/ru/LC_MESSAGES/django.po`;
  - `locale/en/LC_MESSAGES/django.po`;
  - `KODA.md`;
  - `AGENTS.md`;
  - `.koda/backlog.md`.
- Содержание:
  - `/rules/`: абзац про «Это я» — любой вошедший может открыть свою
    карточку и отправить заявку; заявку проверяет модератор; после
    подтверждения человек правит свою карточку (сведения, команды, варианты
    имени, биографию); открыть фамилию несовершеннолетнего может только
    модератор. Тест в `test_rules_texts.py`;
  - `profile.html`: убрать устаревший комментарий «заявка не реализована»;
    для несвязанного аккаунта добавить подсказку: «Если ваша карточка уже
    есть в архиве, откройте её и отправьте заявку «Это я» — модератор
    проверит её.»; `test_profile.py`: заменить тест
    `test_no_claim_button_while_claim_is_not_implemented` на проверку, что
    в профиле нет формы заявки, а текст подсказывает, где её подать;
  - `make i18n`; снять `fuzzy`-флаги, заполнить английский каталог вручную;
    проверить новые строки: «Это я», «Заявка на рассмотрении», «Заявка
    отклонена», «Заявку проверит модератор», «Карточку ведёт сам человек»,
    «Это я — подтверждено модератором», «Заявки «это я»», «Подтвердить»,
    «Заявка подтверждена: карточка связана с аккаунтом.», «Заявка отклонена,
    заявитель увидит причину.», «Уже обработано», тексты блокеров, письма,
    правила, профиль;
  - `KODA.md` и синхронно `AGENTS.md`:
    - «Структура»: в `apps/moderation` — `PersonClaim`, `claims.py`;
    - «Публичный интерфейс»: кнопка «Это я», состояния, метка владельца,
      очередь `/moderation/claims/` (noindex, Disallow уже покрывает
      `/moderation/`);
    - «Правила для кода»: модель, частичная уникальность, `person_has_owner`,
      `claim_state_for`, `claim_blocker`, сервис решения и журнал по заявке,
      права и своя заявка, письмо, анонимизация, слияние, дайджест;
    - «Текущее состояние»: шаг 3 закрыт, версия 0.57.0, число тестов после
      прогона;
  - `.koda/backlog.md`: `P2-7б` → «готово (шаг 3, 0.57.0)», убрать из списка
    отложенных, обновить примечание в разделе 2.8.
- Критерий: `make i18n` без fuzzy и пустых переводов; `KODA.md` и
  `AGENTS.md` синхронны; целевые тесты зелёные.

### 10. [ ] Финал

- Навыки: `semver-checker`.
- Файлы:
  - `pyproject.toml`;
  - `uv.lock`;
  - `.koda/plans/person-card-unified-3-claim.md`.
- Содержание:
  - `make lint && make test-fresh` (новая миграция!), затем `make test`;
  - `grep`-проверка фактических правок в целевых файлах;
  - bump **0.56.3 → 0.57.0 (minor)** по `semver-checker` (новая модель,
    миграция и возможности — minor), `uv lock`, строка
    `Bump version: 0.56.3 → 0.57.0 (minor)` в сообщении коммита;
  - сообщение коммита — на простом английском (заголовок не длиннее 72
    символов, тело объясняет «почему»);
  - все шаги плана отмечены `[x]`.
- Критерий: `make lint && make test-fresh && make test` зелёные, версия
  синхронизирована в `uv.lock`, дерево чистое.

---

## 6. Проверка

- `make lint && make test-fresh && make test` — зелёные.
- Гость на странице человека не видит кнопки «Это я»; POST анонима ведёт
  на вход с возвратом на страницу человека.
- Вошедший без связи на свободной опубликованной карточке видит кнопку,
  отправляет заявку и после редиректа видит «Заявка на рассмотрении»;
  повторный POST вторую заявку не создаёт.
- На карточке с владельцем кнопки нет; владелец видит метку «Это я —
  подтверждено модератором», остальные — «Карточку ведёт сам человек».
- На карточке пользователя с другой карточкой кнопки нет; заявка на черновик
  не создаётся (постороннему 404).
- После отклонения заявитель видит причину и может подать заявку снова.
- `/moderation/claims/` показывает открытые заявки без своих, старые сверху;
  не-модератор получает 403; своя заявка даёт 404 в действии.
- «Подтвердить» ставит `user.person`, `person.is_claimed = True`, пишет
  журнал `claim_approved` и ставит письмо заявителю; «Отклонить» требует
  причину, пишет `claim_rejected` и письмо с причиной.
- Занятая карточка или заявитель с другой карточкой: подтверждение не
  проходит, статус не меняется, модератор видит причину.
- Анонимизация: связь снята, `is_claimed = False`, открытые заявки закрыты
  с причиной «Аккаунт удалён», журнал модератора не пополнился.
- Слияние дубликатов: заявки и связь «это я» перенесены на канон.
- Дайджест содержит секцию заявок и ссылку на `/moderation/claims/`;
  своя заявка в дайджест не попадает.
- `/rules/` и профиль объясняют, как подать заявку; локализация без fuzzy;
  `KODA.md` и `AGENTS.md` синхронны.

---

## 7. Прогресс

| # | Шаг | Статус |
|---|---|---|
| 1 | Модель `PersonClaim`, миграция, админка, фабрика | [x] |
| 2 | Правила заявки: владелец, занятость, подача, состояние | [x] |
| 3 | Письмо заявителю о решении | [x] |
| 4 | Сервис решения и журнал | [ ] |
| 5 | Страница человека: кнопка, состояние, метка владельца | [ ] |
| 6 | Очередь заявок для модераторов | [ ] |
| 7 | Анонимизация и слияние дубликатов | [ ] |
| 8 | Дайджест модератора | [ ] |
| 9 | Тексты, профиль, локализация, документация | [ ] |
| 10 | Финал | [ ] |
