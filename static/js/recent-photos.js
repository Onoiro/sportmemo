/* SportMemo — «Вы недавно смотрели».
 *
 * История просмотров живёт в браузере: `localStorage`, ключ
 * `sportmemo:recent`, не больше 12 записей, без повторов. Сервер её
 * не хранит — это персональные данные, а польза та же: человек находит
 * фото, которое видел на днях, не помня ни года, ни подписи.
 *
 * На странице фото скрипт пишет отметку, на главной — рисует блок.
 * Если списка нет, блок остаётся скрытым: без JavaScript его нет вовсе,
 * и серверная страница от этого не меняется.
 *
 * Подписи выводятся через `textContent`: это текст пользователя,
 * и в разметку он не попадает.
 */

(function () {
    "use strict";

    var KEY = "sportmemo:recent";
    var LIMIT = 12;

    function read() {
        try {
            var raw = window.localStorage.getItem(KEY);
            var list = raw ? JSON.parse(raw) : [];
            return Array.isArray(list) ? list : [];
        } catch (error) {
            return [];
        }
    }

    function write(list) {
        try {
            window.localStorage.setItem(KEY, JSON.stringify(list));
        } catch (error) {
            /* Приватный режим или переполненное хранилище: история —
               не то, ради чего стоит ломать страницу. */
        }
    }

    function remember(marker) {
        var item = {
            pk: marker.dataset.recentPk,
            url: marker.dataset.recentUrl,
            caption: marker.dataset.recentCaption || "",
            thumb: marker.dataset.recentThumb,
        };
        if (!item.pk || !item.url || !item.thumb) {
            return null;
        }
        var list = read().filter(function (entry) {
            return entry && entry.pk !== item.pk;
        });
        list.unshift(item);
        write(list.slice(0, LIMIT));
        return item.pk;
    }

    function card(item) {
        var cell = document.createElement("li");
        cell.className = "recent-photos__item";

        var link = document.createElement("a");
        link.className = "recent-photos__link";
        link.href = item.url;

        var image = document.createElement("img");
        image.className = "recent-photos__image";
        image.src = item.thumb;
        image.alt = item.caption;
        image.loading = "lazy";
        image.decoding = "async";

        link.appendChild(image);
        cell.appendChild(link);
        if (item.caption) {
            var caption = document.createElement("p");
            caption.className = "recent-photos__caption";
            caption.textContent = item.caption;
            cell.appendChild(caption);
        }
        return cell;
    }

    function render(currentPk) {
        var block = document.getElementById("recent-photos");
        var list = block && block.querySelector("[data-recent-list]");
        if (!list) {
            return;
        }
        var items = read().filter(function (item) {
            return item && item.pk && item.url && item.thumb && item.pk !== currentPk;
        });
        if (!items.length) {
            return;
        }
        items.forEach(function (item) {
            list.appendChild(card(item));
        });
        block.hidden = false;
    }

    var marker = document.querySelector("[data-recent-photo]");
    var currentPk = marker ? remember(marker) : null;
    render(currentPk);
})();
