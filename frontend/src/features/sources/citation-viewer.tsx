"use client";

import { FileText } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { manualPageImageUrl } from "@/lib/api";
import { highlightedLines } from "@/lib/citations";
import { cn } from "@/lib/utils";
import { useAppStore, useManualOf } from "@/stores/app-store";
import type { Citation, Manual } from "@/lib/types";
import { useT } from "@/lib/use-t";

/**
 * Карточка сноски: место на странице руководства, на которое ссылается агент. Сверху —
 * строки страницы с выделенным местом, ниже — изображение страницы с той же рамкой.
 * Страницу целиком можно открыть в просмотре PDF.
 */
export function CitationViewer() {
  const citation = useAppStore((s) => s.openedCitation);
  const closeCitation = useAppStore((s) => s.closeCitation);
  const manual = useManualOf(citation);

  return (
    <Dialog open={citation !== null} onOpenChange={(next) => !next && closeCitation()}>
      <DialogContent className="sm:max-w-3xl">
        {citation && <CitationPlace citation={citation} manual={manual} />}
      </DialogContent>
    </Dialog>
  );
}

function CitationPlace({ citation, manual }: { citation: Citation; manual: Manual | null }) {
  const closeCitation = useAppStore((s) => s.closeCitation);
  const openSource = useAppStore((s) => s.openSource);
  const t = useT();

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-start gap-2">
          <span className="inline-flex h-6 min-w-6 shrink-0 items-center justify-center rounded bg-primary/10 px-1 font-mono text-xs font-semibold text-primary">
            {citation.number}
          </span>
          <FileText className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
          <span className="min-w-0 break-words leading-snug">{citation.document}</span>
        </DialogTitle>
        <span className="font-mono text-xs text-muted-foreground">{t("common.page", { n: citation.page })}</span>
      </DialogHeader>

      <DialogBody className="flex flex-col gap-3">
        {/* Текст цитаты — только когда изображения страницы нет: иначе он дублирует подсветку на странице. */}
        {manual === null && (
          <div className="rounded-md border border-border bg-secondary/40 p-3 text-sm leading-relaxed">
            {citation.lines.map((line, index) => (
              <p
                key={index}
                className={cn(
                  citation.highlight.includes(index)
                    ? "rounded-sm bg-warning/25 px-1 text-foreground"
                    : "px-1 text-muted-foreground",
                )}
              >
                {line}
              </p>
            ))}
          </div>
        )}
        {manual !== null && (
          // eslint-disable-next-line @next/next/no-img-element -- изображение отрисовывает бэкенд, оптимизация Next не нужна
          <img
            src={manualPageImageUrl(manual.id, citation.page, citation.ocr ? [] : highlightedLines(citation))}
            alt={`${citation.document}, ${t("common.page", { n: citation.page })}`}
            className="w-full rounded-md border border-border bg-white"
          />
        )}
      </DialogBody>

      {manual !== null && (
        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => {
              closeCitation();
              openSource({ document: citation.document, page: citation.page });
            }}
          >
            {t("viewer.openPage")}
          </Button>
        </DialogFooter>
      )}
    </>
  );
}
