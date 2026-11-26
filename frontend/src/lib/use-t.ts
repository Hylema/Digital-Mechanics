"use client";

import { useCallback } from "react";
import { translate, type MessageKey } from "@/lib/i18n";
import { useAppStore } from "@/stores/app-store";

/** Перевод строк интерфейса на выбранный язык. */
export function useT(): (key: MessageKey, vars?: Record<string, string | number>) => string {
  const language = useAppStore((s) => s.language);
  return useCallback((key, vars) => translate(language, key, vars), [language]);
}
