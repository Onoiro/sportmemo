// Минимальное улучшение единой формы человека: кнопка «+ ещё команда»
// клонирует пустую строку формсета, а выбор позиции «другое» открывает
// текстовое поле. Без скрипта форма тоже отправляется: пустые строки
// уже есть в разметке, а поле «другое» видно всегда.
(function () {
    "use strict";

    var OTHER_VALUE = "other";

    function fieldName(index, name) {
        return "memberships-" + index + "-" + name;
    }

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
        var clone = template.cloneNode(true);
        var oldIndex = clone.getAttribute("data-form-index") || "0";
        clone.setAttribute("data-form-index", String(index));
        clone.querySelectorAll("input, select, textarea, label").forEach(function (el) {
            ["name", "id", "for"].forEach(function (attr) {
                var value = el.getAttribute(attr);
                if (value && value.indexOf("memberships-" + oldIndex + "-") === 0) {
                    el.setAttribute(
                        attr,
                        value.replace(
                            "memberships-" + oldIndex + "-",
                            "memberships-" + index + "-"
                        )
                    );
                }
            });
        });
        clone.querySelectorAll("input, textarea").forEach(function (el) {
            if (el.type === "hidden" || el.type === "checkbox") {
                el.checked = false;
                if (el.type === "hidden") {
                    el.value = "";
                }
            } else if (el.tagName === "SELECT") {
                el.selectedIndex = 0;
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
        var select = row.querySelector('select[name$="-position_choice"]');
        var other = row.querySelector('[data-position-other]');
        if (!select || !other) {
            return;
        }
        other.hidden = select.value !== OTHER_VALUE;
    }

    function init() {
        var form = document.querySelector("form.person-form");
        if (!form) {
            return;
        }
        var rows = form.querySelector("[data-membership-rows]");
        if (rows) {
            var template = rows.querySelector(".membership-row:last-child");
            var button = form.querySelector("[data-add-membership-row]");
            if (template && button) {
                button.addEventListener("click", function () {
                    addRow(form, rows, template);
                });
            }
        }
        form.querySelectorAll(".membership-row").forEach(function (row) {
            var select = row.querySelector('select[name$="-position_choice"]');
            if (!select) {
                return;
            }
            select.addEventListener("change", function () {
                syncPosition(row);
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
