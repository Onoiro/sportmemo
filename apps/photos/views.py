"""Представления фотографий: загрузка, правка данных, кабинет, страница."""

from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.db.models import F
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.catalog.models import Event, Team
from apps.catalog.person_forms import PersonCreateForm
from apps.catalog.person_rules import can_set_avatar, can_view_person
from apps.comments.models import Comment
from apps.comments.services import comments_context
from apps.core.auth import post_action, safe_next
from apps.core.models import Status
from apps.core.schema import compact, photo_schema
from apps.core.seo import page_meta
from apps.core.shortcuts import (
    PHOTO_ORDERING,
    PHOTO_PAGE_SIZE,
    RedirectToCanonical,
    default_sport,
    get_visible_or_404,
    paginate,
)
from apps.moderation import claims
from apps.moderation import users as moderation_users
from apps.moderation.reports import resolve_author_reports
from apps.moderation.services import initial_status_for
from apps.photos import cabinet, contributions, people, services, share, teams
from apps.photos.completeness import missing_items
from apps.photos.exif import taken_year
from apps.photos.forms import (
    PhotoContributeForm,
    PhotoDetailsForm,
    PhotoFileForm,
    PhotoPersonEditForm,
    PhotoPersonForm,
    PhotoTeamForm,
)
from apps.photos.identify import identify_filters
from apps.photos.models import (
    Photo,
    PhotoPerson,
    PhotoPersonRole,
    PhotoTeam,
    ProcessingStatus,
)
from apps.photos.source import source_display
from apps.photos.tasks import enqueue_photo_processing


def _create_photo(form, user, sport):
    """Собрать фото из формы файла и поставить обработку в очередь.

    Форма — не `ModelForm`: статус и автора нельзя брать из POST. Данные
    о снимке заполняются следующим шагом: файл не переживает переход,
    а метаданные переживают.

    Задача ставится сразу после сохранения: пока воркер считает `display`,
    человек заполняет данные, и ожидание не складывается из двух шагов.
    """
    data = form.cleaned_data
    upload = data["original"]
    photo = Photo(
        sport=sport,
        original=upload,
        status=initial_status_for(user),
        uploaded_by=user,
        # Имя без пути: браузер присылает его как `C:\...\photo.jpg`,
        # а поле хранится для поиска в админке.
        original_filename=Path(upload.name).name[:255],
        exif=data.get("exif", {}),
        # Инструкция обработки, а не новый файл: оригинал остаётся целым
        # (инвариант № 4). Пустой словарь — «без кропа», обычный путь.
        crop_data=data.get("crop_data", {}),
    )
    photo.save()
    enqueue_photo_processing(photo)
    return photo


def _exif_year_initial(photo):
    """Год из файла как подсказка формы, а не запись в базу.

    Решение 2.6 мастер-плана: EXIF может принадлежать сканеру или цифровой
    камере, поэтому человек подтверждает год или исправляет его.
    """
    if photo.year:
        return {}
    year = taken_year(photo.exif or {})
    return {"year": year} if year is not None else {}


def _linked_initial(request, photo):
    """Привязки из `?team=` и `?event=` после создания записи.

    Человек заводит команду или событие прямо перед тем, как привязать
    к ним фото, и не должен вводить название заново. Чужой вид спорта
    не подставляется — ошибку формы здесь показывать не за что.
    """
    initial = {}
    for param, model, field in (
        ("team", Team, "team_name"),
        ("event", Event, "event_name"),
    ):
        value = request.GET.get(param)
        if not value or not value.isdigit():
            continue
        obj = model.objects.filter(
            pk=value, sport=photo.sport, deleted_at__isnull=True
        ).first()
        if obj is not None:
            initial[field] = obj.full_name if model is Team else str(obj)
    return initial


def _caption_from_comment(request, photo):
    """Текст комментария, который человек захотел сделать подписью.

    Подстановка идёт в `initial`, а не в базу: сохраняет человек, проверив
    текст. Заполненную подпись не перетираем даже подделанным GET — её
    меняют полной правкой. Комментарий ищется по этому фото и только
    опубликованный: черновик при премодерации не должен утечь в подпись,
    которую видит публика. Нецифровой `from_comment` — мусор в адресе,
    а не ошибка.
    """
    if photo.display_caption:
        return ""
    value = request.GET.get("from_comment", "")
    if not value.isdigit():
        return ""
    comment = Comment.public.filter(
        pk=int(value),
        content_type=ContentType.objects.get_for_model(photo),
        object_id=photo.pk,
        status=Status.PUBLISHED,
    ).first()
    return comment.text if comment else ""


def _photo_edit_initial(request, photo):
    """Начальные значения второго шага: год из EXIF, источник, привязки.

    Год из файла — только подсказка (решение 2.6 мастер-плана): он попадает
    в поле, а не в базу, и человек его подтверждает или исправляет.

    Источник подсказывается из последнего фото того же автора: альбом
    оцифровывают десятками снимков, и отвечать про него каждый раз — лишняя
    работа. Автор берётся у фото, поэтому модератор не подставит свой.

    Текст комментария подставляется в пустую подпись, если ссылка пришла
    с `?from_comment=`; заполненное поле не трогается.
    """
    initial = _exif_year_initial(photo)
    initial.update(services.recent_source(photo))
    initial.update(_linked_initial(request, photo))
    caption = _caption_from_comment(request, photo)
    if caption:
        initial["caption"] = caption
    return initial


def _contribute_initial(request, photo):
    """Начальные значения дополнения: привязки из адреса и год из файла.

    `recent_source()` здесь не используется: она про альбом автора, а
    вкладчик отвечает за свой источник, а не за чужой альбом.
    """
    initial = _linked_initial(request, photo)
    initial.update(_exif_year_initial(photo))
    return initial


def _get_editable_photo_or_404(request, pk):
    """Фото для правки или 404.

    Объект берётся из `Photo.public`: удалённое фото не правит никто, включая
    автора. Посторонним — 404, а не 403: не раскрываем существование чужого
    черновика (то же правило, что `can_edit` в каталоге).
    """
    try:
        photo = Photo.public.select_related("team", "event", "sport").get(pk=pk)
    except Photo.DoesNotExist as exc:
        raise Http404("Фотография не найдена") from exc

    if not services.can_edit_photo(request.user, photo):
        raise Http404("Фотография не найдена")
    return photo


def _get_contributable_photo_or_404(request, pk):
    """Фото для дополнения сведений или 404.

    Объект берётся из `Photo.public`: удалённое и слитое фото не дополняет
    никто. Право проверяет `can_contribute_photo()`: опубликованное фото
    открыто любому вошедшему, черновик — автору и модератору. Посторонним
    черновик отдаёт 404, а не 403, — то же правило, что у правки.
    """
    try:
        photo = (
            Photo.public.select_related("team", "event", "sport", "uploaded_by")
            # Формы людей и команд спрашивают список команд снимка: без
            # предвыборки он перезапрашивался бы на каждую проверку.
            .prefetch_related("photo_teams__team")
            .get(pk=pk)
        )
    except Photo.DoesNotExist as exc:
        raise Http404("Фотография не найдена") from exc

    if not services.can_contribute_photo(request.user, photo):
        raise Http404("Фотография не найдена")
    return photo


def _get_removable_photo_or_404(request, pk):
    """Фото, с которого можно снять отметку, или 404.

    Право проверяет `can_remove_person()`: доверенный снимает ошибочную
    отметку на опубликованном фото, но не получает полную правку чужих
    метаданных. Посторонним — 404, а не 403: не раскрываем существование
    чужого черновика, то же правило, что у правки.
    """
    try:
        photo = Photo.public.select_related("team", "event", "sport").get(pk=pk)
    except Photo.DoesNotExist as exc:
        raise Http404("Фотография не найдена") from exc

    if not services.can_remove_person(request.user, photo):
        raise Http404("Фотография не найдена")
    return photo


def _get_team_manageable_photo_or_404(request, pk):
    """Фото, у которого можно снять команду или сменить основную, или 404.

    Право проверяет `can_change_teams()`: доверенный исправляет ошибочную
    привязку на опубликованном фото, но не получает полную правку чужих
    метаданных. Посторонним — 404, а не 403: не раскрываем существование
    чужого черновика, то же правило, что у правки.
    """
    try:
        photo = Photo.public.select_related("team", "event", "sport").get(pk=pk)
    except Photo.DoesNotExist as exc:
        raise Http404("Фотография не найдена") from exc

    if not services.can_change_teams(request.user, photo):
        raise Http404("Фотография не найдена")
    return photo


def _get_link_editable_photo_or_404(request, pk, link_pk):
    """Фото и его отметка, которую можно править, или 404.

    Связь ищется вместе с фото, а не по одному номеру: номер угадывается
    по порядку, и по чужому можно было бы править отметку с другого снимка.
    Право проверяет `can_edit_photo_person()`: добавивший отметку знает кадр
    лучше, автор фото и модератор области правят как обычно, а доверенный —
    только на опубликованном. Посторонним — 404, а не 403.
    """
    try:
        photo = (
            Photo.public.select_related("team", "event", "sport")
            # Форма правки спрашивает список команд снимка: без предвыборки
            # каждая отметка дала бы запрос на дополнительные команды.
            .prefetch_related("photo_teams__team")
            .get(pk=pk)
        )
    except Photo.DoesNotExist as exc:
        raise Http404("Фотография не найдена") from exc

    link = (
        PhotoPerson.objects.filter(pk=link_pk, photo=photo)
        .select_related("person", "team")
        .first()
    )
    if link is None or not services.can_edit_photo_person(request.user, link):
        raise Http404("Отметка не найдена")
    return photo, link


def _people_rights_context(request, photo):
    """Кто правит отметки и ставит главное фото в блоке людей.

    Право считается на связь, а не на фото: роль и позицию правит тот, кто
    добавил отметку, и набор номеров точнее одного флага на весь блок.
    Шаблон печатает готовое и не спрашивает сервис.
    """
    links = list(photo.photo_persons.select_related("person", "person__user"))
    photo_teams = photo.teams
    return {
        "editable_link_ids": {
            link.pk
            for link in links
            if services.can_edit_photo_person(request.user, link)
        },
        # Текущий аватар не предлагается кнопкой: «сделать главным» то,
        # что уже главное, — действие без результата.
        "avatar_link_ids": {
            link.pk
            for link in links
            if link.person.avatar_id != photo.pk
            and can_set_avatar(request.user, link.person)
        },
        # Ссылка на карточку черновика — только тому, кому она открывается
        # (автору и модератору): постороннему страница человека отдаёт 404.
        "linked_person_ids": {
            link.person.pk
            for link in links
            if can_view_person(request.user, link.person)
        },
        "role_choices": PhotoPersonRole.choices,
        # Команда отметки нужна только на многокомандном снимке: на одном
        # команде выбирать не из чего. Варианты готовит представление,
        # шаблон ничего не сравнивает; пустое значение — основная команда.
        "show_person_teams": len(photo_teams) > 1,
        "team_choices": (
            [("", _("Основная команда снимка"))]
            + [(team.pk, team.name) for team in photo_teams[1:]]
            if len(photo_teams) > 1
            else []
        ),
    }


def _form_return_page(request, photo):
    """Какую страницу нарисовать после неудачной формы на фото.

    `return_page` из формы — подсказка, а не право: вкладчику чужого
    опубликованного фото `edit` недоступен, и он получает `contribute`.
    Право проверяется заново, иначе подделанное поле открыло бы чужую
    форму метаданных. Правило общее для форм людей и команд: две копии
    разошлись бы при первой правке.
    """
    page = request.POST.get("return_page") or request.GET.get("return_page")
    if page == "edit" and services.can_edit_photo(request.user, photo):
        return "edit"
    if page == "contribute" and services.can_contribute_photo(request.user, photo):
        return "contribute"
    if services.can_edit_photo(request.user, photo):
        return "edit"
    return "contribute"


def _people_error_page(request, photo, people_form):
    """Страница-источник с ошибкой формы людей и кодом 400.

    Форма данных собирается заново: страница должна остаться целой, иначе
    ошибка в имени человека выглядела бы как потеря снимка. Ошибка поля
    показывается рядом с полем, а не сообщением: так видно, что не так.
    """
    if _form_return_page(request, photo) == "edit":
        context = _photo_edit_context(
            request,
            photo,
            PhotoDetailsForm(
                instance=photo,
                user=request.user,
                initial=_photo_edit_initial(request, photo),
            ),
            people_form=people_form,
        )
        return render(request, "photos/photo_details.html", context, status=400)

    context = _contribute_context(
        request,
        photo,
        PhotoContributeForm(
            instance=photo,
            user=request.user,
            initial=_contribute_initial(request, photo),
        ),
        people_form=people_form,
    )
    return render(request, "photos/contribute.html", context, status=400)


def _teams_error_page(request, photo, teams_form):
    """Страница-источник с ошибкой формы команд и кодом 400.

    Форма данных собирается заново: страница должна остаться целой, иначе
    ошибка в названии команды выглядела бы как потеря снимка. Ошибка поля
    показывается рядом с полем, а не сообщением: так видно, что не так.
    """
    if _form_return_page(request, photo) == "edit":
        context = _photo_edit_context(
            request,
            photo,
            PhotoDetailsForm(
                instance=photo,
                user=request.user,
                initial=_photo_edit_initial(request, photo),
            ),
            teams_form=teams_form,
        )
        return render(request, "photos/photo_details.html", context, status=400)

    context = _contribute_context(
        request,
        photo,
        PhotoContributeForm(
            instance=photo,
            user=request.user,
            initial=_contribute_initial(request, photo),
        ),
        teams_form=teams_form,
    )
    return render(request, "photos/contribute.html", context, status=400)


@login_required
@require_http_methods(["GET", "POST"])
def photo_upload(request):
    """Первый шаг загрузки: только файл.

    Вид спорта берётся из `default_sport()`: выбора в интерфейсе нет, схема
    мультиспортная. Активных видов нет — форма недоступна: показать
    сообщение честнее, чем падать на пустом `sport` при сохранении.

    После сохранения человек попадает на второй шаг, а не в кабинет: без
    данных о снимке фото в архиве бесполезно, а человек уже настроен их
    заполнить.
    """
    sport = default_sport()

    if sport is None:
        form = None
    elif request.method == "POST":
        form = PhotoFileForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            photo = _create_photo(form, request.user, sport)
            messages.info(
                request,
                _(
                    "Файл сохранён, фотография обрабатывается. "
                    "Заполните данные о снимке — их можно изменить позже."
                ),
            )
            return redirect("photos:photo_edit", pk=photo.pk)
    else:
        form = PhotoFileForm(user=request.user)

    context = {
        "form": form,
        "sport": sport,
        "meta": page_meta(
            request,
            title=_("Загрузка фото"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Загрузка фото")},
        ],
    }
    return render(request, "photos/photo_form.html", context)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def photo_edit(request, pk):
    """Второй шаг загрузки и правка данных о снимке.

    Одна страница на обе роли: два маршрута с одинаковой формой разошлись бы
    в правилах доступа (уточнение 5 плана).

    Статус публикации правка не сбрасывает: аудит ведёт история, а модератор
    проверяет релевантность и читаемость снимка; неполнота — не повод
    для отказа (P3-14). `display` при правке не пересчитывается — данные
    о снимке не влияют на картинку, пересчёт появится в 3.4 вместе с кропом.
    """
    photo = _get_editable_photo_or_404(request, pk)

    if request.method == "POST":
        form = PhotoDetailsForm(request.POST, instance=photo, user=request.user)
        if form.is_valid():
            form.save()
            # Уточнение к сведениям решается самой правкой: жалоба не должна
            # висеть в очереди после того, как данные исправлены.
            resolve_author_reports(photo, request.user)
            if photo.status == Status.PUBLISHED:
                messages.success(
                    request,
                    _("Изменения сохранены. Фото остаётся опубликованным."),
                )
            else:
                messages.success(request, _("Изменения сохранены."))
            return redirect("photos:my_photos")
    else:
        form = PhotoDetailsForm(
            instance=photo,
            user=request.user,
            initial=_photo_edit_initial(request, photo),
        )

    context = _photo_edit_context(request, photo, form)
    return render(request, "photos/photo_details.html", context)


@post_action("photos:my_photos")
def photo_resubmit(request, pk):
    """Вернуть отклонённое фото в очередь модерации.

    Это действие автора, а не решение модератора: решение по-прежнему
    принимает очередь, а здесь фото только снова становится черновиком.
    Объект берётся через `_get_editable_photo_or_404`, поэтому чужой
    черновик отдаёт 404, а не 403, и удалённое фото не возвращает никто.

    `False` от сервиса — не ошибка, а «уже нечего отправлять»: фото могло
    уйти в работу, пока страница была открыта. Сообщение честнее молчания,
    но статус не трогается.

    Возврат без `next` ведёт в кабинет: `resolve_url` не умеет разворачивать
    адрес объекта без аргументов, а скрытое поле `next` форма всегда несёт.
    """
    photo = _get_editable_photo_or_404(request, pk)
    if services.resubmit_photo(photo, request.user):
        messages.success(request, _("Фото отправлено на проверку."))
    else:
        messages.info(request, _("Фото уже не ждёт повторной проверки."))
    return redirect(safe_next(request, reverse("photos:photo_detail", args=[photo.pk])))


def _photo_edit_context(request, photo, form, people_form=None, teams_form=None):
    """Контекст страницы правки: данные о снимке, команды и блок людей.

    Одна сборка на пути GET правки, неудачный POST данных, неудачный POST
    добавления человека и неудачный POST добавления команды. Разойдись они,
    ошибка поля на одной ветке отдавалась бы сообщением, а форма теряла бы
    ввод.

    Связи людей и команд предвыбираются здесь, а не
    в `_get_editable_photo_or_404`: её зовут и POST-действия, которым
    список не нужен.
    """
    photo = (
        Photo.public.select_related("team")
        .prefetch_related(
            "photo_persons__person", "photo_persons__team", "photo_teams__team"
        )
        .get(pk=photo.pk)
    )
    edit_url = reverse("photos:photo_edit", args=[photo.pk])
    return {
        "photo": photo,
        "form": form,
        "people": photo.photo_persons.all(),
        "people_form": people_form or PhotoPersonForm(photo=photo, user=request.user),
        "people_limit_reached": people.people_limit_reached(photo),
        "people_max": people.MAX_PHOTO_PEOPLE,
        # Подпись «черновик опубликует модератор»: иначе человек видит
        # плашку статуса и не понимает, что от него ещё нужно.
        "has_draft_people": people.has_draft_people(photo),
        # Права на отметки и главное фото: правит добавивший отметку,
        # поэтому набор номеров, а не флаг на весь блок.
        **_people_rights_context(request, photo),
        # Команды: список связей, форма добавления и готовые подписи.
        # Считает модуль правил, шаблон ничего не сравнивает.
        "photo_teams": teams.photo_teams(photo),
        "teams_form": teams_form or PhotoTeamForm(photo=photo, user=request.user),
        "teams_limit_reached": teams.teams_limit_reached(photo),
        "teams_max": teams.MAX_PHOTO_TEAMS,
        "teams_next_url": edit_url,
        "teams_return_page": "edit",
        # Снятие и смена основной — отдельное право: доверенный исправляет
        # привязку, но полной правки чужого фото не получает.
        "can_change_teams": services.can_change_teams(request.user, photo),
        # Адрес возврата из форм команды и события: после создания записи
        # человек вернётся сюда же, на второй шаг.
        "edit_url": edit_url,
        "meta": page_meta(
            request,
            title=_("Данные фотографии"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("photos:my_photos"), "label": _("Мои фото")},
            {"label": _("Данные фотографии")},
        ],
    }


def _contribute_context(request, photo, form, people_form=None, teams_form=None):
    """Контекст страницы дополнения: поля данных, команды и блок людей.

    Одна сборка на GET, неудачный POST данных, неудачный POST людей
    и неудачный POST команды: ошибка в одной форме не должна прятать
    другую. Списки предвыбираются здесь, чтобы карточка не делала запрос
    на строку.

    Блоки людей и команд показываются и у полного фото: «никто не отмечен»
    — тоже неполнота, а вторую команду на снимке знает не только автор.
    """
    photo = (
        Photo.public.select_related("team")
        .prefetch_related(
            "photo_persons__person", "photo_persons__team", "photo_teams__team"
        )
        .get(pk=photo.pk)
    )
    people_form = people_form or PhotoPersonForm(photo=photo, user=request.user)
    contribute_url = reverse("photos:photo_contribute", args=[photo.pk])
    return {
        "photo": photo,
        "form": form,
        "people": photo.photo_persons.all(),
        "people_form": people_form,
        "people_limit_reached": people.people_limit_reached(photo),
        "people_max": people.MAX_PHOTO_PEOPLE,
        "has_draft_people": people.has_draft_people(photo),
        # Права на отметки и главное фото: правит добавивший отметку,
        # поэтому набор номеров, а не флаг на весь блок.
        **_people_rights_context(request, photo),
        # Команды: добавить может любой вошедший, снять и сменить основную
        # — только по `can_change_teams`. Право считает сервис.
        "photo_teams": teams.photo_teams(photo),
        "teams_form": teams_form or PhotoTeamForm(photo=photo, user=request.user),
        "teams_limit_reached": teams.teams_limit_reached(photo),
        "teams_max": teams.MAX_PHOTO_TEAMS,
        "teams_next_url": contribute_url,
        "teams_return_page": "contribute",
        "can_change_teams": services.can_change_teams(request.user, photo),
        # Ссылки форм людей возвращаются сюда, а не на правку: вкладчику
        # чужого опубликованного фото `/edit/` отдала бы 404.
        "people_next_url": contribute_url,
        "people_return_page": "contribute",
        # Снятие — отдельное право: доверенный исправляет отметку,
        # но полной правки чужого фото не получает.
        "can_remove_people": services.can_remove_person(request.user, photo),
        # Автор и модератор дополняют пустое и здесь, но полная правка
        # у них уже есть — ссылка ведёт туда, чтобы они не искали её.
        "can_edit": services.can_edit_photo(request.user, photo),
        # Адрес возврата из форм команды и события: после создания записи
        # человек вернётся сюда же, с `?team=` или `?event=`.
        "contribute_url": contribute_url,
        "meta": page_meta(
            request,
            title=_("Дополнить сведения"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {
                "url": reverse("photos:photo_detail", args=[photo.pk]),
                "label": photo.display_caption or _("Фотография"),
            },
            {"label": _("Дополнить сведения")},
        ],
    }


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def photo_contribute(request, pk):
    """Дополнить пустые сведения чужого опубликованного фото.

    Заполненное поле сюда не попадает: форма его не показывает и не
    принимает, поэтому подделанный POST чужой вклад не перезапишет.
    Изменить заполненное по-прежнему может только автор, модератор или
    доверенный — через полную правку.

    После сохранения человек возвращается на страницу фото, а не в кабинет:
    он пришёл из архива и хочет увидеть результат рядом с остальными
    сведениями.
    """
    photo = _get_contributable_photo_or_404(request, pk)

    if request.method == "POST":
        form = PhotoContributeForm(request.POST, instance=photo, user=request.user)
        if form.is_valid():
            # Модератор мог скрыть фото, пока страница была открыта:
            # право проверяется заново, иначе вклад лёг бы в закрытое фото.
            form.instance = _get_contributable_photo_or_404(request, pk)
            form.save()
            # Вклад закрывает уточнение так же, как правка автора: замечание
            # к сведениям больше не актуально.
            resolve_author_reports(form.instance, request.user)
            messages.success(request, _("Спасибо! Сведения дополнены."))
            return redirect("photos:photo_detail", pk=photo.pk)
    else:
        form = PhotoContributeForm(
            instance=photo,
            user=request.user,
            initial=_contribute_initial(request, photo),
        )

    context = _contribute_context(request, photo, form)
    return render(request, "photos/contribute.html", context)


@post_action("photos:my_photos")
def photo_person_add(request, pk):
    """Отметить человека на фото: только POST с правки или дополнения.

    Отметить существующего может любой вошедший на опубликованном фото:
    знание «это Петров» чаще есть у другого человека, а не у владельца
    альбома. Право проверяет `can_contribute_photo()`; чужой черновик
    отдаёт 404.

    Невалидная форма возвращает страницу-источник с кодом 400, а не
    редирект: человек должен увидеть, что именно не так с введённым именем.
    """
    photo = _get_contributable_photo_or_404(request, pk)
    form = PhotoPersonForm(request.POST, photo=photo, user=request.user)
    if not form.is_valid():
        return _people_error_page(request, photo, form)

    data = form.cleaned_data
    # Уже отмеченный человек проверяется до предела: сообщение «уже
    # отмечен» полезнее, чем «предел», когда на фото просто нажали дважды.
    already = photo.photo_persons.filter(person=data["person"]).exists()
    # Суточный предел считается по чужим фото: автор заполняет свой альбом,
    # и лимит не должен останавливать его работу.
    if not already and contributions.people_limit_reached(request.user, photo):
        messages.error(
            request,
            _("За сутки можно добавить не больше %(limit)s человек. Попробуйте позже.")
            % {"limit": contributions.DAILY_PEOPLE_LIMIT},
        )
        return redirect(
            safe_next(request, reverse("photos:photo_detail", args=[photo.pk]))
        )
    link = None
    if not already:
        link = people.add_person(
            photo,
            data["person"],
            user=request.user,
            role=data["role"],
            position=data["position"],
            team=data.get("team"),
        )
    if link is not None:
        messages.success(request, _("Человек отмечен на фото."))
    elif already:
        messages.info(request, _("Этот человек уже отмечен на фото."))
    else:
        messages.error(
            request,
            _("На одном фото можно отметить не больше %(max)s человек.")
            % {"max": people.MAX_PHOTO_PEOPLE},
        )
    return redirect(safe_next(request, reverse("photos:photo_detail", args=[photo.pk])))


@post_action("photos:my_photos")
def photo_person_remove(request, pk, link_pk):
    """Снять отметку с фото: только POST с правки или дополнения.

    Снимает автор, модератор области или доверенный на опубликованном фото:
    ошибочную отметку исправляет тот, кто знает, а не только владелец
    альбома. Связь ищется вместе с фото, а не по одному номеру: номер
    угадывается по порядку, и по чужому можно было бы снять отметку
    с другого снимка.
    """
    photo = _get_removable_photo_or_404(request, pk)
    link = PhotoPerson.objects.filter(pk=link_pk, photo=photo).first()
    if link is not None and people.remove_person(photo, link):
        messages.success(request, _("Отметка снята."))
    else:
        messages.info(request, _("Отметки уже нет."))
    return redirect(safe_next(request, reverse("photos:photo_detail", args=[photo.pk])))


@post_action("photos:my_photos")
def photo_person_edit(request, pk, link_pk):
    """Править роль, позицию и примечание отметки: только POST.

    Роль по умолчанию «игрок» неверна для тренера и судьи на том же кадре,
    а снять и поставить отметку заново — потеря автора и истории. Правит
    тот, кто добавил отметку, автор фото, модератор области и доверенный
    на опубликованном (`can_edit_photo_person`); посторонним — 404.

    Ошибку формы показываем сообщением, а не страницей: блок людей стоит
    на двух страницах, и своя разметка ошибок дублировала бы обе.
    """
    photo, link = _get_link_editable_photo_or_404(request, pk, link_pk)
    form = PhotoPersonEditForm(request.POST, instance=link, photo=photo)
    if form.is_valid():
        form.save()
        messages.success(request, _("Отметка обновлена."))
    else:
        messages.error(request, _("Проверьте роль, команду и позицию в кадре."))
    return redirect(safe_next(request, reverse("photos:photo_detail", args=[photo.pk])))


@post_action("photos:my_photos")
def photo_team_add(request, pk):
    """Добавить команду к фото: только POST с правки или дополнения.

    Вторую команду на снимке чаще знает не владелец альбома, поэтому
    добавление повторяет правило дополнения: на опубликованное фото —
    любой вошедший, на черновик — автор и модератор (`can_add_team`).
    Чужой черновик отдаёт 404, а не 403.

    Предел команд проверяется до создания связи: сервис вернул бы `None`,
    и человек не понял бы, почему список не изменился. Повторный клик
    по уже указанной команде — не ошибка, а сообщение «уже указана»:
    порядок проверок тот же, что у людей.

    Суточный предел вклада тоже стоит здесь: команда считается полем,
    и без проверки человек обошёл бы лимит, дописывая команды вместо
    сведений.
    """
    photo = _get_contributable_photo_or_404(request, pk)
    form = PhotoTeamForm(request.POST, photo=photo, user=request.user)
    if not form.is_valid():
        return _teams_error_page(request, photo, form)

    team = form.cleaned_data["team"]
    # Основную не добавляют: она уже стоит в `Photo.team`, и без этой
    # проверки человек получил бы «предел» вместо понятного ответа.
    already = team.pk == photo.team_id or photo.photo_teams.filter(team=team).exists()
    # Суточный предел проверяется до создания связи: сервис вернул бы
    # `None`, и человек не понял бы, почему список не изменился. Команда
    # считается полем, поэтому предел общий с правкой сведений.
    if not already and contributions.field_limit_reached(request.user, photo):
        messages.error(
            request,
            _("За сутки можно добавить не больше %(limit)s полей. Попробуйте позже.")
            % {"limit": contributions.DAILY_FIELD_LIMIT},
        )
        return redirect(
            safe_next(request, reverse("photos:photo_detail", args=[photo.pk]))
        )
    if not already and teams.teams_limit_reached(photo):
        messages.error(
            request,
            _("На одном фото можно указать не больше %(max)s команд.")
            % {"max": teams.MAX_PHOTO_TEAMS},
        )
        return redirect(
            safe_next(request, reverse("photos:photo_detail", args=[photo.pk]))
        )

    link = None if already else teams.add_team(photo, team, user=request.user)
    if link is not None:
        messages.success(request, _("Команда добавлена на фото."))
    elif already:
        messages.info(request, _("Эта команда уже указана на фото."))
    else:
        messages.error(
            request,
            _("На одном фото можно указать не больше %(max)s команд.")
            % {"max": teams.MAX_PHOTO_TEAMS},
        )
    return redirect(safe_next(request, reverse("photos:photo_detail", args=[photo.pk])))


@post_action("photos:my_photos")
def photo_team_remove(request, pk, link_pk):
    """Снять дополнительную команду с фото: только POST.

    Снимает автор, модератор области или доверенный на опубликованном
    фото (`can_change_teams`): ошибочную привязку исправляет тот, кто
    знает, а не только владелец альбома. Связь ищется вместе с фото:
    номер угадывается по порядку, и по чужому можно было бы снять команду
    с другого снимка.

    Основную так не убирают — её меняют, иначе фото потеряло бы привязку
    к альбому. Сообщение объясняет отказ, а не молчит.
    """
    photo = _get_team_manageable_photo_or_404(request, pk)
    link = PhotoTeam.objects.filter(pk=link_pk, photo=photo).first()
    if link is not None and link.team_id == photo.team_id:
        messages.info(request, _("Основную команду меняют, а не убирают."))
    elif link is not None and teams.remove_team(photo, link):
        messages.success(request, _("Команда убрана с фото."))
    else:
        messages.info(request, _("Команды уже нет."))
    return redirect(safe_next(request, reverse("photos:photo_detail", args=[photo.pk])))


@post_action("photos:my_photos")
def photo_team_primary(request, pk, link_pk):
    """Сделать дополнительную команду основной: только POST.

    Узкое действие доверенного автора на опубликованном фото: он
    исправляет ошибку, но полной правки чужого фото не получает
    (`can_change_teams`). Старая основная не теряется — уходит
    в дополнительные, поэтому число команд не растёт.
    """
    photo = _get_team_manageable_photo_or_404(request, pk)
    link = PhotoTeam.objects.filter(pk=link_pk, photo=photo).first()
    if link is not None and teams.set_primary_team(photo, link.team, request.user):
        messages.success(request, _("Основная команда изменена."))
    else:
        messages.info(request, _("Команда уже основная."))
    return redirect(safe_next(request, reverse("photos:photo_detail", args=[photo.pk])))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def photo_person_create(request, pk):
    """Завести человека прямо из правки фото.

    Отдельная страница, а не `<details>`: список похожих людей сдвигал бы
    форму данных о снимке. Текст, который автор не нашёл в поиске, приходит
    из `?name=` в поле «как записано в альбоме»: разбирать строку на имя
    и фамилию не пытаемся, порядок слов в альбомах разный.

    Сохраняет не форма: человека, вариант имени и отметку пишет
    `people.create_person_for_photo()` одной транзакцией. Статус и видимость
    имени берёт политика: обычный вкладчик заводит черновик без фамилии
    (инвариант № 8), и подделанный POST этого не меняет.
    """
    photo = _get_contributable_photo_or_404(request, pk)
    return_url = safe_next(request, reverse("photos:photo_detail", args=[photo.pk]))

    # Предел проверяется до формы: сервис поднял бы `ValueError`, а это
    # 500-я страница вместо понятного «на фото уже 30 человек».
    if request.method == "POST" and people.people_limit_reached(photo):
        messages.error(
            request,
            _("На одном фото можно отметить не больше %(max)s человек.")
            % {"max": people.MAX_PHOTO_PEOPLE},
        )
        return redirect(return_url)

    if request.method == "POST":
        form = PersonCreateForm(request.POST, photo=photo, user=request.user)
        if form.is_valid():
            # Суточный предел проверяется после формы: невалидный ввод
            # должен показать свою ошибку, а не «лимит исчерпан».
            if contributions.people_limit_reached(request.user, photo):
                messages.error(
                    request,
                    _(
                        "За сутки можно добавить не больше %(limit)s человек. "
                        "Попробуйте позже."
                    )
                    % {"limit": contributions.DAILY_PEOPLE_LIMIT},
                )
                return redirect(return_url)
            data = form.cleaned_data
            person = people.create_person_for_photo(
                photo,
                form.save(commit=False),
                user=request.user,
                role=data["role"],
                position=data["position"],
                alias=data["alias"],
                team=data.get("team"),
            )
            messages.success(
                request,
                _("Человек добавлен на фото: %(name)s.") % {"name": person.public_name},
            )
            # Кнопка «Это я» в форме: человек заведён, теперь открываем
            # страницу подтверждения заявки. Право проверяется заново —
            # подделанный POST не откроет заявку тому, кому нельзя.
            if request.POST.get("claim_self") and claims.is_claimable(
                request.user, person
            ):
                return redirect(reverse("catalog:person_claim", args=[person.slug]))
            return redirect(
                safe_next(request, reverse("photos:photo_detail", args=[photo.pk]))
            )
    else:
        form = PersonCreateForm(
            photo=photo,
            user=request.user,
            initial={"alias": request.GET.get("name", "")[:200]},
        )

    # Крошки ведут туда, где у человека есть право: вкладчику чужого
    # опубликованного фото ссылка на `/edit/` отдала бы 404.
    if services.can_edit_photo(request.user, photo):
        breadcrumbs = [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"url": reverse("photos:my_photos"), "label": _("Мои фото")},
            {
                "url": reverse("photos:photo_edit", args=[photo.pk]),
                "label": _("Данные фотографии"),
            },
            {"label": _("Новый человек")},
        ]
    else:
        breadcrumbs = [
            {"url": reverse("core:home"), "label": _("Главная")},
            {
                "url": reverse("photos:photo_detail", args=[photo.pk]),
                "label": photo.display_caption or _("Фотография"),
            },
            {
                "url": reverse("photos:photo_contribute", args=[photo.pk]),
                "label": _("Дополнить сведения"),
            },
            {"label": _("Новый человек")},
        ]

    context = {
        "form": form,
        "photo": photo,
        "duplicates": form.duplicates,
        "policy": form.policy,
        "return_url": return_url,
        # Кнопка «Это я»: завести человека и сразу открыть заявку.
        "can_claim_self": claims.can_claim_new_person(request.user),
        "meta": page_meta(
            request,
            title=_("Новый человек"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": breadcrumbs,
    }
    return render(request, "photos/person_form.html", context)


@login_required
@never_cache
@require_GET
def my_photos(request):
    """Свои фото по вкладкам: ни одно фото не исчезает по статусу.

    Менеджер по умолчанию, а не `public`: фото, убранное модератором,
    не должно исчезать из кабинета молча — человек увидит плашку и причину.
    Страница не кэшируется: статус меняет модератор, и устаревшая копия
    показывала бы «На проверке» после публикации.

    Отбор и счётчики собирает `apps/photos/cabinet.py`: один `Q` идёт
    и в выборку, и в счётчик, поэтому вкладка и число на ней не разойдутся.
    """
    tab = cabinet.selected_tab(request)
    photos = cabinet.cabinet_photos(request.user, tab)
    page_obj = paginate(request, photos, PHOTO_PAGE_SIZE)
    context = {
        "photos": page_obj.object_list,
        "page_obj": page_obj,
        "tabs": cabinet.cabinet_tabs(request.user, tab),
        "selected_tab": tab,
        "note": cabinet.tab_note(tab),
        # Адрес возврата для форм карточки: текущая вкладка и страница,
        # чтобы уборка не выбивала человека из списка.
        "next_url": request.get_full_path(),
        "meta": page_meta(
            request,
            title=_("Мои фото"),
            noindex=True,
            nofollow=True,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Мои фото")},
        ],
    }
    return render(request, "photos/my_photos.html", context)


def _get_own_photo_or_404(request, pk):
    """Своё фото для уборки из списка или 404.

    Объект берётся из `Photo.objects`, а не из `Photo.public`: убрать
    из списка нужно уметь и фото, удалённое модератором, — как раз оно
    чаще всего и мешает. Это действие автора над своим фото, а не
    публичная выборка.

    Посторонним — 404, а не 403: не раскрываем существование чужого
    черновика (правило `can_edit_photo` и `can_edit`). Право проверяет
    `can_manage_cabinet`: чужой кабинет не дело модератора.
    """
    try:
        photo = Photo.objects.select_related("merged_into").get(pk=pk)
    except Photo.DoesNotExist as exc:
        raise Http404("Фотография не найдена") from exc

    if not cabinet.can_manage_cabinet(request.user, photo):
        raise Http404("Фотография не найдена")
    return photo


@post_action("photos:my_photos")
def photo_remove(request, pk):
    """Убрать своё фото из списка кабинета.

    Обратное действие — `photo_restore`: уборка не удаляет фото и не влияет
    на архив, поэтому подтверждения не спрашиваем.
    """
    photo = _get_own_photo_or_404(request, pk)
    if cabinet.remove_from_cabinet(photo):
        messages.success(
            request,
            _("Фото убрано из списка. Вернуть его можно на вкладке «Убранные»."),
        )
    else:
        messages.info(request, _("Фото уже убрано из списка."))
    return redirect(safe_next(request, "photos:my_photos"))


@post_action("photos:my_photos")
def photo_restore(request, pk):
    """Вернуть своё фото в список кабинета."""
    photo = _get_own_photo_or_404(request, pk)
    if cabinet.restore_to_cabinet(photo):
        messages.success(request, _("Фото возвращено в список."))
    else:
        messages.info(request, _("Фото уже в списке."))
    return redirect(safe_next(request, "photos:my_photos"))


@require_GET
def photo_detail(request, pk):
    """Страница фотографии: крупный просмотр и метаданные.

    Фото без подтверждённых прав и черновик видны только автору и модератору:
    отсев делает `get_visible_or_404`, страница об этом не думает.

    Слитый дубликат отдаёт 301 на канон, а не 404: фотографиями делятся
    в мессенджерах, и старая ссылка не должна вести на мёртвую страницу.
    Редирект поднимается до счётчика просмотров — просмотр засчитывается
    канону, человек увидел именно его.
    """
    try:
        photo = get_visible_or_404(Photo, request=request, follow_merged=True, pk=pk)
    except RedirectToCanonical as exc:
        return redirect(exc.url, permanent=True)

    # Хелпер отдаёт объект без предвыборки связей — перечитываем один раз
    # с `select_related`, чтобы шаблон не делал запрос на каждый источник.
    # `uploaded_by` нужен блоку происхождения: имя владельца личного архива
    # выводится из автора, а не хранится текстом.
    photo = (
        Photo.public.select_related("source", "team", "event", "uploaded_by")
        # `added_by` предвыбран вместе с человеком: подпись вкладчика
        # собирается из отметок, и без предвыборки каждая дала бы запрос.
        .prefetch_related(
            "photo_persons__person",
            "photo_persons__team",
            "photo_persons__added_by",
            # Команды на странице печатаются списком, а их вкладчики идут
            # в блок подписи: без предвыборки каждая связь дала бы запрос.
            "photo_teams__team",
            "photo_teams__added_by",
        )
        .get(pk=photo.pk)
    )

    # Просмотры растут атомарным `update`, а не `save`: иначе каждое открытие
    # страницы добавляло бы запись в `photo.history`. Число в памяти правим
    # руками — `update` объект не обновляет.
    Photo.objects.filter(pk=photo.pk).update(views_count=F("views_count") + 1)
    photo.views_count += 1

    breadcrumbs = [{"url": reverse("core:home"), "label": _("Главная")}]
    if photo.year:
        breadcrumbs += [
            {"url": reverse("core:year_list"), "label": _("Годы")},
            {
                "url": reverse("core:year_detail", args=[photo.year]),
                "label": _("%(year)s год") % {"year": photo.year},
            },
        ]
    breadcrumbs.append({"label": photo.display_caption or _("Фотография")})

    # Заголовок и подпись фото — авторский текст, он и попадает в карточку.
    # Обрезку до 160 символов и абсолютные адреса делает `page_meta`.
    title = photo.display_caption or str(_("Фотография"))
    # Люди уже предвыбраны: флаг считается из памяти и не делает запрос
    # на каждую отметку. Черновик список пропусков не показывает: там он
    # читался бы как ошибка, а автор и так на форме правки.
    photo_persons = photo.photo_persons.all()
    # Ссылка на черновик человека — только тому, кому открывается его
    # страница (автору и модератору): остальным она вела бы на 404.
    linked_person_ids = {
        link.person.pk
        for link in photo_persons
        if can_view_person(request.user, link.person)
    }
    missing = (
        missing_items(photo, has_people=bool(photo_persons)) if photo.is_public else []
    )
    # Право считает сервис, а не шаблон: кнопка правки — тот же
    # `can_edit_photo`, что и у самой формы. Повторная отправка имеет
    # смысл только у отклонённого фото с живым файлом: сломанный кадр
    # повторная проверка не исправит, автору нужен другой снимок.
    can_edit = services.can_edit_photo(request.user, photo)
    # Вторая команда на снимке — тоже вклад: у полного фото ссылка
    # «Дополнить сведения» не показывалась бы, и блок команд остался бы
    # недоступен. Право считает сервис, шаблон флаг печатает.
    can_add_teams = photo.is_public and services.can_add_team(request.user, photo)
    context = {
        "photo": photo,
        "photo_persons": photo_persons,
        "linked_person_ids": linked_person_ids,
        # Команда отметки видна только на многокомандном снимке: на одном
        # она совпадает с командой фото и ничего не добавляет.
        "show_person_teams": len(photo.teams) > 1,
        "can_edit": can_edit,
        "can_resubmit": (
            can_edit
            and photo.status == Status.REJECTED
            and photo.processing_status == ProcessingStatus.PROCESSED
        ),
        # Список собирает `completeness.py`, а право на вклад — сервис:
        # шаблон печатает готовые подписи и ничего не сравнивает.
        "missing": missing,
        "can_add_teams": can_add_teams,
        "can_contribute": can_add_teams
        or (bool(missing) and services.can_contribute_photo(request.user, photo)),
        # Люди — отдельная неполнота: у полного фото «Дополнить сведения»
        # не показывается, но отметить человека всё ещё нужно. Ссылка
        # остаётся вкладом, а не кнопкой модерации на публичной странице.
        "can_add_people": (
            photo.is_public and services.can_contribute_photo(request.user, photo)
        ),
        # Упрощённое происхождение считает модуль, а не шаблон: порядок
        # проверок (привязанный `Source` побеждает, пустое — «не указано»)
        # должен жить в одном месте.
        "source_display": source_display(photo),
        # Кто дополнил сведения: вклад людей невидим, если его не назвать.
        # Список собирает модуль вклада — шаблон только печатает готовое.
        "contributors": contributions.photo_contributors(photo),
        # У черновика пустой кортеж: шаблон не выводит блок и не сравнивает
        # статусы сам. Абсолютный адрес берёт представление — модуль
        # не знает про запрос.
        "share_links": share.share_links(request, photo),
        # Ссылка на аккаунт автора — только модератору: аккаунт приватный,
        # а гость и обычный пользователь не должны видеть служебную ссылку.
        "author_account_url": moderation_users.moderator_account_url(
            request, photo.uploaded_by
        ),
        "meta": page_meta(
            request,
            title=title,
            description=photo.display_caption or _("Фотография из архива SportMemo"),
            # Только превью: откат на оригинал означал бы, что в `og:image`
            # уходит файл с EXIF и GPS. Нет превью — общая заглушка сайта.
            image=photo.preview,
            image_alt=title,
            og_type="article",
            # Черновик открывается только автору и модератору —
            # в поиске ему делать нечего.
            noindex=not photo.is_public,
        ),
        # Разметка только у публичного фото: черновик открывается лишь
        # автору и модератору.
        "jsonld_blocks": compact(
            photo_schema(request, photo) if photo.is_public else None
        ),
        "breadcrumbs": breadcrumbs,
        **comments_context(request, photo),
    }
    return render(request, "photos/photo_detail.html", context)


@require_GET
def identify(request):
    """Помощь с опознанием: опубликованные неполные фото.

    Естественная точка входа для ветеранов: человек листает снимки своей
    команды и узнаёт людей. Страница индексируется (решение 10 мастер-плана):
    цель архива — чтобы снимок нашли.

    Отбор и варианты фильтра собирает `identify.py`; представление только
    пагинирует выборку.
    """
    filters = identify_filters(request)
    page_obj = paginate(
        request,
        filters.queryset.select_related("team", "event").order_by(*PHOTO_ORDERING),
        PHOTO_PAGE_SIZE,
    )

    context = {
        "filters": filters,
        "page_obj": page_obj,
        # `canonical_query` — нормализованный фильтр: мусор из адреса
        # и номер страницы не должны создавать «разные» адреса одной
        # выдачи. Страница индексируется: цель архива — чтобы снимок нашли.
        "meta": page_meta(
            request,
            title=_("Помогите опознать"),
            description=_(
                "Неполные фотографии архива SportMemo: помогите указать год, "
                "команду, событие или людей на снимке."
            ),
            canonical_query=filters.query,
        ),
        "breadcrumbs": [
            {"url": reverse("core:home"), "label": _("Главная")},
            {"label": _("Помогите опознать")},
        ],
    }
    return render(request, "photos/identify.html", context)
