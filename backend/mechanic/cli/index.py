"""Пересборка поискового индекса руководств.

Читает data/manuals/manifest.json и PDF рядом с ним, разбирает их (текст,
распознавание страниц-картинок, подписи рисунков, заголовки) и заново собирает
индекс. Сервис агента на это время должен быть остановлен: встроенный Qdrant
держит один процесс. Без остановки сервиса индекс можно собрать в другой папке
(`--qdrant`), проверить его и потом
подставить вместо рабочего.

Запуск: docker compose run --rm backend python -m mechanic.cli.index
"""

import argparse
from pathlib import Path

from mechanic.manuals.index import ManualIndex
from mechanic.observability import setup_tracing, tracer
from mechanic.settings import Settings


def _pages(pages: list[int]) -> str:
    return ", ".join(str(page) for page in pages)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--qdrant", type=Path, help="папка индекса; без неё — рабочая data/qdrant")
    args = parser.parse_args()
    settings = Settings()
    index = ManualIndex(
        settings.manuals_dir, args.qdrant or settings.qdrant_path, settings.models_dir, settings.embedding_model,
        settings.reranker_model,
    )
    if not index.documents():
        print(f"В {settings.manuals_dir / 'manifest.json'} нет документов — индексировать нечего.")
        return
    # Пересборка — один трейс: длительность целиком и по событию на каждый документ.
    provider = setup_tracing(settings.traces_url, "mechanic-index")
    try:
        attributes = {"mechanic.embedding_model": settings.embedding_model}
        with tracer.start_as_current_span("сборка индекса", attributes=attributes) as span:
            for report in index.rebuild():
                span.add_event(report.title, {
                    "pages": report.pages, "chunks": report.chunks, "rows": report.rows, "figures": report.figures,
                    "ocr_pages": len(report.ocr_pages), "image_pages": len(report.image_pages),
                })
                print(
                    f"{report.title}: страниц {report.pages}, фрагментов {report.chunks}, "
                    f"строк нормативов {report.rows}, рисунков {report.figures} "
                    f"(с описанием изображения {report.described_figures})"
                )
                print(f"  заголовков {report.headings}, найдены {report.headings_found_by}")
                if not report.ocr_available:
                    print("  Tesseract не найден: страницы-картинки не распознаны. Запускай пересборку в контейнере бэкенда.")
                if report.ocr_pages:
                    print(f"  распознаны как изображения, страницы: {_pages(report.ocr_pages)}")
                if report.image_pages:
                    print(f"  без текста (в индекс не попали), страницы: {_pages(report.image_pages)}")
    finally:
        index.close()
        if provider is not None:
            provider.shutdown()


if __name__ == "__main__":
    main()
