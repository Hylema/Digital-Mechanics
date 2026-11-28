"""Описания изображений руководств: что нарисовано на рисунках, словами для поиска.

Рисунок находится поиском по своей записи (`mechanic.manuals.records`): подпись, расшифровка
позиций, строки текста со ссылкой на него. У многих рисунков подписи нет или она короткая
(«Рисунок 1»), а механик спрашивает словами о том, что нарисовано: «порядок затяжки болтов
головки», «где натяжной ролик». Поэтому каждую страницу с рисунком один раз смотрит модель
со зрением и пишет, что на ней изображено: узел, вид (разрез, общий вид, схема, порядок
затяжки), подписанные детали и номера. Описание добавляется в запись рисунка.

Описания составляются платно и один раз: `python -m mechanic.cli.describe_figures`. Хранятся в
`data/manuals/figure_descriptions.json`; без файла записи рисунков строятся по подписи и ссылкам.
После составления описаний индекс пересобирается.
"""

import base64
import json
from pathlib import Path

import httpx
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from openinference.semconv.trace import SpanAttributes
from pydantic import BaseModel, TypeAdapter

from mechanic.manuals.parsing import ParsedDocument
from mechanic.observability import JSON_MIME, llm_attributes, set_output, tracer

DESCRIPTIONS_FILE = "figure_descriptions.json"
# Описание одного рисунка не длиннее: оно идёт в запись индекса рядом с подписью.
DESCRIPTION_MAX_CHARS = 700
# Встроенное изображение такой доли площади страницы — чертёж: меньше — значок или логотип,
# больше — вся страница (скан, фон).
DRAWING_MIN_AREA = 0.08
DRAWING_MAX_AREA = 0.9

DESCRIBE_PROMPT = """Ты описываешь изображения со страницы руководства по ремонту двигателя, чтобы механик \
нашёл нужный рисунок поиском по словам. Для каждого рисунка на странице напиши, что на нём изображено: \
какой узел или деталь, какой это вид (общий вид, разрез, схема, порядок затяжки или регулировки, \
расположение меток), какие детали подписаны или обозначены позициями, какие числа и стрелки показаны. \
Пиши по-русски, терминами руководства, без оценок и советов, до {limit} знаков на рисунок. \
Не пересказывай текст страницы, описывай изображение.

Рисунки с подписями на этой странице: {captions}.
Если на странице есть изображение без подписи, опиши его под пустым номером "".
Если изображений нет, верни пустой список.

Ответ — json вида {{"figures": [{{"number": "12", "description": "..."}}, {{"number": "", "description": "..."}}]}}."""


class FigureDescription(BaseModel):
    """Описание одного изображения страницы. number — номер рисунка; пустой — изображение без подписи."""

    number: str
    description: str


class PageDescriptions(BaseModel):
    """Описания изображений одной страницы руководства."""

    document_id: str
    page: int
    figures: list[FigureDescription]


def load_descriptions(manuals_dir: Path) -> dict[str, dict[tuple[int, str], str]]:
    """Описания изображений: идентификатор документа → (страница, номер рисунка) → описание."""
    file = manuals_dir / DESCRIPTIONS_FILE
    if not file.exists():
        return {}
    pages = TypeAdapter(list[PageDescriptions]).validate_python(json.loads(file.read_text(encoding="utf-8")))
    found: dict[str, dict[tuple[int, str], str]] = {}
    for page in pages:
        for figure in page.figures:
            found.setdefault(page.document_id, {})[(page.page, figure.number)] = figure.description[:DESCRIPTION_MAX_CHARS]
    return found


def drawing_pages(pdf_file: Path) -> set[int]:
    """Страницы со встроенным чертежом: изображение занимает от DRAWING_MIN_AREA до DRAWING_MAX_AREA площади.

    В руководстве из модулей данных шаги работ проиллюстрированы чертежами без подписи «Рисунок N»:
    по подписям их не найти.
    """
    pdf = pdfium.PdfDocument(pdf_file)
    try:
        found: set[int] = set()
        for index in range(len(pdf)):
            page = pdf[index]
            width, height = page.get_size()
            for image in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
                left, bottom, right, top = image.get_bounds()
                if DRAWING_MIN_AREA < (right - left) * (top - bottom) / (width * height) < DRAWING_MAX_AREA:
                    found.add(index + 1)
                    break
        return found
    finally:
        pdf.close()


def pages_to_describe(parsed: ParsedDocument, drawings: set[int]) -> list[int]:
    """Страницы, изображения которых стоит описать: с подписями рисунков, со встроенным чертежом и без текста вовсе."""
    return [page.page for page in parsed.pages if page.figures or page.page in drawings or not page.searchable]


class FigureDescriber:
    """Описывает изображения страницы моделью со зрением через API DeepSeek (Chat Completions)."""

    def __init__(self, api_url: str, api_key: str, model: str, timeout_seconds: float) -> None:
        self._client = httpx.AsyncClient(
            base_url=api_url, headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout_seconds,
        )
        self._model = model

    async def describe(self, jpeg: bytes, captions: list[str]) -> list[FigureDescription]:
        prompt = DESCRIBE_PROMPT.format(
            limit=DESCRIPTION_MAX_CHARS, captions="; ".join(captions) if captions else "нет",
        )
        image = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
        # Изображение в трейс не пишется: только промпт и размер.
        with tracer.start_as_current_span("описание изображений страницы", attributes={
            SpanAttributes.INPUT_VALUE: prompt, "mechanic.image_bytes": len(jpeg),
        }) as span:
            response = await self._client.post("/chat/completions", json={
                "model": self._model,
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image}},
                ]}],
                "response_format": {"type": "json_object"},
                "reasoning_effort": "none",
                "max_tokens": 4000,
            })
            response.raise_for_status()
            body = response.json()
            usage = body["usage"]
            cached = usage["prompt_cache_hit_tokens"]
            span.set_attributes(llm_attributes(
                self._model, usage["prompt_tokens"] - cached, cached, usage["completion_tokens"],
            ))
            content = body["choices"][0]["message"]["content"]
            set_output(span, content, JSON_MIME)
            return TypeAdapter(list[FigureDescription]).validate_python(json.loads(content)["figures"])

    async def close(self) -> None:
        await self._client.aclose()
