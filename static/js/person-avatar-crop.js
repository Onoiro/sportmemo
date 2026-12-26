/* SportMemo — выбор рамки портрета на странице главного фото человека.
 *
 * Рамка — квадрат в координатах `display`, а не кроп самого снимка:
 * витрина карточки показывает квадрат, а фото в архиве остаётся целым.
 * Источник — картинка `display`, поэтому EXIF уже нормализован сервером
 * и `checkOrientation` выключен: вторая нормализация повернула бы кадр.
 *
 * Cropper.js отдаёт `getData()` в пикселях натурального изображения, а не
 * холста, поэтому координаты уже в полном размере `display`. Квадрат
 * с клиента сервер всё равно нормализует сам: здесь он собирается,
 * чтобы человек видел на экране то же, что уйдёт в базу.
 */

(function () {
    "use strict";

    var ROOT = "#person-avatar-crop";
    var IMAGE = "#person-avatar-source";
    var CROP_FIELD = ".person-avatar-crop__form [name='crop_data']";
    var FORM = ".person-avatar-crop__form";

    /* Версия формата `crop_data` повторяет серверную: чужую версию сервер
       считает мусором. */
    var CROP_VERSION = 1;

    var cropper = null;

    function find(selector) {
        return document.querySelector(selector);
    }

    /* Прямоугольник с клиента приводится к квадрату по центру: витрина
       квадратная, и сервер делает то же самое. */
    function squareCrop(data) {
        var side = Math.min(data.width, data.height);
        var x = data.x + Math.floor((data.width - side) / 2);
        var y = data.y + Math.floor((data.height - side) / 2);
        return {
            version: CROP_VERSION,
            x: Math.round(x),
            y: Math.round(y),
            width: Math.round(side),
            height: Math.round(side),
            rotate: 0,
        };
    }

    function applyCurrentCrop() {
        var root = find(ROOT);
        if (!root || !cropper || !cropper.ready) {
            return;
        }
        var raw = root.dataset ? root.dataset.currentCrop || "" : "";
        if (!raw) {
            return;
        }
        var data;
        try {
            data = JSON.parse(raw);
        } catch (error) {
            return;
        }
        if (!data || !data.width || !data.height) {
            return;
        }
        /* Координаты в базе уже квадрат, но старые данные могли быть
           прямоугольными: кропер ждёт квадрат при `aspectRatio: 1`. */
        cropper.setData(squareCrop(data));
    }

    function collectCropData() {
        if (!cropper || !cropper.ready) {
            return "";
        }
        var data = cropper.getData(true);
        if (!data.width || !data.height) {
            return "";
        }
        return JSON.stringify(squareCrop(data));
    }

    function init() {
        var image = find(IMAGE);
        var form = find(FORM);
        if (!image || !form || !window.Cropper) {
            return;
        }
        cropper = new window.Cropper(image, {
            viewMode: 1,
            autoCropArea: 1,
            aspectRatio: 1,
            background: false,
            checkOrientation: false,
            scalable: false,
        });
        image.addEventListener("ready", applyCurrentCrop);
        form.addEventListener("submit", function () {
            var field = find(CROP_FIELD);
            if (field) {
                field.value = collectCropData();
            }
        });
    }

    init();
})();
