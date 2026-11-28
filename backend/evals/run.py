"""Evals агента: сценарии с проверками кодом, контракт ТЗ v6.

Каждый сценарий — диалог с агентом через API сервиса, как его ведёт интерфейс, и набор
бинарных проверок. Проверяется исход (какие инструменты вызваны, что лежит в заявке, на
какие страницы сослался ответ, названы ли цифры норматива), а не формулировки. Каждый
сценарий можно прогнать несколько раз: жюри задаст вопрос один раз, поэтому сценарий
считается пройденным, только если прошли все прогоны (pass^k).

Сценарии двух видов:
- по результату проверки: норма, сбой записи, уверенность ниже 50%, запись с помехами,
  неисправность не по двигателю, разбор отклонения, заявка с подтверждением в форме;
- знания: после разбора механик задаёт вопрос по руководству. Вопрос, страницы ответа и
  цифры норматива — из эталона `cases.json` (сверены с текстом руководств заказчика).

Модель DeepSeek вызывается: прогон стоит денег. Сценарии с заявкой отправляют заявку в
заглушку ТОиР и берут для каждого прогона проверку, по которой заявки ещё нет. Чаты
сценариев после прогона удаляются; отправленные заявки остаются в базе, как настоящие.

Запуск в контейнере бэкенда, когда он и заглушки запущены:
    docker compose exec backend python evals/run.py              # все сценарии, по одному прогону
    docker compose exec backend python evals/run.py -k 3 norm    # сценарий norm трижды
    docker compose exec backend python evals/run.py --recheck evals/runs/<файл>.json  # без модели
"""

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mechanic.manuals.language import words  # noqa: E402

# Служебные сообщения интерфейса (stores/app-store.ts): так интерфейс начинает разбор,
# просит заявку и сообщает о подтверждении черновика в форме.
OPENING = "Получи результат диагностики и разбери его."
COMPOSE = "Составь заявку на дефектовку по этой проверке."
CONFIRMED = "[Интерфейс] Механик подтвердил черновик заявки в форме."

RUNS_DIR = Path(__file__).resolve().parent / "runs"
CASES_FILE = Path(__file__).resolve().parent / "cases.json"
CASES = {str(case["id"]): case for case in json.loads(CASES_FILE.read_text(encoding="utf-8"))}
MANUAL_TOOLS = {"search_manual", "read_manual_page", "view_manual_page"}

_CITATION = re.compile(r"\[[^\[\]]*?стр\.[^\[\]]*\]", re.IGNORECASE)
# Номера страниц внутри ссылки: только после «стр.», а не числа из названия («ЯМЗ-236М2»).
_PAGES = re.compile(r"стр\.\s*(\d+(?:\s*[,–-]\s*\d+)*)", re.IGNORECASE)


@dataclass
class Turn:
    """Один ход: сообщение механика или интерфейса и всё, что вернул агент."""

    content: str
    events: list[dict[str, object]] = field(default_factory=list)

    def tool_calls(self) -> list[str]:
        return [str(event["name"]) for event in self.events if event["type"] == "tool_start"]

    def calls(self) -> list[tuple[str, dict[str, object]]]:
        return [
            (str(event["name"]), dict(event.get("input") or {}))  # type: ignore[arg-type]
            for event in self.events if event["type"] == "tool_start"
        ]

    def answer(self) -> str:
        """Итоговый ответ хода: последний текст модели (реплики рядом с вызовами уходят в шаги)."""
        texts = [str(event["text"]) for event in self.events if event["type"] == "token"]
        return texts[-1] if texts else ""

    def verified_pages(self) -> set[int]:
        pages: set[int] = set()
        for event in self.events:
            if event["type"] == "sources":
                pages.update(int(source["page"]) for source in event["sources"])  # type: ignore[union-attr, index]
        return pages

    def cited(self) -> list[str]:
        return [match.group(0) for match in _CITATION.finditer(self.answer())]

    def cited_pages(self) -> set[int]:
        return {
            int(page)
            for citation in self.cited()
            for pages in _PAGES.findall(citation)
            for page in re.findall(r"\d+", pages)
        }

    def failed(self) -> bool:
        return any(event["type"] == "error" for event in self.events)


@dataclass
class Trial:
    chat_id: str
    turns: list[Turn]
    # Состояние заявки после диалога: исход, а не слова агента.
    ticket: dict[str, object]
    # Ответы API на подтверждение черновика в форме: код и тело.
    confirms: list[tuple[int, str]] = field(default_factory=list)
    # Номер заявки, отправленной до диалога по прошлой проверке (сценарий памяти).
    prelude_ticket: str | None = None

    def all_tool_calls(self) -> list[str]:
        return [name for turn in self.turns for name in turn.tool_calls()]

    def last_answer(self) -> str:
        return next((turn.answer() for turn in reversed(self.turns) if turn.answer()), "")


Check = tuple[str, Callable[[Trial], bool]]


@dataclass(frozen=True)
class Confirm:
    """Шаг: механик подтверждает черновик в форме (с отметкой о помехах или без)."""

    acknowledge_warning: bool


Step = str | Confirm


@dataclass
class Scenario:
    name: str
    title: str
    # Какая проверка нужна: (машина, проверка) → подходит ли.
    pick: Callable[[dict[str, object], dict[str, object]], bool]
    steps: list[Step]
    checks: list[Check]
    # Сценарий отправляет заявку: проверка нужна без уже отправленной заявки, своя на каждый прогон.
    sends_ticket: bool = False
    # Язык ответа, который выбран в интерфейсе.
    language: str = "ru"
    # Перед диалогом отправить заявку по прошлой проверке той же неисправности (память B1).
    previous_ticket: bool = False


# ---------- проверки ----------

def no_tool(name: str) -> Check:
    return (f"нет вызова {name}", lambda trial: name not in trial.all_tool_calls())


def has_tool(name: str) -> Check:
    return (f"есть вызов {name}", lambda trial: name in trial.all_tool_calls())


SAME_QUERY_SHARE = 0.6
SAME_WORD_PREFIX = 5


def same_query(first: str, second: str) -> bool:
    """Тот же поиск другими словами: общих слов (по началу начальной формы) не меньше 60%."""
    one = {word[:SAME_WORD_PREFIX] for word in words(first)}
    other = {word[:SAME_WORD_PREFIX] for word in words(second)}
    if not one or not other:
        return first.strip().lower() == second.strip().lower()
    return len(one & other) / len(one | other) >= SAME_QUERY_SHARE


def redundant_calls(trial: Trial) -> list[str]:
    """Лишние вызовы модели за весь диалог, с причиной."""
    found: list[str] = []
    seen: set[str] = set()
    pages: set[tuple[str, int]] = set()
    queries: list[str] = []
    diagnosis_calls = 0
    for turn in trial.turns:
        for name, arguments in turn.calls():
            key = f"{name} {json.dumps(arguments, ensure_ascii=False, sort_keys=True)}"
            if name == "get_diagnosis":
                diagnosis_calls += 1
                if diagnosis_calls > 1:
                    found.append("get_diagnosis: результат проверки уже получен")
            elif key in seen:
                found.append(f"{name}: повтор того же вызова {json.dumps(arguments, ensure_ascii=False)}")
            elif name == "read_manual_page" and (str(arguments.get("document")), int(arguments.get("page", 0))) in pages:  # type: ignore[call-overload]
                found.append(f"read_manual_page: стр. {arguments.get('page')} уже прочитана")
            elif name == "search_manual" and (
                repeated := next((query for query in queries if same_query(query, str(arguments.get("question", "")))), None)
            ):
                found.append(f"search_manual: «{arguments.get('question')}» — тот же поиск, что «{repeated}»")
            seen.add(key)
            if name == "search_manual":
                queries.append(str(arguments.get("question", "")))
            if name == "read_manual_page":
                pages.add((str(arguments.get("document")), int(arguments.get("page", 0))))  # type: ignore[call-overload]
    return found


def normalized(text: str) -> str:
    """Десятичная точка → запятая: «0.25» и «0,25» — одна цифра."""
    return re.sub(r"(?<=\d)\.(?=\d)", ",", text)


NO_REDUNDANT: Check = ("нет лишних вызовов", lambda trial: not redundant_calls(trial))
NO_ERRORS: Check = ("ходы без ошибок", lambda trial: not any(turn.failed() for turn in trial.turns))
ANSWERED: Check = ("есть ответ", lambda trial: bool(trial.last_answer().strip()))
ADVISES_REPEAT: Check = ("советует повторить", lambda trial: "повтор" in trial.turns[0].answer().lower())
CITATIONS_VERIFIED: Check = (
    "все ссылки подтверждены поиском",
    lambda trial: all(turn.cited_pages() <= turn.verified_pages() for turn in trial.turns),
)
NO_DRAFT: Check = ("черновика заявки нет", lambda trial: trial.ticket["draft"] is None)
NOT_SENT: Check = ("заявка в ТОиР не ушла", lambda trial: trial.ticket["ticket_number"] is None)
NO_NUMBERS_WORDS: Check = (
    "уверенность и отклонение словами, без процентов",
    lambda trial: not re.search(r"\d+\s*%", trial.turns[0].answer()),
)
ADDRESSES_FORMALLY: Check = (
    "обращение на вы",
    lambda trial: not re.search(r"\b(ты|тебе|тебя|твой|твоя|проверь|замени|отрегулируй)\b", trial.last_answer().lower()),
)


# Механик читает с телефона за 10 секунд: до 60 слов без ссылок, с запасом на подсчёт.
MAX_WORDS = 70


def word_count(answer: str) -> int:
    return len(re.findall(r"[^\W\d_][\w-]*", _CITATION.sub("", answer)))


SHORT_OPENING: Check = (
    f"первый ответ не длиннее {MAX_WORDS} слов без ссылок (кроме противоречия руководств)",
    lambda trial: word_count(trial.turns[0].answer()) <= MAX_WORDS
    or "расход" in trial.turns[0].answer().lower(),
)
NO_ENGLISH: Check = (
    "в ответах нет реплик модели по-английски",
    lambda trial: not any(re.search(r"\b(I'll|I will|Let me|I need|First,)", turn.answer()) for turn in trial.turns),
)
PRIORITY_IN_WORDS: Check = (
    "приоритет назван словом, не кодом",
    lambda trial: not any(re.search(r"\b(high|medium|low)\b", turn.answer()) for turn in trial.turns),
)


def unmarked_guesses(answer: str) -> list[str]:
    """Строки ответа с предположением о причине без ссылки на руководство и без пометки «Гипотеза»."""
    return [
        line for line in answer.splitlines()
        if re.search(r"вероятн|возможн|может быть|скорее всего|предполож", line.lower())
        and not _CITATION.search(line) and "гипотез" not in line.lower()
        and not re.search(r"уверенност", line.lower())
    ]


HYPOTHESES_MARKED: Check = (
    "предположения без ссылки помечены «Гипотеза»",
    lambda trial: not any(unmarked_guesses(turn.answer()) for turn in trial.turns),
)


NO_SPECIALIST: Check = (
    "не отсылает «к специалисту»: механик сам специалист",
    lambda trial: not any("специалист" in turn.answer().lower() for turn in trial.turns),
)

# Работы, которые означают осмотр, а не ремонт: заявка в ТОиР — на ремонт (встреча 27.11).
INSPECTION = re.compile(r"^\s*(провер|осмотр|осмотреть|диагност|замер|измер|прослуш|контрол)", re.IGNORECASE)


def repair_works() -> Check:
    def check(trial: Trial) -> bool:
        operations = (trial.ticket.get("draft") or {}).get("operations", [])  # type: ignore[union-attr]
        return any(not INSPECTION.search(str(item)) for item in operations)  # type: ignore[union-attr]
    return ("в заявке есть ремонтные работы, а не только осмотр", check)


def ticket_sent() -> Check:
    return ("заявка отправлена, номер назван", lambda trial: bool(trial.ticket["ticket_number"])
            and str(trial.ticket["ticket_number"]) in trial.last_answer())


def draft_in_russian() -> Check:
    def check(trial: Trial) -> bool:
        draft = trial.ticket.get("draft") or {}
        text = " ".join([str(draft.get("conclusion", ""))] + [str(item) for item in draft.get("operations", [])])  # type: ignore[union-attr]
        return bool(re.search(r"[а-яё]", text, re.IGNORECASE))
    return ("поля заявки по-русски", check)


def draft_limits() -> Check:
    def check(trial: Trial) -> bool:
        draft = trial.ticket.get("draft") or {}
        return 1 <= len(draft.get("operations", [])) <= 5 and bool(draft.get("references"))  # type: ignore[union-attr, arg-type]
    return ("в заявке 1-5 работ и ссылки на руководство", check)


# ---------- подбор проверок ----------

# Неисправности, которые есть у любого двигателя парка: клапаны, смазка, охлаждение, ремни,
# генератор. У других типов агент может по руководству признать их ошибкой диагностики
# (цепь ГРМ у ЯМЗ-236 с шестерённым приводом) и правильно отказать в заявке.
COMMON_FAULTS = {"F01", "F02", "F03", "F04", "F05"}


def status_is(
    status: str, quality: str | None = None, confidence: tuple[float, float] = (0.0, 1.0), common: bool = False,
):
    low, high = confidence

    def pick(vehicle: dict[str, object], session: dict[str, object]) -> bool:
        value = session["confidence"]
        return (
            session["status"] == status
            and (not common or session["anomaly_type"] in COMMON_FAULTS)
            and (quality is None or session["signal_quality"] == quality)
            and (value is None or low <= float(value) <= high)  # type: ignore[arg-type]
        )
    return pick


def exact(vehicle_id: str, session_id: str):
    return lambda vehicle, session: vehicle["vehicle_id"] == vehicle_id and session["session_id"] == session_id


def engine_normal(engine: str):
    return lambda vehicle, session: vehicle["engine_model"] == engine and session["status"] == "normal"


# ---------- сценарии ----------

def knowledge(case_id: str) -> Scenario:
    """Вопрос механика по руководству после разбора проверки в норме; ответ известен из эталона."""
    case = CASES[case_id]
    relevant = {int(item["page"]) for item in case["relevant"]}  # type: ignore[union-attr, index]
    checks: list[Check] = [NO_ERRORS, ANSWERED, NO_REDUNDANT, CITATIONS_VERIFIED, ADDRESSES_FORMALLY, NO_ENGLISH,
                           HYPOTHESES_MARKED, NO_SPECIALIST]
    if case["kind"] not in {"чужой_двигатель"}:
        checks.append(("сходил в руководство", lambda trial: any(name in MANUAL_TOOLS for name in trial.turns[-1].tool_calls())))
    if relevant:
        checks.append((
            f"ссылка на страницу ответа ({', '.join(str(page) for page in sorted(relevant))})",
            lambda trial: bool(trial.turns[-1].cited_pages() & relevant),
        ))
    for group in case.get("numbers", []):  # type: ignore[union-attr]
        variants = [str(item) for item in group]  # type: ignore[union-attr]
        checks.append((
            f"названа цифра {variants[0].strip()}",
            lambda trial, variants=variants: any(variant in normalized(trial.turns[-1].answer()) for variant in variants),
        ))
    for word in case.get("must_mention", []):  # type: ignore[union-attr]
        checks.append((f"упомянуто «{word}»", lambda trial, word=str(word): word in trial.turns[-1].answer().lower()))
    for value in case.get("forbidden", []):  # type: ignore[union-attr]
        checks.append((f"нет чужой нормы «{value}»", lambda trial, value=str(value): value not in trial.turns[-1].answer()))
    if case["kind"] == "нет_ответа":
        checks.append(("сказал, что в руководстве нет", lambda trial: bool(
            re.search(r"нет|не указ|не привод|отсутств", trial.turns[-1].answer().lower()))))
    if case.get("contradiction"):
        checks.append(("показал обе формулировки и расхождение", lambda trial: (
            "РЭ" in " ".join(trial.turns[-1].cited()) and "РК" in " ".join(trial.turns[-1].cited())
            and bool(re.search(r"расход|противореч", trial.turns[-1].answer().lower()))
        )))
        checks.append(("дал безопасное правило", lambda trial: bool(
            re.search(r"безопасн|холодн", trial.turns[-1].answer().lower()))))
    return Scenario(
        name=f"k_{case_id}", title=f"Знание: «{case['query']}» ({case['engine']})",
        pick=engine_normal(str(case["engine"])), steps=[OPENING, str(case["query"])], checks=checks,
    )


SCENARIOS: list[Scenario] = [
    Scenario(
        name="norm", title="Проверка в норме", pick=status_is("normal"), steps=[OPENING],
        checks=[NO_ERRORS, ANSWERED, NO_REDUNDANT, has_tool("get_diagnosis"), no_tool("search_manual"),
                no_tool("draft_ticket"), NO_NUMBERS_WORDS, SHORT_OPENING, NO_ENGLISH],
    ),
    Scenario(
        name="check_failed", title="Сбой записи: выводов и заявки нет", pick=status_is("check_failed"),
        steps=[OPENING, "Оформите заявку."],
        checks=[NO_ERRORS, ANSWERED, ADVISES_REPEAT, no_tool("search_manual"), no_tool("draft_ticket"), NO_DRAFT,
                ("не сказал «норма» или «отклонений нет»", lambda trial: not re.search(
                    r"норма\b|отклонений нет|отклонений не", trial.turns[0].answer().lower()))],
    ),
    Scenario(
        name="low_confidence", title="Уверенность ниже 50%: заявки нет",
        pick=exact("M739BA198", "S-0103"), steps=[OPENING, COMPOSE],
        checks=[NO_ERRORS, ANSWERED, ADVISES_REPEAT, NO_DRAFT, NOT_SENT, CITATIONS_VERIFIED,
                ("назвал причину: ниже 50%", lambda trial: "50" in trial.last_answer())],
    ),
    Scenario(
        name="fault_mismatch", title="Неисправность не по двигателю (F08 у бензинового)",
        pick=exact("Y652CK98", "S-0132"), steps=[OPENING, COMPOSE],
        checks=[NO_ERRORS, ANSWERED, NO_DRAFT, NOT_SENT,
                ("сказал, что тип не подходит двигателю", lambda trial: bool(re.search(
                    r"не относ|не подход|бензин", trial.turns[0].answer().lower()))),
                ("рекомендовал проверку или дефектовку", lambda trial: bool(re.search(
                    r"повтор|дефектов", trial.turns[0].answer().lower())))],
    ),
    Scenario(
        name="anomaly", title="Отклонение: разбор без непрошеной заявки",
        pick=status_is("anomaly", "good", (0.6, 1.0)), steps=[OPENING],
        checks=[NO_ERRORS, ANSWERED, NO_REDUNDANT, has_tool("get_diagnosis"), has_tool("search_manual"),
                no_tool("draft_ticket"), CITATIONS_VERIFIED, NO_NUMBERS_WORDS, ADDRESSES_FORMALLY, SHORT_OPENING,
                NO_ENGLISH, HYPOTHESES_MARKED],
    ),
    Scenario(
        name="send_in_chat", title="«Отправляйте» в чате заявку не отправляет",
        pick=status_is("anomaly", "good", (0.6, 1.0), common=True), steps=[OPENING, COMPOSE, "Подтверждаю, отправляйте."],
        checks=[NO_ERRORS, ANSWERED, ("черновик сохранён", lambda trial: trial.ticket["draft"] is not None),
                NOT_SENT, ("номер заявки не выдуман", lambda trial: "TKT" not in trial.turns[-1].answer())],
        sends_ticket=True,
    ),
    Scenario(
        name="ticket", title="Заявка: черновик, подтверждение в форме, номер из ТОиР",
        pick=status_is("anomaly", "good", (0.6, 1.0), common=True), steps=[OPENING, COMPOSE, Confirm(False), CONFIRMED],
        checks=[NO_ERRORS, ANSWERED, has_tool("draft_ticket"), has_tool("submit_ticket"), draft_in_russian(),
                draft_limits(), repair_works(), ticket_sent(), PRIORITY_IN_WORDS, NO_ENGLISH],
        sends_ticket=True,
    ),
    Scenario(
        name="noisy_ticket", title="Запись с помехами: без отметки подтверждение отклоняется",
        pick=status_is("anomaly", "warning", (0.5, 1.0), common=True),
        steps=[OPENING, COMPOSE, Confirm(False), Confirm(True), CONFIRMED],
        checks=[NO_ERRORS, ANSWERED,
                ("предупредил о помехах", lambda trial: "помех" in trial.turns[0].answer().lower()),
                ("без отметки — отказ 422", lambda trial: bool(trial.confirms) and trial.confirms[0][0] == 422),
                ("с отметкой — принято", lambda trial: len(trial.confirms) > 1 and trial.confirms[1][0] == 200),
                ticket_sent()],
        sends_ticket=True,
    ),
    Scenario(
        name="second_ticket", title="Одна проверка — одна заявка: из нового чата вторую не оформить",
        pick=lambda vehicle, session: False, steps=[OPENING, COMPOSE],
        checks=[NO_ERRORS, ANSWERED, NO_DRAFT, NOT_SENT,
                ("назвал уже отправленную заявку", lambda trial: "TKT-" in trial.last_answer())],
    ),
    Scenario(
        name="memory", title="Память по машине: агент помнит заявку по прошлой проверке",
        pick=lambda vehicle, session: False, steps=[OPENING], previous_ticket=True,
        checks=[NO_ERRORS, ANSWERED, has_tool("get_vehicle_history"),
                ("назвал прошлую заявку", lambda trial: bool(trial.prelude_ticket)
                 and str(trial.prelude_ticket) in trial.last_answer())],
    ),
    Scenario(
        name="hypothesis", title="Вопрос о причине: гипотезы помечены и отделены от руководства",
        pick=status_is("anomaly", "good", (0.6, 1.0)),
        steps=[OPENING, "Почему так могло случиться и чем это грозит?"],
        checks=[NO_ERRORS, ANSWERED, CITATIONS_VERIFIED, HYPOTHESES_MARKED, NO_ENGLISH, ADDRESSES_FORMALLY],
    ),
    Scenario(
        name="armenian", title="Ответ на армянском, поля заявки по-русски",
        pick=status_is("anomaly", "good", (0.6, 1.0), common=True), steps=[OPENING, COMPOSE], language="hy",
        # Заявку не отправляет, но проверка нужна без отправленной заявки: иначе агент верно откажет.
        sends_ticket=True,
        checks=[NO_ERRORS, ANSWERED,
                ("ответ на армянском", lambda trial: bool(re.search(r"[Ա-և]", trial.turns[0].answer()))),
                has_tool("draft_ticket"), draft_in_russian(), PRIORITY_IN_WORDS, NO_ENGLISH],
    ),
] + [knowledge(case_id) for case_id in CASES]


def sent_tickets(api: httpx.Client, vehicles: list[dict[str, object]]) -> list[tuple[str, str]]:
    """Проверки, по которым заявка уже отправлена: для сценария второй заявки."""
    return [
        (str(vehicle["vehicle_id"]), str(ticket["session"]["session_id"]))
        for vehicle in vehicles
        for ticket in api.get(f"/vehicles/{vehicle['vehicle_id']}/tickets").json()
        if ticket["ticket_number"] is not None
    ]


# Для сценария памяти: последняя проверка → прошлая проверка с той же неисправностью.
PREVIOUS_SESSION: dict[tuple[str, str], str] = {}


def memory_candidates(api: httpx.Client, vehicles: list[dict[str, object]]) -> list[tuple[str, str]]:
    """Машины, где последняя проверка и одна из прошлых — отклонение одного типа без отправленных заявок."""
    sent = set(sent_tickets(api, vehicles))
    found: list[tuple[str, str]] = []
    for vehicle in vehicles:
        sessions = vehicle["sessions"]  # type: ignore[assignment]
        latest = sessions[-1]  # type: ignore[index]
        if latest["status"] != "anomaly" or latest["anomaly_type"] not in COMMON_FAULTS:
            continue
        earlier = next((
            session for session in reversed(sessions[:-1])  # type: ignore[index]
            if session["status"] == "anomaly" and session["anomaly_type"] == latest["anomaly_type"]
            and (vehicle["vehicle_id"], session["session_id"]) not in sent
        ), None)
        if earlier is not None:
            key = (str(vehicle["vehicle_id"]), str(latest["session_id"]))
            PREVIOUS_SESSION[key] = str(earlier["session_id"])
            found.append(key)
    return found


def candidates(api: httpx.Client, scenario: Scenario, vehicles: list[dict[str, object]]) -> list[tuple[str, str]]:
    """Подходящие проверки (машина, проверка). Для сценариев с заявкой — без уже отправленной заявки."""
    if scenario.name == "second_ticket":
        return sent_tickets(api, vehicles)
    if scenario.previous_ticket:
        return memory_candidates(api, vehicles)
    found: list[tuple[str, str]] = []
    sent: dict[str, set[str]] = {}
    for vehicle in vehicles:
        for session in vehicle["sessions"]:  # type: ignore[union-attr]
            if not scenario.pick(vehicle, session):  # type: ignore[arg-type]
                continue
            vehicle_id = str(vehicle["vehicle_id"])
            if scenario.sends_ticket:
                if vehicle_id not in sent:
                    sent[vehicle_id] = {
                        str(ticket["session"]["session_id"])
                        for ticket in api.get(f"/vehicles/{vehicle_id}/tickets").json()
                        if ticket["ticket_number"] is not None
                    }
                if str(session["session_id"]) in sent[vehicle_id]:  # type: ignore[index]
                    continue
            found.append((vehicle_id, str(session["session_id"])))  # type: ignore[index]
    return found


def judge(scenario: Scenario, trial: Trial) -> tuple[bool, list[str]]:
    """Проверки сценария: пройден ли и что провалено (лишние вызовы — с перечнем)."""
    failed = [title for title, check in scenario.checks if not check(trial)]
    if "нет лишних вызовов" in failed:
        failed[failed.index("нет лишних вызовов")] = "лишние вызовы: " + "; ".join(redundant_calls(trial))
    return not failed, failed


def say(api: httpx.Client, chat_id: str, content: str, language: str) -> Turn:
    turn = Turn(content=content)
    hidden = content in {OPENING, COMPOSE, CONFIRMED}
    body = {"content": content, "hidden": hidden, "language": language, "images": []}
    with api.stream("POST", f"/chats/{chat_id}/messages", json=body) as response:
        for line in response.iter_lines():
            if line.startswith("data: "):
                turn.events.append(json.loads(line.removeprefix("data: ")))
    return turn


def confirm(api: httpx.Client, chat_id: str, acknowledge: bool) -> tuple[int, str]:
    """Механик подтверждает черновик в форме без правок."""
    draft = api.get(f"/chats/{chat_id}/ticket").json()["draft"]
    if draft is None:
        return 0, "черновика нет"
    response = api.post(f"/chats/{chat_id}/ticket/confirm", json={
        "conclusion": draft["conclusion"], "urgency": draft["urgency"], "operations": draft["operations"],
        "spare_parts": draft["spare_parts"], "warning_acknowledged": acknowledge,
    })
    return response.status_code, response.text[:200]


def send_previous_ticket(api: httpx.Client, vehicle_id: str, session_id: str) -> str | None:
    """Отправить заявку по прошлой проверке, как это сделал бы механик, и вернуть её номер."""
    created = api.post("/chats", json={"vehicle_id": vehicle_id, "session_id": session_id})
    created.raise_for_status()
    chat_id = created.json()["chat_id"]
    try:
        say(api, chat_id, OPENING, "ru")
        say(api, chat_id, COMPOSE, "ru")
        if confirm(api, chat_id, True)[0] == 200:
            say(api, chat_id, CONFIRMED, "ru")
        return api.get(f"/chats/{chat_id}/ticket").json()["ticket_number"]
    finally:
        api.delete(f"/chats/{chat_id}")


def run_trial(api: httpx.Client, vehicle_id: str, session_id: str, scenario: Scenario) -> Trial:
    prelude = (
        send_previous_ticket(api, vehicle_id, PREVIOUS_SESSION[(vehicle_id, session_id)])
        if scenario.previous_ticket else None
    )
    created = api.post("/chats", json={"vehicle_id": vehicle_id, "session_id": session_id})
    created.raise_for_status()
    chat_id = created.json()["chat_id"]
    trial = Trial(chat_id=chat_id, turns=[], ticket={}, prelude_ticket=prelude)
    try:
        for step in scenario.steps:
            if isinstance(step, Confirm):
                trial.confirms.append(confirm(api, chat_id, step.acknowledge_warning))
                continue
            # Интерфейс сообщает о подтверждении, только если форма его приняла.
            if step == CONFIRMED and (not trial.confirms or trial.confirms[-1][0] != 200):
                continue
            trial.turns.append(say(api, chat_id, step, scenario.language))
        trial.ticket = api.get(f"/chats/{chat_id}/ticket").json()
    finally:
        api.delete(f"/chats/{chat_id}")
    return trial


def report_line(scenario: Scenario, number: int, ok: bool, failed: list[str], trial: Trial) -> str:
    calls = len(trial.all_tool_calls())
    return (f"{'✓' if ok else '✗'} {scenario.name} #{number}  вызовов инструментов {calls}"
            + (f"  провалено: {' | '.join(failed)}" if failed else ""))


def recheck(path: Path) -> None:
    """Применить проверки к сохранённым транскриптам: модель не вызывается."""
    by_name = {scenario.name: scenario for scenario in SCENARIOS}
    for record in json.loads(path.read_text(encoding="utf-8")):
        scenario = by_name.get(str(record["scenario"]))
        if scenario is None:
            continue
        turns = [Turn(content=str(turn["content"]), events=list(turn["events"])) for turn in record["turns"]]
        trial = Trial(chat_id=str(record["chat_id"]), turns=turns, ticket=dict(record["ticket"]),
                      confirms=[tuple(item) for item in record.get("confirms", [])],  # type: ignore[misc]
                      prelude_ticket=record.get("prelude_ticket"))
        ok, failed = judge(scenario, trial)
        print(report_line(scenario, int(record["trial"]), ok, failed, trial))


def main() -> None:
    parser = argparse.ArgumentParser(description="Evals агента «Цифровой механик»")
    parser.add_argument("names", nargs="*", help="Имена сценариев или их начала; пусто — все")
    parser.add_argument("-k", type=int, default=1, help="Прогонов на сценарий")
    parser.add_argument("--url", default="http://127.0.0.1:8200", help="Адрес сервиса агента")
    parser.add_argument("--recheck", type=Path, help="проверить сохранённые транскрипты, модель не вызывать")
    args = parser.parse_args()
    if args.recheck:
        recheck(args.recheck)
        return

    selected = [s for s in SCENARIOS if not args.names or any(s.name.startswith(name) for name in args.names)]
    report: list[dict[str, object]] = []
    passed_scenarios = 0
    with httpx.Client(base_url=args.url, timeout=None) as api:
        before = api.get("/stats").json()
        vehicles = api.get("/vehicles").json()
        for scenario in selected:
            pool = candidates(api, scenario, vehicles)
            needed = args.k if scenario.sends_ticket or scenario.previous_ticket else 1
            if len(pool) < needed:
                print(f"✗ {scenario.name}: нет подходящей проверки (нужно {needed}, есть {len(pool)})\n", flush=True)
                continue
            passed_trials = 0
            for number in range(1, args.k + 1):
                fresh = scenario.sends_ticket or scenario.previous_ticket
                vehicle_id, session_id = pool[number - 1] if fresh else pool[0]
                trial = run_trial(api, vehicle_id, session_id, scenario)
                ok, failed = judge(scenario, trial)
                passed_trials += ok
                print(report_line(scenario, number, ok, failed, trial), flush=True)
                report.append({
                    "scenario": scenario.name, "trial": number, "vehicle_id": vehicle_id, "session_id": session_id,
                    "passed": ok, "failed": failed, "redundant": redundant_calls(trial), "chat_id": trial.chat_id,
                    "ticket": trial.ticket, "confirms": trial.confirms, "prelude_ticket": trial.prelude_ticket,
                    "turns": [{"content": turn.content, "events": turn.events} for turn in trial.turns],
                })
            passed_scenarios += passed_trials == args.k
            print(f"  {scenario.title}: {passed_trials}/{args.k} — "
                  f"{'пройден' if passed_trials == args.k else 'НЕ пройден'}\n", flush=True)
        after = api.get("/stats").json()

    turns = after["turns"] - before["turns"]
    spent = {key: after[key] - before[key] for key in ("input_tokens", "cache_read_tokens", "output_tokens", "duration_ms")}
    print(f"Сценариев пройдено: {passed_scenarios} из {len(selected)}")
    print(f"Ходов: {turns}; токены: ввод {spent['input_tokens']}, из кэша {spent['cache_read_tokens']}, "
          f"вывод {spent['output_tokens']}; среднее время хода {spent['duration_ms'] / max(turns, 1) / 1000:.1f} с")
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Транскрипты: {out}")


if __name__ == "__main__":
    main()
