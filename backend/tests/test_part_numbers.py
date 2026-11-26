"""Номера деталей в заявке сверяются с текстом страниц руководства."""

from mechanic.agent.part_numbers import part_numbers, unknown_part_numbers

PAGE = "Свеча зажигания 409060.3707000 (А14ВРМ). Фильтр масляный 2101-1012005 –\nпрокладка 5340.1201010 - 43"


def test_designations_are_found_and_norms_are_not() -> None:
    assert part_numbers("Свеча 409060.3707000, фильтр 236-1007015") == ["409060.3707000", "236-1007015"]
    # Нормы и диапазоны — не номера деталей.
    assert part_numbers("зазор 0,25-0,30 мм, момент 118-147 Н·м, 2100 об/мин") == []


def test_number_from_page_passes() -> None:
    parts = ["Свеча зажигания 409060.3707000", "Прокладка 5340.1201010-43", "Хомут шланга"]
    assert unknown_part_numbers(parts, PAGE) == []


def test_invented_number_is_caught() -> None:
    assert unknown_part_numbers(["Свеча зажигания 409060.3707001"], PAGE) == ["409060.3707001"]
