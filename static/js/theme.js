/* SportMemo — переключатели оформления и режима.
 *
 * Оси две, и они независимы:
 *   sportmemo-style — оформление: sepia | baseball (класс на <html>);
 *   sportmemo-theme — режим: light | dark (data-bs-theme, штатный Bootstrap).
 * Значения "sepia" и "dark" остались от старой схемы с одним тумблером:
 * "sepia" читается как режим light, "dark" — как режим dark.
 * Этот же выбор повторяет инлайн-скрипт в <head>, чтобы не было мигания.
 */

(function () {
    "use strict";

    var MODE_KEY = "sportmemo-theme";
    var STYLE_KEY = "sportmemo-style";

    function read(key) {
        try {
            return window.localStorage.getItem(key);
        } catch (error) {
            return null;
        }
    }

    function write(key, value) {
        try {
            window.localStorage.setItem(key, value);
        } catch (error) {
            /* приватный режим: выбор работает до перезагрузки */
        }
    }

    function currentMode() {
        return document.documentElement.getAttribute("data-bs-theme") === "dark"
            ? "dark"
            : "light";
    }

    function currentStyle() {
        return document.documentElement.classList.contains("theme-baseball")
            ? "baseball"
            : "sepia";
    }

    function setMode(mode) {
        document.documentElement.setAttribute("data-bs-theme", mode);
    }

    function setStyle(style) {
        var root = document.documentElement;
        root.classList.toggle("theme-sepia", style === "sepia");
        root.classList.toggle("theme-baseball", style === "baseball");
    }

    function apply() {
        var mode = currentMode();
        var style = currentStyle();

        setMode(mode);
        setStyle(style);

        document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
            var icon = button.querySelector("[data-theme-toggle-icon]");
            if (icon) {
                icon.className = mode === "dark"
                    ? "bi bi-sun"
                    : "bi bi-moon-stars";
            }
            button.setAttribute("aria-pressed", mode === "dark" ? "true" : "false");
        });

        document.querySelectorAll("[data-style-toggle]").forEach(function (button) {
            /* Значков два: у каждого своё имя темы. Показываем тот, что
               совпал, остальным ставим `hidden`. Классы не переписываем:
               у сепии инлайн-SVG, у бейсбола маска на `span`. */
            button.querySelectorAll("[data-style-toggle-icon]").forEach(function (icon) {
                /* Свойство `hidden` есть только у HTML-элементов, а значок
                   сепии — SVG: атрибут работает у обоих. */
                if (icon.getAttribute("data-style-toggle-icon") === style) {
                    icon.removeAttribute("hidden");
                } else {
                    icon.setAttribute("hidden", "");
                }
            });
            button.setAttribute("aria-pressed", style === "baseball" ? "true" : "false");
        });
    }

    function toggleMode() {
        var next = currentMode() === "dark" ? "light" : "dark";
        write(MODE_KEY, next);
        setMode(next);
        apply();
    }

    function toggleStyle() {
        var next = currentStyle() === "baseball" ? "sepia" : "baseball";
        write(STYLE_KEY, next);
        setStyle(next);
        apply();
    }

    function init() {
        apply();

        document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
            button.addEventListener("click", toggleMode);
        });
        document.querySelectorAll("[data-style-toggle]").forEach(function (button) {
            button.addEventListener("click", toggleStyle);
        });

        if (window.matchMedia) {
            var query = window.matchMedia("(prefers-color-scheme: dark)");
            query.addEventListener("change", function (event) {
                if (read(MODE_KEY)) {
                    return; /* выбор пользователя важнее системного */
                }
                setMode(event.matches ? "dark" : "light");
                apply();
            });
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
