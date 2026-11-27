"use client";

import { useState } from "react";
import { ChevronLeft, ChevronRight, FileText } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { manualPageImageUrl } from "@/lib/api";
import { useAppStore, useManualOf } from "@/stores/app-store";
import type { Manual, SourceRef } from "@/lib/types";
import { useT } from "@/lib/use-t";

/**
 * Просмотр страницы руководства, на которую сослался агент. Открывается поверх
 * чата и заявки: на телефоне — на весь экран.
 */
export function SourceViewer() {
  const source = useAppStore((s) => s.openedSource);
  const closeSource = useAppStore((s) => s.closeSource);
  const manual = useManualOf(source);

  return (
    <Dialog open={source !== null} onOpenChange={(next) => !next && closeSource()}>
      <DialogContent className="sm:h-[88vh] sm:max-w-3xl">
        {source && <SourcePage key={`${source.document}:${source.page}`} source={source} manual={manual} />}
      </DialogContent>
    </Dialog>
  );
}

function SourcePage({ source, manual }: { source: SourceRef; manual: Manual | null }) {
  // Листать можно от страницы, на которую сослался агент.
  const [page, setPage] = useState(source.page);
  const t = useT();

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-start gap-2">
          <FileText className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
          <span className="min-w-0 break-words leading-snug">{source.document}</span>
        </DialogTitle>
      </DialogHeader>

      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-4 py-2 sm:px-6">
        <Button
          variant="outline"
          size="icon"
          aria-label={t("viewer.prev")}
          className="h-10 w-10"
          disabled={page <= 1}
          onClick={() => setPage(page - 1)}
        >
          <ChevronLeft />
        </Button>
        <span className="font-mono text-sm">{t("common.page", { n: page })}</span>
        <Button
          variant="outline"
          size="icon"
          aria-label={t("viewer.next")}
          className="h-10 w-10"
          onClick={() => setPage(page + 1)}
        >
          <ChevronRight />
        </Button>
      </div>

      {manual !== null ? (
        // Страница картинкой, а не PDF во фрейме: на телефоне встроенный просмотрщик PDF
        // открывает только первую страницу (iOS) или не открывает файл вовсе (Android).
        <div className="min-h-0 flex-1 overflow-auto bg-muted/40">
          {/* eslint-disable-next-line @next/next/no-img-element -- картинка страницы с бэкенда, оптимизация Next не нужна */}
          <img
            key={page}
            alt={`${source.document}, ${t("common.page", { n: page })}`}
            src={manualPageImageUrl(manual.id, page, [])}
            className="mx-auto block h-auto w-full max-w-3xl bg-white"
          />
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 items-center justify-center bg-muted/40 p-4 text-center text-sm text-muted-foreground">
          {t("viewer.noFile")}
        </div>
      )}
    </>
  );
}
