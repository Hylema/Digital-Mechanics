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
    for report in index.rebuild():
        print(f"{report.title}: страниц {report.pages}, фрагментов {report.chunks}, рисунков {report.figures}")
        found_by = "по оформлению шрифта" if report.headings_styled else "по нумерации разделов"
        print(f"  заголовков {report.headings}, найдены {found_by}")
        if not report.ocr_available:
            print("  Tesseract не найден: страницы-картинки не распознаны. Запускай пересборку в контейнере бэкенда.")
        if report.ocr_pages:
            print(f"  распознаны как изображения, страницы: {_pages(report.ocr_pages)}")
        if report.image_pages:
            print(f"  без текста (в индекс не попали), страницы: {_pages(report.image_pages)}")
    index.close()


if __name__ == "__main__":
    main()
