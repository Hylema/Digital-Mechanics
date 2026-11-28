"""Системный промпт чата: оглавление руководств на двигатель машины в конце. Модель не вызывается."""

from mechanic.agent.prompts import contents_block
from mechanic.domain import ManualContents, TocEntry


def test_contents_block_lists_documents_with_pages() -> None:
    block = contents_block("ЯМЗ-536", [
        ManualContents(document="536.3902150 РЭ", entries=[TocEntry(page=49, heading="Система смазки")]),
        ManualContents(document="536.01.02 РК", entries=[TocEntry(page=411, heading="Регулировка тепловых зазоров")]),
    ])
    assert block.strip().startswith("<оглавление_руководств>") and block.strip().endswith("</оглавление_руководств>")
    assert "Руководства на двигатель ЯМЗ-536" in block
    assert "536.3902150 РЭ\nстр. 49 — Система смазки" in block
    assert "536.01.02 РК\nстр. 411 — Регулировка тепловых зазоров" in block
