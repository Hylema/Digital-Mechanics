"""Описания изображений руководств для поиска рисунков (`mechanic.manuals.figures`).

Каждую страницу с подписанными рисунками, со встроенным чертежом и без текста вовсе смотрит
модель со зрением (DeepSeek, `deepseek-flash`) и пишет, что на ней изображено. Описания пишутся в
data/manuals/figure_descriptions.json; страницы, уже описанные в файле, повторно не
описываются, так что прерванный запуск продолжается с того же места. После составления
описаний индекс пересобирается: python -m mechanic.cli.index.

Страницы рисуются по одной (pdfium не потокобезопасен), а запросы к модели идут параллельно,
не больше --parallel одновременно.

Платно: один вызов модели на страницу. --dry-run считает страницы без вызовов.

Запуск: python -m mechanic.cli.describe_figures [--dry-run] [--limit N] [--parallel N] [--only <id документа> ...]
"""

import argparse
import asyncio
import json
from pathlib import Path

import pypdfium2 as pdfium

from mechanic.manuals.figures import (
    DESCRIPTIONS_FILE, FigureDescriber, FigureDescription, PageDescriptions, drawing_pages, pages_to_describe,
)
from mechanic.manuals.highlight import to_jpeg
from mechanic.manuals.parsing import ManualParser, load_manifest
from mechanic.observability import setup_tracing, tracer
from mechanic.settings import Settings

# Чертежи мелкие: страница рисуется крупнее, чем для агента.
DESCRIBE_DPI = 150
DESCRIBE_QUALITY = 85
DESCRIBE_TIMEOUT_SECONDS = 180.0


def _save(out: Path, done: list[PageDescriptions]) -> None:
    out.write_text(json.dumps([item.model_dump() for item in done], ensure_ascii=False, indent=1), encoding="utf-8")


async def _run(args: argparse.Namespace) -> None:
    settings = Settings()
    manuals_dir = settings.manuals_dir
    out = manuals_dir / DESCRIPTIONS_FILE
    done: list[PageDescriptions] = []
    if out.exists():
        done = [PageDescriptions.model_validate(item) for item in json.loads(out.read_text(encoding="utf-8"))]
    described = {(item.document_id, item.page) for item in done}
    manual_parser = ManualParser(manuals_dir)
    documents = {document.id: document for document in load_manifest(manuals_dir)}
    plan: list[tuple[str, int, list[str]]] = []
    for document in documents.values():
        if args.only and document.id not in args.only:
            continue
        parsed = manual_parser.parse(document)
        for page in pages_to_describe(parsed, drawing_pages(manuals_dir / document.file)):
            if (document.id, page) in described:
                continue
            parsed_page = parsed.page(page)
            captions = [f"Рисунок {figure.number}: {figure.caption}" for figure in parsed_page.figures] if parsed_page else []
            plan.append((document.id, page, captions))
    if args.limit:
        plan = plan[:args.limit]
    print(f"Страниц к описанию: {len(plan)} (уже описано {len(described)})", flush=True)
    if args.dry_run or not plan:
        return
    describer = FigureDescriber(
        settings.deepseek_api_url, settings.deepseek_api_key, settings.judge_model, DESCRIBE_TIMEOUT_SECONDS,
    )
    slots = asyncio.Semaphore(args.parallel)
    pdfs: dict[str, pdfium.PdfDocument] = {}
    finished = 0

    async def describe(document_id: str, page: int, captions: list[str], jpeg: bytes) -> None:
        nonlocal finished
        try:
            figures: list[FigureDescription] = await describer.describe(jpeg, captions)
        finally:
            slots.release()
        done.append(PageDescriptions(document_id=document_id, page=page, figures=figures))
        # Файл пишется после каждой страницы: прерванный запуск продолжается с того же места.
        _save(out, done)
        finished += 1
        print(f"{finished}/{len(plan)} {document_id} стр. {page}: изображений {len(figures)}", flush=True)

    tasks: list[asyncio.Task[None]] = []
    try:
        for document_id, page, captions in plan:
            await slots.acquire()
            pdf = pdfs.get(document_id)
            if pdf is None:
                pdf = pdfs[document_id] = pdfium.PdfDocument(manuals_dir / documents[document_id].file)
            image = pdf[page - 1].render(scale=DESCRIBE_DPI / 72).to_pil().convert("RGB")
            tasks.append(asyncio.create_task(describe(document_id, page, captions, to_jpeg(image, DESCRIBE_QUALITY))))
        await asyncio.gather(*tasks)
    finally:
        await describer.close()
        for pdf in pdfs.values():
            pdf.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="только посчитать страницы, модель не вызывать")
    parser.add_argument("--limit", type=int, default=0, help="описать не больше стольких страниц")
    parser.add_argument("--parallel", type=int, default=8, help="сколько запросов к модели одновременно")
    parser.add_argument("--only", nargs="*", default=[], help="идентификаторы документов из manifest.json")
    args = parser.parse_args()
    # Запуск — один трейс: под ним вызов модели на каждую страницу с её токенами.
    provider = setup_tracing(Settings().traces_url, "mechanic-describe-figures")
    try:
        with tracer.start_as_current_span("описание рисунков руководств", attributes={
            "mechanic.limit": args.limit, "mechanic.only": args.only, "mechanic.dry_run": args.dry_run,
        }):
            asyncio.run(_run(args))
    finally:
        if provider is not None:
            provider.shutdown()


if __name__ == "__main__":
    main()
