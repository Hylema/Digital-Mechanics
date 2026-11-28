"""Раздел фрагмента: заголовки руководства по оформлению, по нумерации и по колонтитулам, нарезка страницы.
PDF не нужен."""

import pytest

from mechanic.manuals import headings
from mechanic.manuals.headings import DocumentStyles, HeadingSource, LineStyle, document_sections, line_key
from mechanic.manuals.records import chunk_ranges, contextual
from mechanic.manuals.parsing import ParsedPage

BODY = LineStyle(size=10.0, bold=False)
BOLD = LineStyle(size=10.0, bold=True)
CHAPTER = LineStyle(size=14.0, bold=True)


def styled_document(pages: list[list[tuple[str, LineStyle]]]) -> tuple[list[ParsedPage], DocumentStyles]:
    parsed = [
        ParsedPage(page=number, text="\n".join(text for text, _style in lines))
        for number, lines in enumerate(pages, start=1)
    ]
    styles = DocumentStyles(
        pages=[{line_key(text): style for text, style in lines} for lines in pages], body_size=BODY.size,
    )
    return parsed, styles


@pytest.fixture
def few_headings_are_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    """В настоящем руководстве оформленных строк сотни; в коротком примере их несколько."""
    monkeypatch.setattr(headings, "MIN_STYLED_LINES", 1)


@pytest.mark.usefixtures("few_headings_are_enough")
def test_table_continuation_keeps_fault_name_and_skips_repeated_header() -> None:
    header = ("Причина неисправности Метод устранения", BOLD)
    pages, styles = styled_document([
        [
            ("ВОЗМОЖНЫЕ НЕИСПРАВНОСТИ", CHAPTER),
            header,
            ("Двигатель перегревается", BOLD),
            ("Засорение радиатора Промыть радиатор", BODY),
        ],
        [
            ("Продолжение таблицы 3", BOLD),
            header,
            ("Прогорание прокладки головки Заменить прокладку", BODY),
            ("Повышенный расход масла", BOLD),
            ("Износ поршневых колец Заменить кольца", BODY),
        ],
        [
            header,
            ("РЕМОНТ ДВИГАТЕЛЯ", CHAPTER),
            ("Разборку начинают со снятия навесного оборудования", BODY),
        ],
    ])
    sections = document_sections(pages, styles)

    assert sections.found_by == HeadingSource.STYLE
    # Оглавление: заголовки по порядку со своими страницами.
    assert [(entry.page, entry.heading) for entry in sections.entries] == [
        (1, "ВОЗМОЖНЫЕ НЕИСПРАВНОСТИ"), (1, "Двигатель перегревается"), (2, "Повышенный расход масла"),
        (3, "РЕМОНТ ДВИГАТЕЛЯ"),
    ]
    # Продолжение таблицы на следующей странице: шапка и «Продолжение таблицы» заголовками не стали.
    assert sections.lines[1][2] == "Двигатель перегревается"
    assert sections.lines[1][4] == "Повышенный расход масла"
    assert sections.lines[2][2] == "РЕМОНТ ДВИГАТЕЛЯ"


@pytest.mark.usefixtures("few_headings_are_enough")
def test_title_page_and_emphasized_phrases_are_not_headings() -> None:
    pages, styles = styled_document([
        [("ДВИГАТЕЛИ ЯМЗ", LineStyle(size=32.0, bold=True)), ("Руководство по эксплуатации", CHAPTER)],
        [("ОБЩИЕ СВЕДЕНИЯ", CHAPTER), ("Для замены фильтрующего элемента необходимо:", BOLD), ("снять крышку", BODY)],
        [
            ("ТЕХНИЧЕСКОЕ ОБСЛУЖИВАНИЕ", CHAPTER),
            ("Внимание! Не допускается работа без термостата.", BOLD),
            ("Термостат поддерживает температуру", BODY),
        ],
    ])
    sections = document_sections(pages, styles)
    # Оформление только титульного листа не даёт заголовков.
    assert sections.lines[0] == ["", ""]
    assert sections.lines[1][2] == "ОБЩИЕ СВЕДЕНИЯ"
    assert sections.lines[2][2] == "ТЕХНИЧЕСКОЕ ОБСЛУЖИВАНИЕ"


@pytest.mark.usefixtures("few_headings_are_enough")
def test_recognized_page_keeps_chain_of_previous_pages() -> None:
    pages, styles = styled_document([
        [("СИСТЕМА ОХЛАЖДЕНИЯ", CHAPTER), ("Термостат", BOLD), ("о термостате", BODY)],
        [("СИСТЕМА ПИТАНИЯ", CHAPTER), ("Топливный насос", BOLD), ("о насосе", BODY)],
        [("СИСТЕМА СМАЗКИ", CHAPTER), ("о смазке", BODY)],
    ])
    # У распознанной страницы оформления нет: её заголовок не узнать, действует заголовок прошлой.
    pages[2] = pages[2].model_copy(update={"ocr": True})
    assert document_sections(pages, styles).lines[2] == ["Топливный насос"] * 2


def test_without_styles_headings_come_from_section_numbers() -> None:
    lines = [
        ["1 Общие сведения", "1.1 Назначение двигателей", "1.1.1 Двигатели предназначены для установки"],
        ["5 Шероховатость по ГОСТ 2789-73 не должна быть более:", "текст"],
        ["2 Технические требования на ремонт", "2.1 Основные термины и определения", "текст"],
    ]
    pages = [ParsedPage(page=number, text="\n".join(page)) for number, page in enumerate(lines, start=1)]
    sections = document_sections(pages, DocumentStyles(pages=[{} for _page in pages], body_size=14.0))

    assert sections.found_by == HeadingSource.NUMBERING
    assert sections.lines[0][2] == "1.1 Назначение двигателей"
    # Пронумерованная строка таблицы — не раздел: раздел 1.1 продолжается.
    assert sections.lines[1][1] == "1.1 Назначение двигателей"
    assert sections.lines[2][2] == "2.1 Основные термины и определения"


@pytest.mark.usefixtures("few_headings_are_enough")
def test_chunk_takes_heading_of_its_first_text_line() -> None:
    header = ("Причина Способ устранения", BOLD)
    pages, styles = styled_document([
        [("ЗАПУСК", CHAPTER), header, ("Двигатель не пускается", BOLD), ("Нет топлива Залить топливо", BODY)],
        [("17", BODY), header, ("Засорён фильтр Заменить фильтр", BODY), ("Двигатель дымит", BOLD), ("о дыме", BODY)],
        [("18", BODY), header, ("ОБКАТКА", CHAPTER), ("Первые 50 часов", BODY)],
    ])
    sections = document_sections(pages, styles)
    # Номер страницы и шапка таблицы пропускаются: продолжение таблицы — под прошлой неисправностью.
    assert sections.chunk_section(1, 0, 5) == "Двигатель не пускается"
    # Фрагмент, начатый заголовком вверху страницы, получает этот заголовок, а не заголовок прошлой страницы.
    assert sections.chunk_section(2, 0, 4) == "ОБКАТКА"


def test_chunks_overlap_by_whole_lines() -> None:
    assert chunk_ranges(["б" * 150] * 12) == [(0, 8), (7, 12)]
    assert chunk_ranges(["короткая страница"]) == [(0, 1)]


def test_section_and_table_go_above_the_text_once() -> None:
    assert contextual(["СИСТЕМА СМАЗКИ"], "текст") == "СИСТЕМА СМАЗКИ\nтекст"
    assert contextual(["СИСТЕМА СМАЗКИ", "Таблица 3. Моменты затяжки"], "текст") == (
        "СИСТЕМА СМАЗКИ · Таблица 3. Моменты затяжки\nтекст"
    )
    assert contextual(["", ""], "текст") == "текст"
    # Страница модуля начинается с его названия: раздел не повторяется.
    assert contextual(["Снятие гильз цилиндров"], "Снятие гильз цилиндров\nтекст") == "Снятие гильз цилиндров\nтекст"


def test_table_rows_are_not_numbered_sections() -> None:
    """Строка карты дефектации «4 Износ канавок поршня: Набор щупов - - «» — не раздел 4: иначе
    настоящий раздел «4 Сборка» после неё отбрасывался бы как идущий не по порядку."""
    lines = [
        ["1 Общие сведения", "текст", "2 Технические требования на ремонт", "текст", "3 Карты дефектации", "текст"],
        ["4 Износ канавок поршня: Набор щупов - - «", "6 Срыв резьбы не более од - Осмотр - - - Калибровать"],
        ["4 Сборка основных сборочных единиц двигателя", "текст", "4.1 Блок цилиндров", "текст"],
        ["4.2 Головка цилиндров с коллекторами", "текст"],
    ]
    pages = [ParsedPage(page=number, text="\n".join(page)) for number, page in enumerate(lines, start=1)]
    sections = document_sections(pages, DocumentStyles(pages=[{} for _page in pages], body_size=14.0))
    assert [entry.heading for entry in sections.entries] == [
        "1 Общие сведения", "2 Технические требования на ремонт", "3 Карты дефектации",
        "4 Сборка основных сборочных единиц двигателя", "4.1 Блок цилиндров", "4.2 Головка цилиндров с коллекторами",
    ]


def test_running_heads_are_sections() -> None:
    """Руководство из модулей данных: каждая страница начинается с названия своего модуля."""
    lines = [
        ["Снятие натяжников ремня привода вентилятора и ремня привода", "агрегатов", "Снятие натяжников ремня "
         "привода вентилятора и ремня привода", "агрегатов", "1 Ослабить ремень"],
        ["Снятие натяжников ремня привода вентилятора и ремня привода", "агрегатов", "2 Снять натяжник"],
        ["Снятие гильз цилиндров", "Снятие гильз цилиндров", "Вспомогательное оборудование"],
        ["Снятие гильз цилиндров", "полной массой текст, начатый со строчной", "3"],
        ["Регулировка тепловых зазоров", "Регулировка тепловых зазоров", "для впускных клапанов: 0,30-0,40 мм"],
    ]
    pages = [ParsedPage(page=number, text="\n".join(page)) for number, page in enumerate(lines, start=1)]
    sections = document_sections(pages, DocumentStyles(pages=[{} for _page in pages], body_size=10.0))

    assert sections.found_by == HeadingSource.RUNNING_HEADS
    assert [(entry.page, entry.heading) for entry in sections.entries] == [
        # Вторая строка одинакова на всех страницах модуля — часть названия.
        (1, "Снятие натяжников ремня привода вентилятора и ремня привода агрегатов"),
        # Вторая строка разная — это уже текст страницы, а не продолжение названия.
        (3, "Снятие гильз цилиндров"),
        (5, "Регулировка тепловых зазоров"),
    ]
    assert sections.chunk_section(3, 0, 3) == "Снятие гильз цилиндров"
