"use client";

import { useState } from "react";
import { ChevronDown, FileText } from "lucide-react";
import { citationExcerpt } from "@/lib/citations";
import { cn } from "@/lib/utils";
import type { Citation } from "@/lib/types";
import { useT } from "@/lib/use-t";

/**
 * Источники ответа под текстом: свёрнутая строка «Источники: N», по нажатию — список
 * сносок с документом, страницей и выделенным местом. Сноска открывает карточку места.
 */
export function CitationList({
  citations,
  onOpen,
}: {
  citations: Citation[];
  onOpen: (citation: Citation) => void;
}) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="mt-2.5 border-t border-border/60 pt-2">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
        className="flex min-h-8 items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground transition-colors hover:text-foreground"
      >
        {t("sources.count", { n: citations.length })}
        <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", expanded && "rotate-180")} />
      </button>
      {expanded && (
        <ol className="mt-1 flex flex-col gap-1">
          {citations.map((citation) => {
            const excerpt = citationExcerpt(citation);
            return (
              <li key={citation.number}>
                <button
                  type="button"
                  onClick={() => onOpen(citation)}
                  className="flex w-full items-start gap-2 rounded-md border border-primary/25 bg-primary/5 px-2 py-1.5 text-left text-xs transition-colors hover:bg-primary/10"
                >
                  <span className="mt-px inline-flex h-5 min-w-5 shrink-0 items-center justify-center rounded bg-primary/10 px-1 font-mono text-[11px] font-semibold text-primary">
                    {citation.number}
                  </span>
                  <span className="flex min-w-0 flex-col gap-0.5">
                    <span className="flex min-w-0 items-center gap-1.5 text-foreground">
                      <FileText className="h-3.5 w-3.5 shrink-0 text-primary" />
                      <span className="truncate">{citation.document}</span>
                      <span className="shrink-0 font-mono text-[11px] text-muted-foreground">{t("common.page", { n: citation.page })}</span>
                    </span>
                    {excerpt && <span className="line-clamp-2 text-muted-foreground">«{excerpt}»</span>}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
