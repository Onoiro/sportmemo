"""Представления модерации: жалоба, очередь черновиков и разбор жалоб."""

import logging

from django.apps import apps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.comments.targets import resolve_target, target_key
from apps.core.auth import post_action, safe_next
from apps.core.models import Status
from apps.core.seo import page_meta
from apps.moderation import claims, people, queue, reports, services, users
from apps.moderation.emails import notify_moderators_new_report
from apps.moderation.forms import (
    QueueRejectForm,
    ReportForm,
    ReportResolutionForm,
)
from apps.moderation.models import PersonClaim, Report, ReportReason
from apps.moderation.tasks import enqueue_report_author_email

# Сутки: повторная жалоба того же пользователя на тот же объект с той же
# причиной считается случайным дублем. Анонимов не проверяем — их не за что
# зацепить, лимиты по IP отложены (P2-17).
DUPLICATE_WINDOW = timezone.timedelta(days=1)

logger = logging.getLogger(__name__)


def _safe_next(request, target_obj):
    """Куда вернуться после отправки.

    Адрес из формы проверяется: открытый редирект на чужой сайт —
    известная уязвимость фишинга. Небезопасный заменяется страницей объекта.
    """
    value = request.POST.get("next", "") or request.GET.get("next", "")
    if value and url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return value
    return target_obj.get_absolute_url()


def _reason_from_request(request):
    """Причина из адреса: неизвестное значение не ошибка, а «неверные данные».

    Опечатка в ссылке не должна давать 400 — то же правило, что у фильтров
    каталога. Пустой адрес ведёт в уточнение: это самый частый и безопасный
    вход, а нарушение человек выберет сам.
    """
    value = request.POST.get("reason") or request.GET.get("reason", "")
    if value in ReportReason.values:
        return value
    return ReportReason.WRONG_DATA


def _is_duplicate(user, target_obj, reason):
    """Жалоба того же пользователя на тот же объект с той же причиной."""
    if user is None or not user.is_authenticated:
        return False
    return Report.objects.filter(
        reporter=user,
        content_type=ContentType.objects.get_for_model(target_obj),
        object_id=target_obj.pk,
        reason=reason,
        created_at__gte=timezone.now() - DUPLICATE_WINDOW,
    ).exists()


@require_http_methods(["GET", "POST"])
def report_add(request):
    """Страница жалобы: доступна анонимно.

    Отдельная страница, а не модальное окно: работает без JavaScript,
    и ссылку можно переслать. После отправки — благодарность и возврат
    на страницу объекта.
    """
    target_obj = resolve_target(
        request.POST.get("target") or request.GET.get("target", ""),
        request.POST.get("object_id") or request.GET.get("object_id"),
        request,
    )
    next_url = _safe_next(request, target_obj)

    reason_value = _reason_from_request(request)
    # Подпись цели: у человека это `public_name`, а не `display_name`.
    # Страница открыта анонимно, и полная фамилия несовершеннолетнего
    # не должна попасть в разметку ни при какой видимости имени
    # (инвариант № 8) — правило живёт здесь, а не в шаблоне.
    target_label = getattr(target_obj, "public_name", None) or str(target_obj)
    # Группа причины меняет только тексты страницы: что записать и кому
    # отправить, решает причина в форме, а не адрес.
    is_correction = reason_value in (
        ReportReason.WRONG_DATA,
        ReportReason.WRONG_PERSON,
    )
    page_title = _("Уточнить сведения") if is_correction else _("Сообщить о нарушении")

    if request.method == "POST":
        form = ReportForm(request.POST)
        if form.is_valid():
            if form.is_bot():
                # Приманка заполнена: отвечаем как обычно, но ничего
                # не записываем — иначе бот узнает, что его раскусили.
                messages.success(request, _("Спасибо! Модератор проверит."))
                return redirect(next_url)

            reason = form.cleaned_data["reason"]
            if _is_duplicate(request.user, target_obj, reason):
                messages.info(request, _("Жалоба на этот объект уже отправлена."))
                return redirect(next_url)

            report = Report.objects.create(
                reporter=request.user if request.user.is_authenticated else None,
                content_type=ContentType.objects.get_for_model(target_obj),
                object_id=target_obj.pk,
                # Денормализация: жалоба связана generic-FK, и по области
                # модератора её иначе не отфильтровать.
                sport=getattr(target_obj, "sport", None),
                reason=reason,
                comment=form.cleaned_data["comment"],
            )
            if reports.is_author_addressed(report):
                # Уточнение — обращение к автору: он правит знакомую форму
                # за минуту, а модератор на таком замечании только тратит
                # время. Письмо ставится фоном; ошибку почты или брокера
                # глотаем, как письмо модераторам: жалоба уже записана,
                # а через неделю её всё равно увидит модератор.
                try:
                    enqueue_report_author_email(report)
                except Exception:  # noqa: BLE001 — жалоба уже записана
                    logger.exception(
                        "Письмо автору по жалобе #%s не отправлено", report.pk
                    )
                messages.success(request, _("Спасибо! Уточнение отправлено автору."))
            else:
                notify_moderators_new_report(report, request=request)
                messages.success(request, _("Спасибо! Модератор проверит."))
            # Анониму ответить некуда: письмо о решении уходит на адрес
            # аккаунта, а его нет. Адрес подсказываем сразу, пока человек
            # ещё на сайте, — иначе решение останется ему неизвестным.
            if report.reporter is None:
                messages.info(
                    request,
                    _(
                        "Если жалоба о приватности или правах, ответить вам "
                        "мы сможем только по адресу %(email)s."
                    )
                    % {"email": settings.SPORTMEMO_CONTACT_EMAIL},
                )
            return redirect(next_url)
    else:
        form = ReportForm(
            initial={
                "target": target_key(target_obj),
                "object_id": target_obj.pk,
                "reason": reason_value,
                "next": request.GET.get("next", ""),
            }
        )

    context = {
        "form": form,
        "target_obj": target_obj,
        "target_label": target_label,
        "target_key": target_key(target_obj),
        "next_url": next_url,
        "is_correction": is_correction,
        "page_title": page_title,
        # Адрес обращения берётся из настройки, а не пишется в шаблоне:
        # в 5.5 тот же адрес станет контактом оператора ПДн.
        "contact_email": settings.SPORTMEMO_CONTACT_EMAIL,
        "meta": page_meta(
            request,
            title=page_title,
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": target_obj.get_absolute_url(), "label": target_label},
            {"label": page_title},
        ],
    }
    return render(request, "moderation/report_form.html", context)


@login_required
@never_cache
@require_GET
def queue_list(request):
    """Очередь черновиков: старые первыми, порция 12.

    Страница для телефона: у модераторов проекта часто нет компьютера,
    а админка на маленьком экране неудобна и опасна.

    Не кэшируется: статус меняет другой модератор, и копия из кэша показала
    бы уже разобранный черновик — то же обоснование, что у `/photos/mine/`.
    """
    # Служебная страница, а не объект архива: её адрес ничего не раскрывает,
    # поэтому 403 честнее 404 — человеку видно, почему его не пускают.
    if not request.user.is_moderator:
        raise PermissionDenied

    sport_ids = request.user.moderated_sport_ids()
    # Пустая область — не «всё разобрано»: без плашки человек решил бы,
    # что работы нет, и не пошёл бы к администратору.
    scope_missing = sport_ids == []
    page_obj, cards = (
        (None, []) if scope_missing else queue.queue_page(request.user, request)
    )

    context = {
        "page_obj": page_obj,
        "cards": cards,
        "scope_missing": scope_missing,
        # Одна форма на страницу: карточки берут из неё подпись и виджет,
        # а `id` поля собирают сами с номером объекта.
        "reject_form": QueueRejectForm(),
        "meta": page_meta(
            request,
            title=_("Очередь черновиков"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Очередь черновиков")},
        ],
    }
    return render(request, "moderation/queue.html", context)


def _queue_next(request):
    """Куда вернуться после решения.

    Адрес приходит скрытым полем из карточки — очередь с `?page=N`.
    Небезопасный или пустой заменяется первой страницей очереди:
    открытый редирект на чужой сайт известен как приём фишинга.
    """
    value = request.POST.get("next", "")
    if value and url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return value
    return reverse("moderation:queue")


def _queue_denied():
    """404 на всё, чего этому человеку не существует.

    Чужой черновик, свой черновик и несуществующий номер отвечают
    одинаково: иначе по коду ответа можно перебрать номера и узнать,
    что лежит в архиве (то же правило, что `can_edit`).
    """
    raise Http404("Объект не найден")


@post_action("moderation:queue")
def queue_decide(request, kind, pk):
    """Решение по черновику: опубликовать или отклонить с причиной.

    Только POST: решение меняет чужие данные, и ссылка-«одобрить»
    в адресной строке открывалась бы превью браузера и роботом.

    Аноним возвращается на очередь, а не на этот адрес: после входа браузер
    открыл бы его GET-ом и получил 405 — человек застрял бы в петле входа.

    Объект ищется в `objects`, а не в `public` и не в очереди: удалённый
    или уже решённый объект должен получить понятный ответ, а не 404.

    `PermissionDenied` из сервиса отдельно не ловим: Django отвечает
    на него 403, а `transaction.atomic()` откатывает уже начатую запись.
    """
    if not request.user.is_moderator:
        raise PermissionDenied

    # Неизвестный ключ из адреса даёт 404 внутри `get_queue_model`, поэтому
    # обращение к реестру ниже безопасно.
    model = queue.get_queue_model(kind)
    spec = queue.QUEUE_MODELS[kind]
    next_url = _queue_next(request)

    # Блокировка строки: два модератора могут открыть очередь одновременно.
    # Без неё оба прошли бы проверку «ещё черновик» и второй отменил бы
    # решение первого — в журнале остались бы два разных решения.
    with transaction.atomic():
        obj = model.objects.select_for_update().filter(pk=pk).first()
        if obj is None:
            _queue_denied()
        if not request.user.can_moderate(obj):
            _queue_denied()
        # Свой черновик решает другой человек. Проверка стоит до
        # `is_pending`: иначе своё уже опубликованное ответило бы
        # «Уже обработано» и подсказало, что адрес существует.
        if queue.is_own(obj, spec, request.user):
            _queue_denied()

        # «Всё ещё черновик» проверяет представление, а не сервис:
        # `reject_object` на опубликованном вернул бы `True` и снова
        # отклонил — второй модератор отменил бы первого.
        if not queue.is_pending(obj):
            messages.info(request, _("Уже обработано"))
            return redirect(next_url)

        action = request.POST.get("action")
        if action == "publish":
            decided = services.publish_object(obj, request.user)
            success = _("%(kind)s: опубликовано.") % {"kind": spec.label}
            # Людей публикуем только после удачного решения по снимку:
            # побочного эффекта у неудавшегося решения быть не должно.
            # Только для фото: `publish_people_for_photo` ищет связи
            # по номеру снимка, и у команды с тем же номером он взял бы
            # людей чужого фото.
            if decided and spec.key == "photo" and request.POST.get("publish_people"):
                published, skipped = people.publish_people_for_photo(obj, request.user)
                if published:
                    success += " " + _("Людей опубликовано: %(count)s.") % {
                        "count": published
                    }
                if skipped:
                    messages.info(
                        request,
                        _("Своих людей публикует другой модератор: %(count)s.")
                        % {"count": skipped},
                    )
        elif action == "reject":
            form = QueueRejectForm(request.POST)
            if not form.is_valid():
                messages.error(request, form.errors["reason"][0])
                return redirect(next_url)
            decided = services.reject_object(
                obj, request.user, form.cleaned_data["reason"]
            )
            success = _("%(kind)s: отклонено, автор увидит причину.") % {
                "kind": spec.label
            }
        else:
            return HttpResponseBadRequest(_("Неизвестное действие"))

    # Сверхузкая гонка: оба модератора прошли проверку, а решение принял
    # первый. Молчание выглядело бы как успех, поэтому отвечаем честно.
    if not decided:
        messages.info(request, _("Уже обработано"))
    else:
        messages.success(request, success)
    return redirect(next_url)


@login_required
@never_cache
@require_GET
def people_list(request):
    """Черновики людей: очередь общая для всех модераторов.

    Отдельная страница, а не карточка в общей очереди: у `Person` нет вида
    спорта, и фильтр `sport_id__in` падал бы на нём `FieldError`. Плашки
    про пустую область здесь нет — она бы соврала: человек не привязан
    к виду спорта (инвариант № 1).

    Не кэшируется: человека может опубликовать другой модератор, и копия
    из кэша показала бы уже разобранный черновик.
    """
    # Служебная страница, а не объект архива: её адрес ничего не раскрывает,
    # поэтому 403 честнее 404 — человеку видно, почему его не пускают.
    if not request.user.is_moderator:
        raise PermissionDenied

    page_obj, cards = people.people_page(request.user, request)

    context = {
        "page_obj": page_obj,
        "cards": cards,
        # Одна форма на страницу: карточки берут из неё подпись и виджет,
        # а `id` поля собирают сами с номером человека.
        "reject_form": QueueRejectForm(),
        "meta": page_meta(
            request,
            title=_("Люди"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Люди")},
        ],
    }
    return render(request, "moderation/people.html", context)


def _people_denied():
    """404 на всё, чего этому человеку не существует.

    Свой человек, удалённый и несуществующий номер отвечают одинаково:
    иначе по коду ответа можно перебрать номера и узнать, что лежит
    в архиве (то же правило, что `queue_decide`).
    """
    raise Http404("Объект не найден")


@post_action("moderation:people")
def person_decide(request, pk):
    """Решение по человеку: опубликовать или отклонить с причиной.

    Только POST: решение меняет чужие данные, а ссылка-«одобрить»
    в адресной строке открывалась бы превью браузера и роботом.

    Аноним возвращается в очередь людей, а не на этот адрес: после входа
    браузер открыл бы его GET-ом и получил 405 — человек застрял бы
    в петле входа.

    Объект ищется в `objects`, а не в `public`: удалённый человек должен
    получить понятный ответ, а решение по удалённому сервис всё равно
    отклонит.

    `PermissionDenied` из сервиса отдельно не ловим: Django отвечает
    на него 403, а `transaction.atomic()` откатывает уже начатую запись.
    """
    if not request.user.is_moderator:
        raise PermissionDenied

    # Общая проверка возврата: своя копия правила рядом с `safe_next`
    # разошлась бы с ней при первой же правке.
    next_url = safe_next(request, "moderation:people")
    person_model = apps.get_model("catalog.Person")

    # Блокировка строки: два модератора могут открыть очередь одновременно.
    # Без неё оба прошли бы проверку «ещё черновик» и второй отменил бы
    # решение первого.
    with transaction.atomic():
        person = person_model.objects.select_for_update().filter(pk=pk).first()
        if person is None:
            _people_denied()
        # У человека нет вида спорта, и `can_moderate` отвечает «можно»
        # любому модератору. Вызов всё равно нужен: он же отсекает того,
        # кто перестал быть модератором между открытием страницы и POST.
        if not request.user.can_moderate(person):
            _people_denied()
        # Своего человека решает другой человек. Проверка стоит до
        # «ещё черновик»: иначе своё уже опубликованное ответило бы
        # «Уже обработано» и подсказало, что адрес существует.
        if people.is_own_person(person, request.user):
            _people_denied()

        # «Всё ещё черновик» проверяет представление, а не сервис:
        # `reject_object` на опубликованном вернул бы `True` и снова
        # отклонил — второй модератор отменил бы первого.
        if not people.is_pending_person(person):
            messages.info(request, _("Уже обработано"))
            return redirect(next_url)

        action = request.POST.get("action")
        # Видимость выбирается в карточке при публикации: новый человек
        # от вкладчика приходит с «только имя», и открыть фамилию может
        # только модератор. Пустое значение — «оставить как есть».
        visibility = request.POST.get("name_visibility", "")
        if visibility and visibility not in people.VISIBILITY_OPTIONS:
            return HttpResponseBadRequest(_("Неизвестная видимость имени"))

        if action == "publish":
            decided = services.publish_object(person, request.user)
            if decided and visibility:
                # Видимость меняется только вместе с состоявшимся решением:
                # при гонке второй модератор не должен переписать выбор
                # первого, уже опубликовавшего человека.
                people.set_visibility(person, visibility)
            success = _("Человек опубликован.")
        elif action == "reject":
            form = QueueRejectForm(request.POST)
            if not form.is_valid():
                messages.error(request, form.errors["reason"][0])
                return redirect(next_url)
            decided = services.reject_object(
                person, request.user, form.cleaned_data["reason"]
            )
            success = _("Человек отклонён, автор увидит причину.")
        else:
            return HttpResponseBadRequest(_("Неизвестное действие"))

    # Сверхузкая гонка: оба модератора прошли проверку, а решение принял
    # первый. Молчание выглядело бы как успех, поэтому отвечаем честно.
    if not decided:
        messages.info(request, _("Уже обработано"))
    else:
        messages.success(request, success)
    return redirect(next_url)


@login_required
@never_cache
@require_GET
def claims_list(request):
    """Заявки «это я»: очередь общая для всех модераторов.

    Отдельная страница по образцу людей: у `Person` нет вида спорта,
    поэтому фильтр области не применяется, а плашки про пустую область
    здесь нет — она бы соврала (инвариант № 1).

    Не кэшируется: заявку может разобрать другой модератор, и копия
    из кэша показала бы уже решённую.
    """
    # Служебная страница, а не объект архива: её адрес ничего не раскрывает,
    # поэтому 403 честнее 404 — человеку видно, почему его не пускают.
    if not request.user.is_moderator:
        raise PermissionDenied

    page_obj, cards = claims.claims_page(request.user, request)

    context = {
        "page_obj": page_obj,
        "cards": cards,
        # Одна форма на страницу: карточки берут из неё подпись и виджет,
        # а `id` поля собирают сами с номером заявки.
        "reject_form": QueueRejectForm(),
        "meta": page_meta(
            request,
            title=_("Заявки «это я»"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Заявки «это я»")},
        ],
    }
    return render(request, "moderation/claims.html", context)


def _claim_denied():
    """404 на всё, чего этому человеку не существует.

    Своя заявка и несуществующий номер отвечают одинаково: иначе по коду
    ответа можно перебрать номера и узнать, кто и на какую карточку
    подавал заявку (то же правило, что `person_decide`).
    """
    raise Http404("Объект не найден")


@post_action("moderation:claims")
def claim_decide(request, pk):
    """Решение по заявке «это я»: подтвердить или отклонить с причиной.

    Только POST: решение меняет права на карточку, а ссылка-«подтвердить»
    в адресной строке открывалась бы превью браузера и роботом.

    Аноним возвращается в очередь заявок, а не на этот адрес: после входа
    браузер открыл бы его GET-ом и получил 405 — та же петля, что в очереди
    людей.

    `PermissionDenied` из сервиса отдельно не ловим: Django отвечает на него
    403, а `transaction.atomic()` откатывает уже начатую запись.
    """
    if not request.user.is_moderator:
        raise PermissionDenied

    next_url = safe_next(request, "moderation:claims")

    # Блокировка строки: два модератора могут открыть очередь одновременно.
    # Без неё оба прошли бы проверку «ещё новая» и второй отменил бы
    # решение первого.
    with transaction.atomic():
        claim = PersonClaim.objects.select_for_update().filter(pk=pk).first()
        if claim is None:
            _claim_denied()
        # У человека нет вида спорта, и `can_moderate` отвечает «можно»
        # любому модератору. Вызов всё равно нужен: он же отсекает того,
        # кто перестал быть модератором между открытием страницы и POST.
        if not request.user.can_moderate(claim.person):
            _claim_denied()
        # Свою заявку решает другой человек. Проверка стоит до «ещё новая»:
        # иначе своя уже решённая ответила бы «Уже обработано» и подсказала
        # бы, что адрес существует.
        if claims.is_own_claim(claim, request.user):
            _claim_denied()

        # «Всё ещё новая» проверяет представление, а не сервис: сервис
        # на решённой вернул бы `False`, и модератор увидел бы общую фразу
        # вместо понятного «Уже обработано».
        if not claims.is_open_claim(claim):
            messages.info(request, _("Уже обработано"))
            return redirect(next_url)

        action = request.POST.get("action")
        if action == "approve":
            # Блокировка объясняется до вызова сервиса: модератору нужна
            # причина, а не просто отказ. Сервис повторит проверку сам —
            # на случай гонки и подделанного POST.
            blocker = claims.claim_blocker(claim)
            if blocker:
                messages.error(request, blocker)
                return redirect(next_url)
            # Признак запоминается до вызова сервиса: после публикации
            # карточка уже не черновик, а сообщение должно сказать правду.
            was_draft = claim.person.status == Status.DRAFT
            decided = services.approve_claim(claim, request.user)
            if was_draft:
                success = _(
                    "Заявка подтверждена: карточка опубликована и связана с аккаунтом."
                )
            else:
                success = _("Заявка подтверждена: карточка связана с аккаунтом.")
        elif action == "reject":
            form = QueueRejectForm(request.POST)
            if not form.is_valid():
                messages.error(request, form.errors["reason"][0])
                return redirect(next_url)
            decided = services.reject_claim(
                claim, request.user, form.cleaned_data["reason"]
            )
            success = _("Заявка отклонена, заявитель увидит причину.")
        else:
            return HttpResponseBadRequest(_("Неизвестное действие"))

    # Сверхузкая гонка: оба модератора прошли проверку, а решение принял
    # первый. Молчание выглядело бы как успех, поэтому отвечаем честно.
    if not decided:
        messages.info(request, _("Уже обработано"))
    else:
        messages.success(request, success)
    return redirect(next_url)


@login_required
@never_cache
@require_GET
def moderation_user_detail(request, pk):
    """Служебная страница аккаунта для модератора.

    Закрыта ролью, а не областью: у пользователя нет вида спорта.
    Её адрес ничего не раскрывает про архив, поэтому не-модератору —
    403, а несуществующему номеру — 404. Кроме чтения, страница меняет
    статус доверенного автора (`user_trust` → `set_trusted()`); заявки
    решаются прежними сервисами.
    """
    if not request.user.is_moderator:
        raise PermissionDenied

    user_model = get_user_model()
    user_obj = user_model.objects.select_related("person").filter(pk=pk).first()
    if user_obj is None:
        raise Http404("Пользователь не найден")

    card = users.account_card(user_obj, request.user)
    name = card.summary.display_name

    context = {
        "account": user_obj,
        "card": card,
        "can_change_trust": users.can_change_trust(request.user, user_obj),
        "meta": page_meta(
            request,
            title=name,
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("moderation:claims"), "label": _("Заявки «это я»")},
            {"label": name},
        ],
    }
    return render(request, "moderation/user_detail.html", context)


def _user_detail_next(request, pk):
    """Адрес возврата — страница аккаунта, другой GET-страницы нет."""
    return reverse("moderation:user_detail", args=[pk])


@post_action(_user_detail_next)
def user_trust(request, pk):
    """Выдать или снять статус доверенного автора на странице аккаунта.

    Только POST и явное целевое значение `trusted`: переключатель при
    двойном нажатии вернул бы флаг обратно, а ссылка в адресной строке
    открывалась бы превью браузера и роботом.
    """
    if not request.user.is_moderator:
        raise PermissionDenied

    next_url = safe_next(request, _user_detail_next, pk)
    user_obj = get_user_model().objects.filter(pk=pk).first()
    # Анонимизированный аккаунт не трогаем: восстановление доверия
    # удалённому человеку возвращало бы автопубликацию без его ведома.
    if user_obj is None or user_obj.is_anonymized:
        raise Http404("Пользователь не найден")
    # Право одно на всё: сервис проверит его ещё раз, а здесь отказ
    # остаётся 403, а не общей ошибкой сервиса.
    if not users.can_change_trust(request.user, user_obj):
        raise PermissionDenied

    raw = request.POST.get("trusted")
    if raw not in ("0", "1"):
        return HttpResponseBadRequest(_("Неизвестное действие"))

    if users.set_trusted(user_obj, request.user, raw == "1"):
        messages.success(
            request,
            _("Статус доверенного автора выдан.")
            if raw == "1"
            else _("Статус доверенного автора снят."),
        )
    else:
        messages.info(request, _("Статус уже такой"))
    return redirect(next_url)


@login_required
@never_cache
@require_GET
def reports_list(request):
    """Открытые жалобы области модератора: свежие сверху, порция 20.

    Разбор жалоб на телефоне важнее разбора черновиков: жалоба о нарушении
    прав или приватности не должна ждать, пока модератор доберётся
    до компьютера.

    Не кэшируется: жалобу может разобрать другой модератор, и копия
    из кэша показала бы уже решённую.
    """
    # Служебная страница, а не объект архива: 403 честнее 404, как в очереди.
    if not request.user.is_moderator:
        raise PermissionDenied

    # Просроченные уточнения отдаются модератору при открытии списка:
    # Celery beat в проекте нет, а страницу разбора и так открывают ради
    # работы. Команда `reports_escalate` нужна, когда её никто не открывает.
    reports.escalate_overdue_reports()

    # Пустая область не значит «жалоб нет»: жалобы без вида спорта видны
    # всем, поэтому список строится всегда, а плашка объясняет остальное.
    scope_missing = request.user.moderated_sport_ids() == []
    page_obj, cards = reports.reports_page(request.user, request)

    context = {
        "page_obj": page_obj,
        "cards": cards,
        "scope_missing": scope_missing,
        # Одна форма на страницу: карточки берут из неё подпись и виджет,
        # а `id` поля собирают сами с номером жалобы.
        "resolution_form": ReportResolutionForm(),
        "meta": page_meta(
            request,
            title=_("Жалобы"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Жалобы")},
        ],
    }
    return render(request, "moderation/report_list.html", context)


def _reports_next(request):
    """Куда вернуться после решения по жалобе.

    Адрес приходит скрытым полем из карточки — список с `?page=N`.
    Небезопасный или пустой заменяется первой страницей списка: открытый
    редирект на чужой сайт известен как приём фишинга.
    """
    value = request.POST.get("next", "")
    if value and url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return value
    return reverse("moderation:reports")


def _report_denied():
    """404 на всё, чего этому человеку не существует.

    Чужая область, своя жалоба и несуществующий номер отвечают одинаково:
    иначе по коду ответа можно перебрать номера и узнать, о чём жалуются
    в чужом виде спорта (то же правило, что `queue_decide`).
    """
    raise Http404("Объект не найден")


@post_action("moderation:reports")
def report_decide(request, pk):
    """Решение по жалобе: взять в работу, решить или отклонить.

    Один адрес с полем `action`, а не три маршрута: решение по жалобе —
    одно событие с тремя исходами, и три адреса трижды повторяли бы поиск
    объекта, проверку области и проверку «ещё открыта».

    Только POST: решение меняет чужие данные, а ссылка-«решить» в адресной
    строке открывалась бы превью браузера и роботом.

    Аноним возвращается на список жалоб, а не на этот адрес: после входа
    браузер открыл бы его GET-ом и получил 405 — та же петля, что в очереди.

    `PermissionDenied` из сервиса отдельно не ловим: Django отвечает на него
    403, а `transaction.atomic()` откатывает уже начатую запись.
    """
    if not request.user.is_moderator:
        raise PermissionDenied

    next_url = _reports_next(request)

    # Блокировка строки: два модератора могут разбирать одну жалобу
    # одновременно. Без неё оба прошли бы проверку «ещё открыта», и второй
    # переписал бы решение первого — в журнале остались бы два решения.
    with transaction.atomic():
        # `select_related("sport")` здесь нельзя: вид спорта у жалобы может
        # быть пустым, а PostgreSQL отказывает в `FOR UPDATE` на внешней
        # стороне outer join. Право читает `sport_id`, и подгрузка строки
        # вида спорта всё равно не нужна.
        report = Report.objects.select_for_update().filter(pk=pk).first()
        if report is None:
            _report_denied()
        if not request.user.can_moderate(report):
            _report_denied()
        # Свою жалобу разбирает другой человек. Проверка стоит до `is_open`:
        # иначе своя уже решённая ответила бы «Уже обработано» и подсказала
        # бы, что адрес существует.
        if reports.is_own_report(report, request.user):
            _report_denied()

        # «Ещё открыта» проверяет представление, а не сервис: `take_report`
        # на решённой вернул бы жалобу в работу и отменил решение первого
        # модератора.
        if not reports.is_open(report):
            messages.info(request, _("Уже обработано"))
            return redirect(next_url)

        action = request.POST.get("action")
        if action == "take":
            decided = services.take_report(report, request.user)
            success = _("Жалоба взята в работу")
            stale = _("Жалоба уже в работе")
        elif action in ("resolve", "reject"):
            form = ReportResolutionForm(request.POST)
            if not form.is_valid():
                messages.error(request, form.errors["resolution"][0])
                return redirect(next_url)
            resolution = form.cleaned_data["resolution"]
            if action == "resolve":
                decided = services.resolve_report(report, request.user, resolution)
                success = _("Жалоба решена")
            else:
                decided = services.reject_report(report, request.user, resolution)
                success = _("Жалоба отклонена")
            stale = _("Уже обработано")
        else:
            return HttpResponseBadRequest(_("Неизвестное действие"))

    # Сверхузкая гонка: оба модератора прошли проверку, а решение принял
    # первый. Молчание выглядело бы как успех, поэтому отвечаем честно.
    if not decided:
        messages.info(request, stale)
    else:
        messages.success(request, success)
    return redirect(next_url)
