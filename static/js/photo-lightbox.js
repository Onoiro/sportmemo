/* SportMemo — лайтбокс страницы фото.
 *
 * Ссылка вокруг картинки работает без JavaScript: она ведёт на публичную
 * версию `display` (2048 px). Здесь только удобный просмотр: нативный
 * `<dialog>` даёт фокус, Esc и подложку, а скрипт добавляет зум.
 *
 * Предел зума — натуральный размер картинки, но не больше 4×: увеличивать
 * сильнее значит показывать мыло. На мелком снимке зум просто не работает.
 *
 * Тексты в разметке, а не здесь: строки интерфейса остаются в gettext.
 */

(function () {
    "use strict";

    var MAX_ZOOM = 4;
    var MIN_ZOOM = 1;

    var dialog = document.getElementById("photo-lightbox");
    if (!dialog) {
        return;
    }

    var stage = dialog.querySelector("[data-stage]");
    var image = dialog.querySelector("[data-image]");
    var caption = dialog.querySelector("[data-caption]");

    var scale = MIN_ZOOM;
    var maxScale = MAX_ZOOM;
    var offsetX = 0;
    var offsetY = 0;
    var dragStart = null;
    var pinchStart = null;

    function apply() {
        image.style.transform =
            "translate(" + offsetX + "px, " + offsetY + "px) " +
            "scale(" + scale + ")";
        image.classList.toggle("photo-lightbox__image--zoomed", scale > MIN_ZOOM);
    }

    function reset() {
        scale = MIN_ZOOM;
        offsetX = 0;
        offsetY = 0;
        apply();
    }

    /* Натуральный размер узнаём после загрузки: до неё `naturalWidth` = 0,
     * а до отрисовки нельзя посчитать, во сколько раз картинка уменьшена. */
    function updateLimits() {
        if (!image.naturalWidth) {
            return;
        }
        image.style.transform = "none";
        var rect = image.getBoundingClientRect();
        if (!rect.width) {
            return;
        }
        var natural = image.naturalWidth / rect.width;
        maxScale = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, natural));
        apply();
    }

    function zoomBy(factor) {
        var next = Math.min(maxScale, Math.max(MIN_ZOOM, scale * factor));
        if (next === scale) {
            return;
        }
        scale = next;
        if (scale === MIN_ZOOM) {
            offsetX = 0;
            offsetY = 0;
        }
        apply();
    }

    function open(link) {
        var source = link.dataset.zoomSrc;
        var preview = link.dataset.zoomPreview;
        if (!source) {
            return;
        }
        caption.textContent = link.dataset.zoomCaption || "";
        var thumb = link.querySelector("img");
        image.alt = thumb ? thumb.alt : "";
        reset();
        /* Превью показывается сразу, полная версия подменяет его, когда
         * загрузится: иначе на медленной сети лайтбокс пустой. */
        image.src = preview || source;
        updateLimits();
        if (preview && preview !== source) {
            var full = new Image();
            full.onload = function () {
                image.src = source;
                updateLimits();
            };
            full.src = source;
        }
        document.body.classList.add("photo-lightbox-open");
        dialog.showModal();
        dialog.querySelector("[data-close]").focus();
    }

    function close() {
        dialog.close();
        document.body.classList.remove("photo-lightbox-open");
        reset();
        image.removeAttribute("src");
    }

    document.addEventListener("click", function (event) {
        var link = event.target.closest && event.target.closest("[data-photo-zoom]");
        if (!link) {
            return;
        }
        event.preventDefault();
        open(link);
    });

    dialog.addEventListener("click", function (event) {
        if (event.target === dialog || event.target === stage) {
            close();
        }
    });

    dialog.addEventListener("close", function () {
        document.body.classList.remove("photo-lightbox-open");
        reset();
        image.removeAttribute("src");
    });

    dialog.addEventListener("keydown", function (event) {
        if (event.key === "+" || event.key === "=") {
            event.preventDefault();
            zoomBy(1.5);
        } else if (event.key === "-") {
            event.preventDefault();
            zoomBy(1 / 1.5);
        } else if (event.key === "0") {
            event.preventDefault();
            reset();
        }
    });

    dialog.querySelector("[data-zoom-in]").addEventListener("click", function () {
        zoomBy(1.5);
    });
    dialog.querySelector("[data-zoom-out]").addEventListener("click", function () {
        zoomBy(1 / 1.5);
    });
    dialog.querySelector("[data-zoom-reset]").addEventListener("click", reset);
    dialog.querySelector("[data-close]").addEventListener("click", close);

    image.addEventListener("load", updateLimits);

    image.addEventListener("dblclick", function (event) {
        event.preventDefault();
        if (scale > MIN_ZOOM) {
            reset();
        } else {
            zoomBy(Math.min(2, maxScale));
        }
    });

    image.addEventListener("wheel", function (event) {
        if (maxScale <= MIN_ZOOM) {
            return;
        }
        event.preventDefault();
        zoomBy(event.deltaY < 0 ? 1.2 : 1 / 1.2);
    }, { passive: false });

    image.addEventListener("pointerdown", function (event) {
        if (scale <= MIN_ZOOM) {
            return;
        }
        dragStart = {
            x: event.clientX,
            y: event.clientY,
            offsetX: offsetX,
            offsetY: offsetY,
        };
        image.setPointerCapture(event.pointerId);
        image.classList.add("photo-lightbox__image--dragging");
    });

    image.addEventListener("pointermove", function (event) {
        if (!dragStart) {
            return;
        }
        offsetX = dragStart.offsetX + (event.clientX - dragStart.x);
        offsetY = dragStart.offsetY + (event.clientY - dragStart.y);
        apply();
    });

    function endDrag() {
        dragStart = null;
        image.classList.remove("photo-lightbox__image--dragging");
    }

    image.addEventListener("pointerup", endDrag);
    image.addEventListener("pointercancel", endDrag);

    /* Pinch на телефоне: два пальца меняют масштаб, один — перетаскивают. */
    stage.addEventListener("touchstart", function (event) {
        if (event.touches.length !== 2) {
            return;
        }
        pinchStart = {
            distance: Math.hypot(
                event.touches[0].clientX - event.touches[1].clientX,
                event.touches[0].clientY - event.touches[1].clientY
            ),
            scale: scale,
        };
    }, { passive: true });

    stage.addEventListener("touchmove", function (event) {
        if (!pinchStart || event.touches.length !== 2) {
            return;
        }
        event.preventDefault();
        var distance = Math.hypot(
            event.touches[0].clientX - event.touches[1].clientX,
            event.touches[0].clientY - event.touches[1].clientY
        );
        if (!pinchStart.distance) {
            return;
        }
        scale = Math.min(
            maxScale,
            Math.max(MIN_ZOOM, pinchStart.scale * (distance / pinchStart.distance))
        );
        if (scale === MIN_ZOOM) {
            offsetX = 0;
            offsetY = 0;
        }
        apply();
    }, { passive: false });

    stage.addEventListener("touchend", function (event) {
        if (event.touches.length < 2) {
            pinchStart = null;
        }
    });
})();
