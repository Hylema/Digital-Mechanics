"""Судья поиска: модель решает, какие из найденных фрагментов отвечают на вопрос механика.

Реранкер bge читает каждый фрагмент отдельно, без соседних строк и шапки таблицы, и не знает,
что именно спрошено: таблицу неисправностей на разговорный вопрос он оценивал около 0,02, и
отсечка по его оценке выбрасывала настоящие ответы. Судья читает вопрос и весь список
кандидатов сразу, сравнивает их между собой и видит контекст каждого: раздел, таблицу, строки
до и после. Неподходящее он не называет; порога, по которому выбрасывается найденное, нет.

Ответ судьи — JSON, и он проверяется кодом: выписка с ответом должна дословно стоять в тексте
фрагмента. Фрагмент, выписка которого в тексте не нашлась, остаётся, но не выше «частично»:
судья мог перепутать фрагменты или пересказать вместо выписки.

Платно: один вызов DeepSeek (Chat Completions) на каждый поиск, около 15–20 тыс. токенов на вход.
Рассуждение модели выключено: судье нужна скорость, а не цепочка рассуждений.
"""

import json
import logging
import re
from typing import Protocol

import httpx
from openinference.semconv.trace import SpanAttributes
from pydantic import BaseModel

from mechanic.manuals.search import RESULT_LIMIT, Answer, Candidate, JudgedFragment, SearchResult, Verdict
from mechanic.observability import JSON_MIME, llm_attributes, set_output, tracer

logger = logging.getLogger(__name__)

# Выписка короче этого (без знаков и пробелов) ничего не подтверждает: «0,3» есть почти везде.
QUOTE_MIN_CHARS = 4
# Выписка не дословно (строки страницы перемешаны): сколько в ней должно быть слов и какая их доля — в тексте.
QUOTE_MIN_WORDS = 3
QUOTE_WORDS_SHARE = 0.8
# Сколько знаков соседних строк судья видит до и после фрагмента.
NEIGHBOR_CHARS = 250
JUDGE_MAX_TOKENS = 3000

JUDGE_PROMPT = """Ты проверяешь фрагменты руководств по эксплуатации и ремонту двигателя {engine} для механика \
автопарка. Механик задал вопрос, поиск нашёл фрагменты. Реши, какие фрагменты помогают ответить на вопрос.

Вердикты:
- «отвечает» — во фрагменте есть ответ на вопрос или его нужная механику часть: норматив, порядок работ, \
причина неисправности, способ проверки, запрет или условие работы;
- «частично» — по теме вопроса, но ответа во фрагменте нет целиком: тот же узел без нужного параметра, \
начало или продолжение процедуры, общий раздел, из которого понятно, где искать дальше.
Фрагменты не по теме не называй.

Правила:
- Механик спрашивает своими словами, руководство пишет своими: «на сколько тянуть болты головы» — это \
«момент затяжки болтов крепления головки цилиндров». Не отбрасывай фрагмент, где есть значение того, о чём \
спрашивают, только потому, что слова другие.
- Таблица продолжается с предыдущей страницы без шапки: смотри подпись таблицы, раздел и строки перед фрагментом.
- Двигатель машины — {engine}. Руководство может описывать несколько моделей и модификаций (колонки таблицы \
для разных моделей, пометки «для двигателей …»): ответ — значение для {engine}. Фрагмент, который относится \
только к другой модели или к другому двигателю, не отвечает.
- Если фрагменты расходятся в значении или в условиях работы, назови все такие фрагменты и напиши о \
расхождении в covers.
- Рисунок отвечает, если вопрос о том, что на нём показано: порядок затяжки, расположение меток и деталей, \
устройство узла.
- quote — дословная выписка из поля «Текст» фрагмента, одна-две строки, где ответ; числа и единицы — как в \
тексте. Не пересказывай и не исправляй. У фрагмента «частично» выписки может не быть: тогда "quote": "".
- covers — что из вопроса закрывает фрагмент, до 12 слов.
- answer: «есть» — хотя бы один фрагмент отвечает; «частично» — есть только частичные; «нет» — ничего не \
отвечает. missing — чего не хватает для полного ответа, одной фразой; пусто, если хватает всего.

Ответ — json, фрагменты в порядке полезности, лучший первым:
{{"answer": "есть", "missing": "", "fragments": [{{"id": 3, "verdict": "отвечает", "covers": "момент затяжки \
гаек крепления головки цилиндров", "quote": "Момент затяжки гаек ... 235-255 Н·м"}}]}}"""


class JudgeInput(BaseModel):
    """Кандидат для судьи с соседними строками страницы."""

    candidate: Candidate
    before: str
    after: str


class _JudgedItem(BaseModel):
    """Решение судьи об одном кандидате. У «частично» выписки бывает нечего дать: судья её не пишет.

    verdict — строка, а не Verdict: вопреки промпту судья иногда называет и неподходящие фрагменты
    («не по теме»); они пропускаются при проверке ответа, а не роняют его разбор.
    """

    id: int
    verdict: str
    covers: str = ""
    quote: str = ""


class _JudgeReply(BaseModel):
    """Ответ судьи. Если не хватает ничего, missing судья может не писать."""

    answer: Answer
    missing: str = ""
    fragments: list[_JudgedItem]


class ManualJudge(Protocol):
    """Решает, какие кандидаты отвечают на вопрос."""

    async def judge(self, engine: str, question: str, queries: list[str], inputs: list[JudgeInput]) -> SearchResult: ...


# Латинские буквы, неотличимые от русских: в тексте PDF и в выписке модели они перемешаны («°C» и «°С»).
_LOOKALIKES = str.maketrans("aceopxykmhbt", "асеорхукмнвт")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_QUOTE_WORD = re.compile(r"[а-я]{4,}")


def _plain(text: str) -> str:
    return text.lower().replace("ё", "е").translate(_LOOKALIKES)


def _compact(text: str) -> str:
    return re.sub(r"[^0-9а-я]", "", _plain(text))


def quote_in_text(quote: str, text: str) -> bool:
    """Выписка взята из текста фрагмента.

    Дословно — без учёта регистра, пробелов и знаков; «…» разделяет части выписки. На странице
    в две колонки строки текстового слоя перемешаны, и модель выписывает фразу в правильном
    порядке: тогда выписка подтверждается, если все её числа стоят в тексте и в нём же не меньше
    QUOTE_WORDS_SHARE её слов. Выдуманное число так не пройдёт.
    """
    parts = [_compact(part) for part in re.split(r"…|\.\.\.", quote)]
    parts = [part for part in parts if len(part) >= QUOTE_MIN_CHARS]
    target = _compact(text)
    if parts and all(part in target for part in parts):
        return True
    numbers = {number.replace(".", ",") for number in _NUMBER.findall(quote)}
    words = _QUOTE_WORD.findall(_plain(quote))
    if len(words) < QUOTE_MIN_WORDS:
        return False
    plain = _plain(text)
    text_numbers = {number.replace(".", ",") for number in _NUMBER.findall(text)}
    found = sum(word in plain for word in words)
    return numbers <= text_numbers and found >= QUOTE_WORDS_SHARE * len(words)


def candidate_block(number: int, item: JudgeInput) -> str:
    """Кандидат так, как его читает судья."""
    fragment = item.candidate.fragment
    lines = [f"[{number}] {fragment.document}, стр. {fragment.page} · {item.candidate.kind}"]
    if fragment.section:
        lines.append(f"Раздел: {fragment.section}")
    if item.candidate.table:
        lines.append(f"Таблица: {item.candidate.table}")
    if item.before:
        lines.append(f"Перед фрагментом: …{item.before}")
    lines.append("Текст:")
    lines.append(fragment.text)
    if item.after:
        lines.append(f"После фрагмента: {item.after}…")
    if item.candidate.rows:
        lines.append("Совпавшие с поиском строки: " + " | ".join(item.candidate.rows))
    return "\n".join(lines)


def judge_message(question: str, queries: list[str], inputs: list[JudgeInput]) -> str:
    blocks = [candidate_block(number, item) for number, item in enumerate(inputs, start=1)]
    return f"Вопрос механика: {question}\nФормулировки поиска: {'; '.join(queries)}\n\nФрагменты:\n\n" + "\n\n".join(blocks)


def verified_result(reply: _JudgeReply, inputs: list[JudgeInput]) -> SearchResult:
    """Ответ судьи, проверенный по текстам кандидатов.

    Номер не из списка пропускается. Фрагмент, выписка которого в тексте не нашлась, остаётся
    «частично» и без выписки и уходит после подтверждённых. «Нет» судьи — пустой результат:
    агент не собирает ответ из похожего. Итог «есть» остаётся, только если подтверждён хотя бы
    один ответ.
    """
    if reply.answer == Answer.NONE:
        return SearchResult(answer=Answer.NONE, missing=reply.missing, fragments=[])
    confirmed: list[JudgedFragment] = []
    unconfirmed: list[JudgedFragment] = []
    seen: set[int] = set()
    verdicts = {verdict.value: verdict for verdict in Verdict}
    for item in reply.fragments:
        if item.verdict not in verdicts:
            continue
        if not 1 <= item.id <= len(inputs) or item.id in seen:
            logger.warning("судья назвал фрагмент %s, а кандидатов %s", item.id, len(inputs))
            continue
        seen.add(item.id)
        candidate = inputs[item.id - 1].candidate
        if quote_in_text(item.quote, candidate.fragment.text):
            confirmed.append(JudgedFragment(
                candidate=candidate, verdict=verdicts[item.verdict], covers=item.covers, quote=item.quote,
            ))
        else:
            unconfirmed.append(JudgedFragment(candidate=candidate, verdict=Verdict.PARTIAL, covers=item.covers, quote=""))
    fragments = (confirmed + unconfirmed)[:RESULT_LIMIT]
    if not fragments:
        return SearchResult(answer=Answer.NONE, missing=reply.missing, fragments=[])
    answers = any(fragment.verdict == Verdict.ANSWERS for fragment in fragments)
    answer = Answer.FOUND if answers and reply.answer == Answer.FOUND else Answer.PARTIAL
    return SearchResult(answer=answer, missing=reply.missing, fragments=fragments)


class DeepSeekJudge:
    """Судья на модели DeepSeek: один вызов Chat Completions с ответом JSON."""

    def __init__(self, api_url: str, api_key: str, model: str, reasoning_effort: str, timeout_seconds: float) -> None:
        self._client = httpx.AsyncClient(
            base_url=api_url, headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout_seconds,
        )
        self._model = model
        self._reasoning_effort = reasoning_effort

    async def judge(self, engine: str, question: str, queries: list[str], inputs: list[JudgeInput]) -> SearchResult:
        if not inputs:
            return SearchResult(answer=Answer.NONE, missing="", fragments=[])
        message = judge_message(question, queries, inputs)
        with tracer.start_as_current_span("судья поиска", attributes={
            SpanAttributes.INPUT_VALUE: message, "mechanic.candidates": len(inputs),
        }) as span:
            response = await self._client.post("/chat/completions", json={
                "model": self._model,
                "messages": [
                    {"role": "system", "content": JUDGE_PROMPT.format(engine=engine)},
                    {"role": "user", "content": message},
                ],
                "response_format": {"type": "json_object"},
                "reasoning_effort": self._reasoning_effort,
                "max_tokens": JUDGE_MAX_TOKENS,
            })
            response.raise_for_status()
            body = response.json()
            usage = body["usage"]
            logger.info("судья: %s кандидатов, токены %s", len(inputs), usage)
            cached = usage["prompt_cache_hit_tokens"]
            span.set_attributes(llm_attributes(
                self._model, usage["prompt_tokens"] - cached, cached, usage["completion_tokens"],
            ))
            content = body["choices"][0]["message"]["content"]
            set_output(span, content, JSON_MIME)
            result = verified_result(_JudgeReply.model_validate(json.loads(content)), inputs)
            span.set_attribute("mechanic.answer", result.answer.value)
            span.set_attribute("mechanic.fragments", len(result.fragments))
            span.set_attribute("mechanic.quotes_confirmed", sum(1 for item in result.fragments if item.quote))
            return result

    async def close(self) -> None:
        await self._client.aclose()
