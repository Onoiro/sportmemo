// Минимальное улучшение единой формы человека: кнопка «Добавить команду»
// клонирует шаблон пустой строки карьеры, а выбор позиции «другое»
// открывает текстовое поле. Без скрипта кнопка отправляет форму, и сервер
// добавляет строку сам.
(function () {
    "use strict";

    var OTHER_VALUE = "other";

    function nextIndex(form) {
        var input = form.querySelector('input[name="memberships-TOTAL_FORMS"]');
        if (!input) {
            return null;
        }
        return parseInt(input.value, 10);
    }

    function addRow(form, rows, template) {
        var index = nextIndex(form);
        if (index === null || isNaN(index)) {
            return;
        }
        var html = template.innerHTML.replace(/__prefix__/g, String(index));
        var wrapper = document.createElement("div");
        wrapper.innerHTML = html.trim();
        var clone = wrapper.firstElementChild;
        if (!clone) {
            return;
        }
        clone.querySelectorAll("input, textarea").forEach(function (el) {
            if (el.type === "checkbox") {
                el.checked = false;
            } else if (el.type === "hidden") {
                el.value = "";
            } else {
                el.value = "";
            }
        });
        clone.querySelectorAll("select").forEach(function (el) {
            el.selectedIndex = 0;
        });
        rows.appendChild(clone);
        form.querySelector('input[name="memberships-TOTAL_FORMS"]').value = String(
            index + 1
        );
        syncPosition(clone);
    }

    function syncPosition(row) {
        var checkbox = row.querySelector(
            'input[type="checkbox"][name$="-position_choice"][value="' +
                OTHER_VALUE +
                '"]'
        );
        var other = row.querySelector("[data-position-other]");
        if (!checkbox || !other) {
            return;
        }
        other.hidden = !checkbox.checked;
    }

    function init() {
        var form = document.querySelector("form.person-form");
        if (!form) {
            return;
        }
        var rows = form.querySelector("[data-membership-rows]");
        var template = document.getElementById("membership-row-template");
        if (rows && template) {
            var button = form.querySelector("[data-add-membership-row]");
            if (button) {
                button.addEventListener("click", function (event) {
                    event.preventDefault();
                    addRow(form, rows, template);
                });
            }
        }
        form.querySelectorAll(".membership-row").forEach(function (row) {
            var checkboxes = row.querySelectorAll(
                'input[name$="-position_choice"]'
            );
            if (!checkboxes.length) {
                return;
            }
            checkboxes.forEach(function (checkbox) {
                checkbox.addEventListener("change", function () {
                    syncPosition(row);
                });
            });
            syncPosition(row);
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
