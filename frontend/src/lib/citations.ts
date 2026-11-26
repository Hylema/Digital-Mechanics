import type { Citation, CitationMarker } from "./types";

/** Ссылка-сноска в markdown ответа: «[1](#cite-1)». Markdown превращает её в кнопку сноски. */
export const CITE_PREFIX = "#cite-";

/**
 * Ответ агента со сносками вместо ссылок: «[Руководство, стр. 28]» → «[1]». Ссылки
 * заменяются по порядку появления: одна и та же запись в разных местах ответа может
 * вести к разным сноскам (разные места одной страницы). Ссылки, которые бэкенд не
 * подтвердил, остаются как написаны.
 */
export function withFootnotes(content: string, markers: CitationMarker[]): string {
  let result = "";
  let rest = content;
  for (const marker of markers) {
    const at = rest.indexOf(marker.text);
    if (at < 0) continue;
    const footnotes = marker.numbers.map((number) => `[${number}](${CITE_PREFIX}${number})`).join("");
    result += rest.slice(0, at) + footnotes;
    rest = rest.slice(at + marker.text.length);
  }
  return result + rest;
}

/** Номера выделенных строк на странице: по ним бэкенд рисует рамку на изображении страницы. */
export function highlightedLines(citation: Citation): number[] {
  return citation.highlight.map((index) => citation.firstLine + index);
}

/** Текст выделенного места одной строкой — для списка источников под ответом. */
export function citationExcerpt(citation: Citation): string {
  const lines = citation.highlight.length > 0 ? citation.highlight.map((index) => citation.lines[index]) : [];
  return lines.join(" ");
}
