"""Маршруты фотографий: загрузка, правка данных, кабинет, страница фото."""

from django.urls import path

from apps.photos import views

app_name = "photos"

urlpatterns = [
    # `upload` и `mine` объявлены до `photos/<int:pk>/`: порядок здесь
    # для читателя, но он же делает приоритет наших страниц явным — по тому же
    # правилу, что `teams/new/` в каталоге.
    path("photos/upload/", views.photo_upload, name="photo_upload"),
    path("photos/mine/", views.my_photos, name="my_photos"),
    # Помощь с опознанием — список, а не объект: адрес стоит до
    # `photos/<int:pk>/`, иначе общий маршрут перехватил бы его.
    path("photos/identify/", views.identify, name="identify"),
    # `edit` стоит до `photo_detail`: иначе тот перехватил бы адрес
    # и отдал бы страницу фото вместо формы. Уборка из кабинета — там же:
    # свои действия должны стоять рядом и до общего адреса объекта.
    path("photos/<int:pk>/edit/", views.photo_edit, name="photo_edit"),
    # Дополнение пустых сведений — отдельная страница, а не урезанная
    # правка: у неё другое право (любой вошедший) и другой набор полей.
    # Стоит до `photos/<int:pk>/`, как и `edit`.
    path(
        "photos/<int:pk>/contribute/",
        views.photo_contribute,
        name="photo_contribute",
    ),
    # Люди на фото — часть правки данных о снимке, поэтому адреса лежат
    # рядом с `edit` и тоже до `photos/<int:pk>/`.
    path(
        "photos/<int:pk>/people/new/",
        views.photo_person_create,
        name="photo_person_create",
    ),
    path(
        "photos/<int:pk>/people/add/",
        views.photo_person_add,
        name="photo_person_add",
    ),
    path(
        "photos/<int:pk>/people/<int:link_pk>/remove/",
        views.photo_person_remove,
        name="photo_person_remove",
    ),
    # Правка роли и позиции отметки: роль «игрок» по умолчанию неверна
    # для тренера и судьи на том же кадре, а переставлять отметку заново
    # значит терять автора и историю.
    path(
        "photos/<int:pk>/people/<int:link_pk>/edit/",
        views.photo_person_edit,
        name="photo_person_edit",
    ),
    # Команды на фото — рядом с людьми: это тоже действия снимка, и адреса
    # стоят до общего `photos/<int:pk>/`. Связь ищется вместе с фото,
    # поэтому номер связи идёт в адресе.
    path(
        "photos/<int:pk>/teams/add/",
        views.photo_team_add,
        name="photo_team_add",
    ),
    path(
        "photos/<int:pk>/teams/<int:link_pk>/remove/",
        views.photo_team_remove,
        name="photo_team_remove",
    ),
    path(
        "photos/<int:pk>/teams/<int:link_pk>/primary/",
        views.photo_team_primary,
        name="photo_team_primary",
    ),
    # Повторная отправка меняет статус, поэтому POST-адрес стоит рядом
    # с уборкой из кабинета и до общего `photos/<int:pk>/`.
    path(
        "photos/<int:pk>/resubmit/",
        views.photo_resubmit,
        name="photo_resubmit",
    ),
    path("photos/<int:pk>/remove/", views.photo_remove, name="photo_remove"),
    path("photos/<int:pk>/restore/", views.photo_restore, name="photo_restore"),
    path("photos/<int:pk>/", views.photo_detail, name="photo_detail"),
]
