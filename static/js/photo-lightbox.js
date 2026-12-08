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
    /* Базовые размеры и центр картинки при масштабе 1: от них считается
     * зум к точке и границы сдвига. Меняются только при загрузке картинки
     * и изменении окна, а не на каждом движении. */
    var baseWidth = 0;
    var baseHeight = 0;
    var baseCenterX = 0;
    var baseCenterY = 0;
    var dragStart = null;
    var pinchStart = null;

    /* Видимая площадь сцены без внутренних отступов: картинка не должна
     * уезжать за неё, иначе вокруг появляются пустые полосы. */
    function stageContentSize() {
        var style = window.getComputedStyle(stage);
        return {
            width:
                stage.clientWidth -
                parseFloat(style.paddingLeft) -
                parseFloat(style.paddingRight),
            height:
                stage.clientHeight -
                parseFloat(style.paddingTop) -
                parseFloat(style.paddingBottom),
        };
    }

    function maxOffsets() {
        var area = stageContentSize();
        return {
            x: Math.max(0, (baseWidth * scale - area.width) / 2),
            y: Math.max(0, (baseHeight * scale - area.height) / 2),
        };
    }

    function canPan() {
        if (scale <= MIN_ZOOM) {
            return false;
        }
        var max = maxOffsets();
        return max.x > 0 || max.y > 0;
    }

    function clampOffsets() {
        var max = maxOffsets();
        offsetX = Math.min(max.x, Math.max(-max.x, offsetX));
        offsetY = Math.min(max.y, Math.max(-max.y, offsetY));
    }

    function apply() {
        clampOffsets();
        image.style.transform =
            "translate(" + offsetX + "px, " + offsetY + "px) " +
            "scale(" + scale + ")";
        image.classList.toggle("photo-lightbox__image--zoomed", canPan());
    }

    function reset() {
        scale = MIN_ZOOM;
        offsetX = 0;
        offsetY = 0;
        apply();
    }

    /* Натуральный размер узнаём после загрузки: до неё `naturalWidth` = 0,
     * а до отрисовки нельзя посчитать, во сколько раз картинка уменьшена.
     * Масштаб не сбрасывается: полная версия подменяет превью уже
     * увеличенной, и человек не теряет место, которое рассматривал. */
    function updateLimits() {
        if (!image.naturalWidth) {
            return;
        }
        image.style.transform = "none";
        var rect = image.getBoundingClientRect();
        if (!rect.width) {
            return;
        }
        baseWidth = rect.width;
        baseHeight = rect.height;
        baseCenterX = rect.left + rect.width / 2;
        baseCenterY = rect.top + rect.height / 2;
        var natural = image.naturalWidth / rect.width;
        maxScale = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, natural));
        if (scale > maxScale) {
            scale = maxScale;
        }
        apply();
    }

    /* Зум к точке: точка под курсором или пальцем остаётся на месте.
     * Координаты экранные; без них масштабируем вокруг центра картинки. */
    function zoomTo(next, clientX, clientY) {
        next = Math.min(maxScale, Math.max(MIN_ZOOM, next));
        if (next === scale) {
            return;
        }
        var cx = (clientX === undefined ? baseCenterX : clientX) - baseCenterX;
        var cy = (clientY === undefined ? baseCenterY : clientY) - baseCenterY;
        var ratio = next / scale;
        offsetX = cx - ratio * (cx - offsetX);
        offsetY = cy - ratio * (cy - offsetY);
        scale = next;
        if (scale === MIN_ZOOM) {
            offsetX = 0;
            offsetY = 0;
        }
        apply();
    }

    function zoomBy(factor, clientX, clientY) {
        zoomTo(scale * factor, clientX, clientY);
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

    /* Нативный HTML5 drag обрывает перетаскивание через несколько пикселей:
     * браузер начинает тянуть картинку как файл и шлёт `pointercancel`.
     * `draggable` выключен и в разметке, а здесь — вторая защита. */
    image.draggable = false;
    image.addEventListener("dragstart", function (event) {
        event.preventDefault();
    });

    image.addEventListener("dblclick", function (event) {
        event.preventDefault();
        if (scale > MIN_ZOOM) {
            reset();
        } else {
            zoomTo(Math.min(2, maxScale), event.clientX, event.clientY);
        }
    });

    image.addEventListener("wheel", function (event) {
        if (maxScale <= MIN_ZOOM) {
            return;
        }
        event.preventDefault();
        zoomBy(event.deltaY < 0 ? 1.2 : 1 / 1.2, event.clientX, event.clientY);
    }, { passive: false });

    image.addEventListener("pointerdown", function (event) {
        /* Только основной указатель: второй палец — это pinch, и он
         * не должен превращаться во второй drag. */
        if (!event.isPrimary || event.button !== 0 || !canPan()) {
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

    /* Pinch на телефоне: два пальца меняют масштаб вокруг середины между
     * ними, один — перетаскивают. */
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
        var middleX = (event.touches[0].clientX + event.touches[1].clientX) / 2;
        var middleY = (event.touches[0].clientY + event.touches[1].clientY) / 2;
        zoomTo(
            pinchStart.scale * (distance / pinchStart.distance),
            middleX,
            middleY
        );
    }, { passive: false });

    stage.addEventListener("touchend", function (event) {
        if (event.touches.length < 2) {
            pinchStart = null;
        }
    });

    window.addEventListener("resize", updateLimits);
})();
