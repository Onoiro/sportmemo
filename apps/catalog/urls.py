"""Маршруты каталога: команды, события и люди."""

from django.urls import path

from apps.catalog import views

app_name = "catalog"

urlpatterns = [
    # Списки объявлены до детальных маршрутов: иначе `<uslug:slug>`
    # перехватил бы адрес `teams/` и `events/`. Конвертер `uslug`
    # (apps/core/converters.py) вместо стандартного `<slug:...>`:
    # slug'и хранятся с кириллицей.
    path("teams/", views.team_list, name="team_list"),
    # `new` и `mine` объявлены до `<uslug:slug>`: конвертер `uslug`
    # пропускает любые буквы и дефисы, поэтому перехватил бы оба адреса
    # и увёл их в `team_detail`.
    path("teams/new/", views.team_create, name="team_create"),
    path("teams/mine/", views.my_teams, name="my_teams"),
    path("teams/<uslug:slug>/", views.team_detail, name="team_detail"),
    path("teams/<uslug:slug>/edit/", views.team_update, name="team_update"),
    path("events/", views.event_list, name="event_list"),
    # `new` и `mine` объявлены до `<uslug:slug>` — по тому же правилу,
    # что у команд: конвертер пропускает любые буквы и дефисы.
    path("events/new/", views.event_create, name="event_create"),
    path("events/mine/", views.my_events, name="my_events"),
    path("events/<uslug:slug>/", views.event_detail, name="event_detail"),
    path("events/<uslug:slug>/edit/", views.event_update, name="event_update"),
    # Список и `new` объявлены до `<uslug:slug>`: конвертер `uslug`
    # пропускает любые буквы и дефисы и иначе перехватил бы оба адреса.
    path("people/", views.person_list, name="person_list"),
    path("people/new/", views.person_create, name="person_create"),
    path("people/<uslug:slug>/", views.person_detail, name="person_detail"),
    # Рамка портрета: квадрат из главного фото для витрины карточки.
    # Стоит после страницы человека и не пересекается с `claim/` и `edit/`.
    path(
        "people/<uslug:slug>/avatar/",
        views.person_avatar_crop,
        name="person_avatar_crop",
    ),
    path("people/<uslug:slug>/edit/", views.person_update, name="person_update"),
    # Заявка «Это я»: GET — страница подтверждения с объяснением и формой,
    # POST — отправка. Аноним уходит на вход с возвратом на эту страницу,
    # а она открывается после входа — петли нет. Адрес стоит после
    # страницы человека.
    path("people/<uslug:slug>/claim/", views.person_claim, name="person_claim"),
    # Старый адрес дополнения: единая страница одна, а редирект
    # сохраняет ссылки из писем и закладки.
    path(
        "people/<uslug:slug>/contribute/",
        views.person_contribute,
        name="person_contribute",
    ),
    # Главное фото ставится с блока людей на правке или дополнении снимка:
    # витрину карточки меняет автор, модератор или доверенный, а не любой
    # вкладчик, поэтому адрес свой, с человеком и снимком.
    path(
        "people/<uslug:slug>/avatar/<int:pk>/",
        views.person_avatar_set,
        name="person_avatar_set",
    ),
]
