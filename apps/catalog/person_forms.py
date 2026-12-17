"""Формы правки и дополнения сведений о человеке.

Полная правка и дополнение живут в одном модуле: они показывают одни и те
же поля, а «что можно менять» решает `person_rules.py`. Своя копия поля
в каждой форме разошлась бы с правилом при первой правке.

`display_name` в форму не входит ни на одной странице: его пересчитывает
`Person.save()` из полного имени, а ручное значение из админки форма
не трогает.
"""

from collections import Counter

from django import forms
from django.core.validators import MaxValueValidator, MinValueValidator
from django.forms.models import BaseInlineFormSet, inlineformset_factory
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import Person, PersonName, Role, TeamMembership
from apps.catalog.person_names import (
    MAX_PERSON_NAMES,
    add_person_names,
    can_remove_name,
    new_name_values,
    remove_person_name,
    split_other_names,
)
from apps.catalog.person_rules import can_edit_person, contribute_fields
from apps.catalog.person_teams import (
    MAX_PERSON_MEMBERSHIPS,
    POSITION_CHOICES,
    POSITION_OTHER,
    add_membership,
    can_add_membership,
    can_remove_membership,
    membership_limit_reached,
    membership_team_options,
    membership_team_queryset,
    person_photo_teams,
    remove_membership,
    resolve_team,
    team_queryset,
    update_membership,
)
from apps.core.forms import BootstrapFormMixin

# Раньше бейсбол в России не появился. Верхняя граница года зависит от
# текущего года, поэтому ставится в `__init__`, а не в объявлении поля.
MIN_BIRTH_YEAR = 1850

BIO_HELP_TEXT = _(
    "Свободный текст о человеке: где играл, чем известен. "
    "Пишите только то, что знаете наверняка."
)

NAME_VARIANT_HELP_TEXT = _(
    "Вариант имени помогает найти человека поиском и слить дубликаты: "
    "прозвище, фамилия при рождении, другое написание."
)


class PersonEditForm(BootstrapFormMixin, forms.ModelForm):
    """Полная правка сведений о человеке.

    Имя, фамилия, отчество, годы и биография — поля автора, модератора
    и доверенного. Видимость имени показывает только модератор: это и есть
    защита несовершеннолетних (инвариант № 8), поэтому поле убирается
    целиком, а не прячется. Скрытый input всё равно вернул бы значение
    из браузера, и подделанный POST открыл бы фамилию.
    """

    class Meta:
        model = Person
        fields = [
            "first_name",
            "last_name",
            "middle_name",
            "birth_year",
            "death_year",
            "name_visibility",
            "bio",
        ]
        labels = {
            "first_name": _("Имя"),
            "last_name": _("Фамилия"),
            "middle_name": _("Отчество"),
            "birth_year": _("Год рождения"),
            "death_year": _("Год смерти"),
            "name_visibility": _("Видимость имени"),
            "bio": _("Биография"),
        }
        help_texts = {
            "last_name": _("Фамилию несовершеннолетних не публикуем."),
            "birth_year": _("Если знаете. Год рождения виден на странице человека."),
            "death_year": _("Если знаете."),
            "name_visibility": _(
                "«Только имя» — для несовершеннолетних: фамилия останется "
                "в базе, но не появится на сайте."
            ),
            "bio": BIO_HELP_TEXT,
        }
        widgets = {
            "first_name": forms.TextInput(attrs={"autocomplete": "off"}),
            "last_name": forms.TextInput(attrs={"autocomplete": "off"}),
            "middle_name": forms.TextInput(attrs={"autocomplete": "off"}),
            "bio": forms.Textarea(attrs={"rows": 5}),
        }

    def __init__(self, *args, can_change_visibility=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.can_change_visibility = can_change_visibility
        if not can_change_visibility:
            # Поле убирается до отрисовки: шаблон печатает поля циклом
            # и не решает, кому что положено.
            self.fields.pop("name_visibility", None)
        this_year = timezone.now().year
        for name in ("birth_year", "death_year"):
            self.fields[name].validators.append(MaxValueValidator(this_year))

    def clean(self):
        cleaned_data = super().clean()
        birth_year = cleaned_data.get("birth_year")
        death_year = cleaned_data.get("death_year")
        if birth_year and death_year and death_year < birth_year:
            # Год смерти раньше года рождения — опечатка, а не факт:
            # на странице человека такая пара читалась бы как ошибка.
            self.add_error(
                "death_year", _("Год смерти не может быть раньше года рождения.")
            )
        return cleaned_data


class PersonContributeForm(BootstrapFormMixin, forms.ModelForm):
    """Дополнение пустых сведений о человеке.

    Показывает и принимает только то, что вернул `contribute_fields()`:
    заполненное меняет автор, модератор или доверенный через полную правку.
    Правило «что пусто» живёт в `person_rules.py`, и своя копия здесь
    разошлась бы с блоком «Чего не хватает» на странице человека.

    `clean()` повторно сверяет поля с базой: пока страница была открыта,
    поле мог заполнить другой человек, и подделанный POST не должен
    перезаписать чужой вклад.

    При «только имя» полей нет вовсе: фамилия, отчество и год рождения
    участвуют в правиле видимости, а открыть их может только модератор.
    """

    CONTRIBUTE_FIELDS = ("last_name", "middle_name", "birth_year")

    has_changes = False

    class Meta:
        model = Person
        fields = ["last_name", "middle_name", "birth_year"]
        labels = {
            "last_name": _("Фамилия"),
            "middle_name": _("Отчество"),
            "birth_year": _("Год рождения"),
        }
        help_texts = {
            "last_name": _("Фамилию несовершеннолетних не публикуем."),
            "middle_name": _("Если знаете."),
            "birth_year": _("Если знаете. Год рождения виден на странице человека."),
        }
        widgets = {
            "last_name": forms.TextInput(attrs={"autocomplete": "off"}),
            "middle_name": forms.TextInput(attrs={"autocomplete": "off"}),
        }

    def __init__(self, *args, person, **kwargs):
        kwargs.setdefault("instance", person)
        super().__init__(*args, **kwargs)
        self.person = person
        allowed = set(contribute_fields(person))
        for name in list(self.fields):
            if name not in allowed:
                # Поле убирается до отрисовки: шаблон печатает поля циклом
                # и не решает, что вкладчику положено.
                del self.fields[name]
        if "birth_year" in self.fields:
            this_year = timezone.now().year
            self.fields["birth_year"].validators.append(MaxValueValidator(this_year))

    def clean(self):
        cleaned_data = super().clean()
        fresh = self._fresh_person()
        for name in list(self.fields):
            if not self._is_empty(fresh, name):
                self._drop_field(name, cleaned_data)
        return cleaned_data

    @staticmethod
    def _is_empty(person, name) -> bool:
        return getattr(person, name) in (None, "")

    def _fresh_person(self):
        """Перечитать человека: страницу могли открыть давно."""
        try:
            return Person.public.only(*self.CONTRIBUTE_FIELDS).get(pk=self.person.pk)
        except Person.DoesNotExist:
            raise forms.ValidationError(_("Человек больше не доступен")) from None

    def _drop_field(self, name, cleaned_data):
        """Убрать поле из формы, данных и ошибок: в базу оно не попадёт."""
        del self.fields[name]
        cleaned_data.pop(name, None)
        self._errors.pop(name, None)

    def save(self, commit=True):
        """Записать только оставшиеся поля одной записью.

        `update_fields` даёт одну запись истории вместо двух и не сдвигает
        `updated_at` зря; `display_name` дописывает сама модель, чтобы
        добавленная позже фамилия появилась на сайте.
        """
        person = self.instance
        fields = []
        for name in self.CONTRIBUTE_FIELDS:
            if name not in self.fields:
                continue
            value = self.cleaned_data.get(name)
            if value in (None, ""):
                continue
            setattr(person, name, value)
            fields.append(name)
        if commit and fields:
            person.save(update_fields=[*fields, "updated_at"])
        self.has_changes = bool(fields)
        return person


class PersonNameForm(BootstrapFormMixin, forms.ModelForm):
    """Добавление варианта имени.

    Пустое значение и повтор не пишутся: вариант — материал для поиска
    и слияния, и дубль полного имени только мешал бы. Повтор не считается
    ошибкой формы: человек мог не знать, что вариант уже есть, и сообщение
    «уже указан» честнее красной строки под полем.
    """

    duplicate = False

    class Meta:
        model = PersonName
        fields = ["value", "kind", "note"]
        labels = {
            "value": _("Вариант имени"),
            "kind": _("Вид варианта"),
            "note": _("Примечание"),
        }
        help_texts = {
            "value": NAME_VARIANT_HELP_TEXT,
            "note": _("Например: «в альбоме записан как Алёша». Необязательно."),
        }
        widgets = {"value": forms.TextInput(attrs={"autocomplete": "off"})}

    def __init__(self, *args, person, **kwargs):
        super().__init__(*args, **kwargs)
        self.person = person

    def clean_value(self):
        value = (self.cleaned_data.get("value") or "").strip()
        if not value:
            raise forms.ValidationError(_("Введите вариант имени."))
        existing = self.person.names.filter(value__iexact=value).exists()
        if existing or value.casefold() == self.person.full_name.casefold():
            self.duplicate = True
        return value

    def save(self, commit=True):
        if self.duplicate:
            return None
        name = super().save(commit=False)
        name.person = self.person
        if commit:
            name.save()
        return name


class PersonNamesForm(BootstrapFormMixin, forms.Form):
    """Другие имена одним полем: новые добавляются, старые снимаются.

    Не `ModelForm`: одно поле «через запятую» не совпадает с моделью,
    а существующие варианты с их видом и примечанием не перетираются.
    Чекбоксы снятия строятся только по вариантам этого человека и только
    при праве на снятие — подделанный POST с чужим pk поля не найдёт.

    Предел считается по общему числу вариантов: существующие плюс новые
    не больше `MAX_PERSON_NAMES`, и сообщение стоит у поля, а не у формы.
    """

    other_names = forms.CharField(
        label=_("Другие имена или прозвища через запятую"),
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
        help_text=_("Несколько имён разделяйте запятой. Повторы не создаются."),
    )

    has_changes = False

    def __init__(self, *args, person, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.person = person
        self.user = user
        self.can_remove = can_remove_name(user, person)
        self.existing = list(person.names.all())
        if self.can_remove:
            for name in self.existing:
                # Имя поля по pk: шаблон печатает чекбоксы циклом и
                # не решает, какое право у человека.
                self.fields[self.remove_field_name(name.pk)] = forms.BooleanField(
                    label=name.value, required=False
                )

    @staticmethod
    def remove_field_name(pk) -> str:
        return f"remove_{pk}"

    def clean_other_names(self):
        value = self.cleaned_data.get("other_names") or ""
        values = split_other_names(value)
        new_values = new_name_values(self.person, values)
        if len(self.existing) + len(new_values) > MAX_PERSON_NAMES:
            raise forms.ValidationError(
                _("У человека может быть не больше %(limit)s вариантов имени.")
                % {"limit": MAX_PERSON_NAMES}
            )
        self._name_values = values
        return value

    def save(self):
        """Добавить новые и снять отмеченные; вернуть созданные варианты.

        Снятие проверяет право ещё раз: форма могла быть создана давно,
        а право зависит от статуса человека и доверия.
        """
        created = add_person_names(self.person, getattr(self, "_name_values", []))
        removed = 0
        if can_remove_name(self.user, self.person):
            for name in self.existing:
                field_name = self.remove_field_name(name.pk)
                if self.cleaned_data.get(field_name):
                    if remove_person_name(self.person, name):
                        removed += 1
        self.has_changes = bool(created or removed)
        return created


POSITION_VALUES = {value for value, _label in POSITION_CHOICES}


class TeamMembershipRowForm(BootstrapFormMixin, forms.ModelForm):
    """Одна строка карьеры: команда, годы, роль и позиция.

    Команда вводится названием и резолвится общим `resolve_team()`,
    а позиция выбирается из списка с вариантом «другое». Скрытый
    `team_id` уточняет неоднозначное название, но только если команда
    доступна и название с ней совпадает: подделанный id не подменит
    выбранную человеком команду.

    Строка — не самостоятельная форма: правила добавления, снятия
    и лимита проверяет формсет, а запись идёт через сервисы членства.
    """

    id = forms.IntegerField(required=False, widget=forms.HiddenInput)
    team_name = forms.CharField(
        label=_("Команда"),
        max_length=300,
        required=False,
        widget=forms.TextInput(
            attrs={"list": "membership-team-options", "autocomplete": "off"}
        ),
        help_text=_("Начните вводить — появятся команды из архива."),
    )
    team_id = forms.IntegerField(required=False, widget=forms.HiddenInput)
    year_from = forms.IntegerField(label=_("С года"), required=False)
    year_to = forms.IntegerField(label=_("По год"), required=False)
    role = forms.ChoiceField(
        label=_("Роль"), choices=Role.choices, initial=Role.PLAYER, required=False
    )
    position_choice = forms.ChoiceField(
        label=_("Позиция"), choices=POSITION_CHOICES, required=False
    )
    position_other = forms.CharField(
        label=_("Другая позиция"), max_length=100, required=False
    )
    DELETE = forms.BooleanField(label=_("Снять"), required=False)

    class Meta:
        model = TeamMembership
        fields = []

    def __init__(
        self,
        *args,
        person,
        user=None,
        photo=None,
        can_edit=False,
        page_url="",
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.person = person
        self.user = user
        self.photo = photo
        self.can_edit = can_edit
        self.page_url = page_url
        # Ненайденное название шаблон выводит ссылкой «Создать команду»:
        # в текст ошибки ссылку не вставить, он экранируется.
        self.unresolved = ""
        self.is_existing = bool(self.instance and self.instance.pk)
        if self.is_existing and not can_edit:
            # Вкладчик снимает своё членство, но не переписывает его:
            # поля убираются до отрисовки, и подделанный POST их не
            # примет.
            for name in list(self.fields):
                if name not in ("id", "DELETE"):
                    del self.fields[name]
            self.initial["id"] = self.instance.pk
            return
        this_year = timezone.now().year
        for name in ("year_from", "year_to"):
            self.fields[name].validators.extend(
                [MinValueValidator(MIN_BIRTH_YEAR), MaxValueValidator(this_year)]
            )
        if not self.is_existing:
            return
        self.initial["id"] = self.instance.pk
        team = self.instance.team
        self.initial.setdefault("team_name", team.full_name)
        self.initial.setdefault("team_id", team.pk)
        self.initial.setdefault("year_from", self.instance.year_from)
        self.initial.setdefault("year_to", self.instance.year_to)
        self.initial.setdefault("role", self.instance.role)
        position = self.instance.position or ""
        if position in POSITION_VALUES:
            self.initial.setdefault("position_choice", position)
        elif position:
            # Значение вне списка не теряется: оно показывается как
            # «другое» с текстом рядом.
            self.initial.setdefault("position_choice", POSITION_OTHER)
            self.initial.setdefault("position_other", position)

    def _post_clean(self):
        """Модель проверяют сервисы: поля строки не совпадают с колонками."""

    @property
    def team_options(self):
        """Подсказки `<datalist>`: те же команды, что найдёт резолв."""
        return [
            team.full_name
            for team in membership_team_options(self.user, self.person, self.photo)
        ]

    @property
    def create_team_url(self):
        """Ссылка «Создать команду» с возвратом на страницу карточки."""
        if not (self.can_edit and self.unresolved):
            return ""
        params = {"name": self.unresolved}
        if self.page_url:
            params["next"] = self.page_url
        return f"{reverse('catalog:team_create')}?{urlencode(params)}"

    @property
    def contributor_team_hint(self):
        """Что делать вкладчику, если команды нет на снимках человека."""
        if self.can_edit or not self.unresolved:
            return ""
        return str(
            _(
                "Команду, которой нет на фотографиях человека, может указать "
                "автор карточки или модератор."
            )
        )

    def has_changed(self):
        if self.is_bound and self.empty_permitted and self._row_is_empty():
            # Пустая строка добавления не обязана заполнять роль: без
            # JavaScript браузер шлёт значение по умолчанию, и оно не
            # должно выглядеть правкой.
            return False
        return super().has_changed()

    def _row_is_empty(self):
        for name in (
            "team_name",
            "team_id",
            "year_from",
            "year_to",
            "position_choice",
            "position_other",
        ):
            value = self.data.get(self.add_prefix(name))
            if value not in (None, ""):
                return False
        return True

    def clean(self):
        cleaned = super().clean()
        if "team_name" not in self.fields:
            return cleaned
        team_name = (cleaned.get("team_name") or "").strip()
        team_id = cleaned.get("team_id")
        year_from = cleaned.get("year_from")
        year_to = cleaned.get("year_to")
        position_choice = cleaned.get("position_choice") or ""
        position_other = (cleaned.get("position_other") or "").strip()
        has_content = any(
            [
                team_name,
                team_id,
                year_from,
                year_to,
                position_choice,
                position_other,
            ]
        )
        if self.is_existing or has_content:
            team = self._resolve_team(team_id, team_name)
            if team is not None:
                cleaned["team"] = team
            elif "team_name" not in self.errors:
                if not team_name:
                    self.add_error("team_name", _("Укажите команду."))
                else:
                    self.unresolved = team_name
                    self.add_error(
                        "team_name",
                        _(
                            "Не удалось найти «%(name)s». Проверьте название. "
                            "Если команду завели недавно, её ещё не опубликовал "
                            "модератор — тогда она появится в списке после "
                            "публикации."
                        )
                        % {"name": team_name},
                    )
        if year_from and year_to and year_to < year_from:
            self.add_error("year_to", _("Год «по» не может быть раньше года «с»."))
        cleaned["role"] = cleaned.get("role") or Role.PLAYER
        if position_choice == POSITION_OTHER:
            position = position_other
        elif position_choice:
            position = position_choice
        else:
            position = position_other
        cleaned["position"] = position
        return cleaned

    def _resolve_team(self, team_id, team_name):
        """Команда строки: скрытый id, если название с ним совпало."""
        if team_id:
            candidate = (
                membership_team_queryset(self.user, self.person, self.photo)
                .filter(pk=team_id)
                .first()
            )
            if (
                candidate is not None
                and team_name
                and team_name.casefold() == candidate.full_name.casefold()
            ):
                return candidate
        if not team_name:
            return None
        return resolve_team(self.user, team_name, self.person, self.photo)


class BaseTeamMembershipFormSet(BaseInlineFormSet):
    """Формсет карьеры: строки членств и две пустые на добавление.

    Полный редактор правит и снимает любые строки, вкладчик — только
    снимает свои и добавляет новые команды с фотографий человека.
    Поэтому выборка существующих строк для вкладчика сужается до тех,
    что он вправе снять, а поля такой строки убирает форма.
    """

    def __init__(self, *args, user=None, photo=None, page_url="", **kwargs):
        kwargs.setdefault("prefix", "memberships")
        self.user = user
        self.photo = photo
        self.page_url = page_url
        self.can_edit = False
        super().__init__(*args, **kwargs)
        self.can_edit = can_edit_person(user, self.instance)

    def get_queryset(self):
        if not hasattr(self, "_queryset"):
            qs = super().get_queryset().select_related("team")
            if not self.can_edit:
                ids = [
                    membership.pk
                    for membership in qs
                    if can_remove_membership(self.user, self.instance, membership)
                ]
                qs = qs.filter(pk__in=ids)
            self._queryset = qs
        return self._queryset

    def add_fields(self, form, index):
        super().add_fields(form, index)
        if self.can_edit or not (form.instance and form.instance.pk):
            return
        # `BaseInlineFormSet` добавляет поле связи после `__init__` формы:
        # вкладчику строка доступна только чекбоксом снятия, и связь ему
        # тоже не поле для правки.
        for name in list(form.fields):
            if name not in ("id", "DELETE"):
                del form.fields[name]

    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        kwargs.update(
            {
                "person": self.instance,
                "user": self.user,
                "photo": self.photo,
                "can_edit": self.can_edit,
                "page_url": self.page_url,
            }
        )
        return kwargs

    def clean(self):
        super().clean()
        person = self.instance
        user = self.user
        deleted = set(self.deleted_forms)
        seen = Counter()
        for form in self.initial_forms:
            if form in deleted or form.has_changed():
                continue
            instance = form.instance
            if instance is None or not instance.pk:
                continue
            seen[(instance.team_id, instance.role, instance.year_from)] += 1

        new_count = 0
        for form in self.forms:
            if form in deleted:
                instance = form.instance
                if (
                    instance is not None
                    and instance.pk
                    and not can_remove_membership(user, person, instance)
                ):
                    form.add_error(
                        "DELETE",
                        _(
                            "Снять команду может автор карточки, модератор "
                            "или тот, кто её указал."
                        ),
                    )
                continue
            if form.errors or not form.has_changed():
                continue
            cleaned = form.cleaned_data
            team = cleaned.get("team")
            if team is None:
                continue
            instance = form.instance
            is_existing = bool(instance and instance.pk)
            if is_existing:
                if not can_edit_person(user, person):
                    form.add_error(
                        None,
                        _(
                            "Эту команду может изменить только автор карточки "
                            "или модератор."
                        ),
                    )
                    continue
            elif not can_add_membership(user, person, team, self.photo):
                form.add_error(
                    "team_name",
                    _("Эту команду может указать только автор карточки или модератор."),
                )
                continue
            key = (team.pk, cleaned.get("role"), cleaned.get("year_from"))
            if seen[key]:
                form.add_error("team_name", _("Такая команда уже указана."))
                continue
            seen[key] += 1
            if not is_existing:
                new_count += 1

        if any(form.errors for form in self.forms if form not in deleted):
            return
        deleted_existing = sum(
            1
            for form in self.forms
            if form in deleted
            and form.instance is not None
            and form.instance.pk
            and form.instance.person_id == person.pk
        )
        remaining = person.memberships.count() - deleted_existing + new_count
        if remaining > MAX_PERSON_MEMBERSHIPS:
            raise forms.ValidationError(
                _("У человека уже максимум команд (%(limit)s).")
                % {"limit": MAX_PERSON_MEMBERSHIPS}
            )

    def save(self):
        """Применить строки через сервисы членства.

        Возвращает счётчики (добавлено, изменено, снято): представление
        по ним решает, что сообщить человеку. Права и дубли проверяет
        `clean()`, а сервисы защищают от гонки и чужой строки.
        """
        person = self.instance
        user = self.user
        added = updated = removed = 0
        deleted = set(self.deleted_forms)
        for form in self.forms:
            if form not in deleted:
                continue
            instance = form.instance
            if instance is None or not instance.pk:
                continue
            if can_remove_membership(user, person, instance):
                if remove_membership(person, instance):
                    removed += 1
        for form in self.forms:
            if form in deleted or form.errors or not form.has_changed():
                continue
            cleaned = form.cleaned_data
            team = cleaned.get("team")
            if team is None:
                continue
            instance = form.instance
            if instance is not None and instance.pk:
                if update_membership(
                    person,
                    instance,
                    team=team,
                    year_from=cleaned.get("year_from"),
                    year_to=cleaned.get("year_to"),
                    role=cleaned.get("role"),
                    position=cleaned.get("position", ""),
                ):
                    updated += 1
            elif can_add_membership(user, person, team, self.photo):
                membership = add_membership(
                    person,
                    team,
                    year_from=cleaned.get("year_from"),
                    year_to=cleaned.get("year_to"),
                    role=cleaned.get("role"),
                    position=cleaned.get("position", ""),
                    user=user,
                )
                if membership is not None:
                    added += 1
        return added, updated, removed


TeamMembershipFormSet = inlineformset_factory(
    Person,
    TeamMembership,
    form=TeamMembershipRowForm,
    formset=BaseTeamMembershipFormSet,
    extra=2,
    can_delete=True,
    fields=[],
)


class PersonMembershipForm(BootstrapFormMixin, forms.Form):
    """Добавление команды и роли в карточку человека.

    Не `ModelForm`: команда вводится названием и резолвится общим
    `resolve_by_name()`, а неоднозначное название не угадывается — команда
    не у того человека хуже пустого поля. Год по умолчанию берётся со
    снимка, если страницу открыли из него: снимок знает год, и человеку
    не нужно вспоминать его отдельно.
    """

    team_name = forms.CharField(
        label=_("Команда"),
        max_length=300,
        widget=forms.TextInput(
            attrs={"list": "membership-team-options", "autocomplete": "off"}
        ),
        help_text=_("Начните вводить — появятся команды из архива."),
    )
    year_from = forms.IntegerField(label=_("С года"), required=False)
    year_to = forms.IntegerField(label=_("По год"), required=False)
    role = forms.ChoiceField(label=_("Роль"), choices=Role.choices)

    def __init__(self, *args, person, user=None, photo=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.person = person
        self.user = user
        self.photo = photo
        if photo is not None and photo.year and not self.is_bound:
            # «С» и «по» одного года дают подпись «в 1994», а не
            # «1994 — 1994»: снимок подтверждает один год.
            self.initial.setdefault("year_from", photo.year)
            self.initial.setdefault("year_to", photo.year)
        this_year = timezone.now().year
        for name in ("year_from", "year_to"):
            self.fields[name].validators.extend(
                [MinValueValidator(MIN_BIRTH_YEAR), MaxValueValidator(this_year)]
            )

    @property
    def team_options(self):
        """Подсказки `<datalist>`: сначала команды с фото человека.

        Список строится из тех же выборок, что резолв и право добавления:
        подсказка чужого черновика привела бы к ошибке «не удалось найти»,
        а команда не с фото — к отказу «другая команда».
        """
        names = [team.full_name for team in person_photo_teams(self.person, self.photo)]
        for team in team_queryset(self.user):
            if team.full_name not in names:
                names.append(team.full_name)
        return names

    def clean(self):
        cleaned_data = super().clean()
        if membership_limit_reached(self.person):
            raise forms.ValidationError(
                _("У человека уже максимум команд (%(limit)s).")
                % {"limit": MAX_PERSON_MEMBERSHIPS}
            )
        value = cleaned_data.get("team_name")
        if value:
            # Человек и снимок передаются в резолв: команду, которую
            # подтверждает снимок, блок принимает даже черновиком, иначе
            # подсказка `<datalist>` предложила бы команду, а сохранение
            # её не нашло.
            team = resolve_team(self.user, value, self.person, self.photo)
            if team is None:
                self.add_error(
                    "team_name",
                    _(
                        "Не удалось найти «%(name)s». Проверьте название. "
                        "Если команду завели недавно, её ещё не опубликовал "
                        "модератор — тогда она появится в списке после "
                        "публикации."
                    )
                    % {"name": value},
                )
            else:
                cleaned_data["team"] = team
        year_from = cleaned_data.get("year_from")
        year_to = cleaned_data.get("year_to")
        if year_from and year_to and year_to < year_from:
            self.add_error("year_to", _("Год «по» не может быть раньше года «с»."))
        return cleaned_data

    def save(self):
        """Создать членство; `None` — такое уже есть.

        Предел проверяет `clean()`: человеку нужно сообщение, а сервис
        на исчерпанном пределе молча возвращает `None`, как и на дубле.
        """
        return add_membership(
            self.person,
            self.cleaned_data.get("team"),
            year_from=self.cleaned_data.get("year_from"),
            year_to=self.cleaned_data.get("year_to"),
            role=self.cleaned_data.get("role"),
            user=self.user,
        )
