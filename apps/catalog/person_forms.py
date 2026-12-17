"""Формы правки и дополнения сведений о человеке.

Полная правка и дополнение живут в одном модуле: они показывают одни и те
же поля, а «что можно менять» решает `person_rules.py`. Своя копия поля
в каждой форме разошлась бы с правилом при первой правке.

`display_name` в форму не входит ни на одной странице: его пересчитывает
`Person.save()` из полного имени, а ручное значение из админки форма
не трогает.
"""

from django import forms
from django.core.validators import MaxValueValidator, MinValueValidator
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import Person, PersonName, Role
from apps.catalog.person_names import (
    MAX_PERSON_NAMES,
    add_person_names,
    can_remove_name,
    new_name_values,
    remove_person_name,
    split_other_names,
)
from apps.catalog.person_rules import contribute_fields
from apps.catalog.person_teams import (
    MAX_PERSON_MEMBERSHIPS,
    add_membership,
    membership_limit_reached,
    person_photo_teams,
    resolve_team,
    team_queryset,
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
