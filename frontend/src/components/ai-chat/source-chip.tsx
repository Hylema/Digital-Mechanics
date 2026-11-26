"use client";

import { FileText } from "lucide-react";
import { cn } from "@/lib/utils";
import { useAppStore } from "@/stores/app-store";
import type { SourceRef } from "@/lib/types";
import { useT } from "@/lib/use-t";

/** Ссылка на источник «документ, страница»: по нажатию открывает просмотр страницы. */
export function SourceChip({ source, className }: { source: SourceRef; className?: string }) {
  const t = useT();
  const openSource = useAppStore((s) => s.openSource);

  return (
    <button
      type="button"
      onClick={() => openSource(source)}
      title={`${source.document}, ${t("common.page", { n: source.page })}`}
      className={cn(
        "inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-md border border-primary/25 bg-primary/5 px-2 py-1 text-left text-xs text-foreground transition-colors hover:bg-primary/10",
        className,
      )}
    >
      <FileText className="h-3.5 w-3.5 shrink-0 text-primary" />
      <span className="truncate">{source.document}</span>
      <span className="shrink-0 font-mono text-[11px] text-muted-foreground">{t("common.page", { n: source.page })}</span>
    </button>
  );
}
