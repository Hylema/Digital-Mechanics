"""Модели предметной области агента.

Форматы внешних систем повторяют контракт раздела 5 ТЗ v6 и заглушки заказчика
(Mock ML, Mock ТОиР, data/vehicles.json): имена полей те же, что у заказчика.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class CheckStatus(StrEnum):
    NORMAL = "normal"
    ANOMALY = "anomaly"
    CHECK_FAILED = "check_failed"


class SignalQuality(StrEnum):
    GOOD = "good"
    # Запись с помехами: уверенность модели снижена.
    WARNING = "warning"
    # Запись непригодна: выводов о двигателе не делаем.
    BAD = "bad"


class CheckResult(BaseModel):
    """Результат акустической проверки: ответ POST /diagnose на пару машина + проверка."""

    model_config = ConfigDict(protected_namespaces=())

    vehicle_id: str
    session_id: str
    status: CheckStatus
    anomaly_type: str | None
    anomaly_title: str | None
    anomaly_score: float | None
    confidence: float | None
    signal_quality: SignalQuality
    description: str
    model_version: str


class FleetSession(CheckResult):
    """Проверка в файле парка: тот же результат плюс время проверки."""

    checked_at: datetime


class Vehicle(BaseModel):
    """Карточка машины из vehicles.json. Модель двигателя берётся отсюда: в ответе ML-сервиса её нет."""

    vehicle_id: str
    garage_no: str
    make: str
    # У МАЗ с ЯМЗ-536 модель машины в данных заказчика не указана.
    model: str | None
    vehicle_type: str
    engine_model: str
    fuel: str
    # Проверки от ранней к поздней.
    sessions: list[FleetSession]

    def session(self, session_id: str) -> FleetSession | None:
        return next((item for item in self.sessions if item.session_id == session_id), None)

    def title(self) -> str:
        """Машина для людей: модель, а если её нет — марка."""
        return self.model or self.make


class FaultType(BaseModel):
    """Тип неисправности из справочника заказчика (fault_types.json)."""

    code: str
    title: str


class SourceRef(BaseModel):
    """Ссылка на источник: документ и страница PDF."""

    document: str
    page: int = Field(ge=1)

    def key(self) -> tuple[str, int]:
        return (self.document, self.page)


class Citation(BaseModel):
    """Сноска ответа: страница руководства и место на ней, на которое опирается фраза рядом со ссылкой."""

    number: int = Field(ge=1)
    document: str
    page: int = Field(ge=1)
    # Строки страницы вокруг места и номер первой из них на странице (с нуля).
    lines: list[str]
    first_line: int = Field(ge=0)
    # Какие из lines выделить. Пусто — место не нашлось, показывается начало страницы.
    highlight: list[int]
    # Текст страницы распознан с изображения: выделить место на изображении нельзя.
    ocr: bool


class CitationMarker(BaseModel):
    """Ссылка, как она написана в ответе («[Руководство, стр. 28]»), и номера её сносок."""

    text: str
    numbers: list[int]


class FigureRef(BaseModel):
    """Рисунок руководства: номер, подпись и страница, где он находится."""

    number: str
    caption: str
    page: int = Field(ge=1)


class TocEntry(BaseModel):
    """Заголовок руководства и страница PDF, на которой он стоит."""

    page: int = Field(ge=1)
    heading: str


class ManualContents(BaseModel):
    """Оглавление руководства: заголовки по порядку, собранные из оформления PDF."""

    document: str
    entries: list[TocEntry]


class ManualFragment(BaseModel):
    """Фрагмент руководства, найденный поиском."""

    document: str
    page: int
    text: str
    # Раздел: ближайший заголовок руководства, под которым стоит фрагмент («Двигатель перегревается»).
    # Пусто — заголовков выше нет или страница прочитана целиком.
    section: str = ""
    # Рисунки на этой странице и рисунки, на которые фрагмент ссылается («см. рис. 12»).
    figures: list[FigureRef] = []
    # Текст получен распознаванием изображения страницы: в числах и единицах возможны ошибки.
    ocr: bool = False
    # Оценка реранкера от 0 до 1: насколько фрагмент отвечает на запрос. None — пересортировки не было.
    relevance: float | None = None

    def source(self) -> SourceRef:
        return SourceRef(document=self.document, page=self.page)

    def sources(self) -> list[SourceRef]:
        """Страницы, на которые можно сослаться по этому фрагменту: своя и страницы его рисунков."""
        return [self.source()] + [SourceRef(document=self.document, page=figure.page) for figure in self.figures]


class TicketUrgency(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TicketReference(BaseModel):
    """Ссылка заявки на источник: обозначение или название документа и страница PDF."""

    manual: str = Field(min_length=1)
    pdf_page: int = Field(ge=1)


class TicketDraft(BaseModel):
    """Черновик заявки на дефектовку. В ТОиР уходит только после подтверждения механика."""

    vehicle_id: str
    session_id: str
    anomaly_type: str
    conclusion: str
    urgency: TicketUrgency
    # На чём основан приоритет: показываем механику, в ТОиР не отправляем.
    urgency_reason: str
    operations: list[str]
    spare_parts: list[str]
    references: list[TicketReference]

    def sources(self) -> list[SourceRef]:
        return [SourceRef(document=item.manual, page=item.pdf_page) for item in self.references]

    def toir_payload(self) -> dict[str, object]:
        """Тело POST /tickets: поля контракта без служебных."""
        return self.model_dump(mode="json", exclude={"urgency_reason"})
