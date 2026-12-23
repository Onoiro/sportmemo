"""Чистые функции амплуа: разбор, нормализация и подпись строки.

Модуль не трогает базу: правило нормализации одно и живёт
в `apps/catalog/positions.py`, поэтому его проверяют отдельно от форм
и страниц.
"""

from apps.catalog.positions import (
    MAX_POSITION_LENGTH,
    normalize_positions,
    positions_label,
    split_positions,
)


class TestSplitPositions:
    def test_none_and_empty_give_nothing(self):
        assert split_positions(None) == []
        assert split_positions("") == []
        assert split_positions("   ") == []
        assert split_positions(", , ") == []

    def test_string_is_split_by_comma(self):
        assert split_positions("pitcher, 3rd base") == ["pitcher", "3rd base"]

    def test_parts_are_stripped(self):
        assert split_positions(" pitcher ,3rd base ") == ["pitcher", "3rd base"]

    def test_sequence_is_split_too(self):
        assert split_positions(["pitcher", "catcher, DH"]) == [
            "pitcher",
            "catcher",
            "DH",
        ]


class TestNormalizePositions:
    def test_empty_value_gives_empty_list(self):
        assert normalize_positions("") == []
        assert normalize_positions(None) == []

    def test_known_positions_go_in_choice_order(self):
        assert normalize_positions("3rd base, pitcher") == ["pitcher", "3rd base"]

    def test_duplicates_are_removed(self):
        assert normalize_positions("pitcher, pitcher, Pitcher") == ["pitcher"]

    def test_case_is_canonical(self):
        assert normalize_positions("PITCHER, dh") == ["pitcher", "DH"]

    def test_unknown_positions_follow_known_in_input_order(self):
        assert normalize_positions("капитан, pitcher, ветеран") == [
            "pitcher",
            "капитан",
            "ветеран",
        ]

    def test_commas_inside_string_are_separators(self):
        assert normalize_positions("капитан, ветеран") == ["капитан", "ветеран"]

    def test_blank_parts_are_dropped(self):
        assert normalize_positions(" , pitcher,  , ") == ["pitcher"]


class TestPositionsLabel:
    def test_empty_gives_empty_string(self):
        assert positions_label("") == ""
        assert positions_label(None) == ""

    def test_values_are_joined_by_comma_space(self):
        assert positions_label(["3rd base", "pitcher"]) == "pitcher, 3rd base"

    def test_unknown_values_are_kept(self):
        assert positions_label("капитан, pitcher") == "pitcher, капитан"

    def test_long_string_is_cut_to_limit(self):
        value = ", ".join(f"позиция номер {index}" for index in range(40))

        label = positions_label(value)

        assert len(label) <= MAX_POSITION_LENGTH
        assert label.startswith("позиция номер 0")
        assert "позиция номер 39" not in label
