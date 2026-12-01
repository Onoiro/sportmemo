/* SportMemo — перелистывание цифр на табло главной.
 *
 * Блок `.archive-stats` появляется во вьюпорте один раз: цифры «встают
 * на место», как на механическом табло. Это единственная анимация,
 * которой нужен скрипт, — всё остальное делает CSS.
 *
 * Почему скрытие включается скриптом, а не стоит в стилях:
 * без JavaScript цифры обязаны быть видны. Класс `--armed` ставится
 * до первой отрисовки (скрипт подключён в конце body) и снимается
 * по таймауту, если наблюдатель не сработал. Иначе сломанный
 * IntersectionObserver оставил бы пустое табло.
 */

(function () {
    "use strict";

    var ARMED = "archive-stats--armed";
    var ROLLED = "archive-stats--rolled";
    var FALLBACK_MS = 3000;

    function reveal(board) {
        board.classList.remove(ARMED);
        board.classList.add(ROLLED);
    }

    function init() {
        var board = document.querySelector("[data-scoreboard]");
        if (!board) {
            return;
        }

        var reduceMotion = window.matchMedia
            && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (reduceMotion || !("IntersectionObserver" in window)) {
            return;
        }

        board.classList.add(ARMED);

        var timer = window.setTimeout(function () {
            reveal(board);
        }, FALLBACK_MS);

        var observer = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (!entry.isIntersecting) {
                    return;
                }
                window.clearTimeout(timer);
                reveal(board);
                observer.disconnect();
            });
        }, { threshold: 0.4 });

        observer.observe(board);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
