"use client";

import { AlertTriangle } from "lucide-react";
import type { MessageKey } from "@/lib/i18n";
import type { DiagnosticCheck } from "@/lib/types";
import { useT } from "@/lib/use-t";
import { useSelectedVehicle } from "@/stores/app-store";

/**
 * Ниже этой уверенности сервиса заявки по проверке нет, нужна повторная проверка.
 * Тот же порог, что TICKET_MIN_CONFIDENCE на бэкенде (agent/wording.py).
 */
export const TICKET_MIN_CONFIDENCE = 0.5;

/** Отклонение, по которому заявку не оформить: сервис не уверен. */
export function isLowConfidence(check: DiagnosticCheck): boolean {
  return check.status === "anomaly" && check.confidence !== null && check.confidence < TICKET_MIN_CONFIDENCE;
}

/**
 * Типы неисправностей, возможные только у двигателя на одном топливе. Тот же список,
 * что FUEL_ONLY_FAULTS на бэкенде (agent/wording.py).
 */
const FUEL_ONLY_FAULTS: Record<string, string> = { F08: "дизель", F12: "бензин", F13: "бензин" };

/** Тип неисправности не подходит двигателю машины: это ошибка диагностики, заявки нет. */
export function isFaultMismatch(check: DiagnosticCheck, fuel: string): boolean {
  const needed = check.faultCode === null ? undefined : FUEL_ONLY_FAULTS[check.faultCode];
  return check.status === "anomaly" && needed !== undefined && needed !== fuel;
}

/** Запись с помехами: предупреждение показывается всегда, заявка — после подтверждения механика. */
export function isNoisy(check: DiagnosticCheck): boolean {
  return check.recordingQuality === "warning";
}

/** Предупреждения по проверке: низкая уверенность сервиса и помехи в записи. */
export function CheckWarnings({ check, only }: { check: DiagnosticCheck; only?: "blocking" | "noisy" }) {
  const t = useT();
  const fuel = useSelectedVehicle()?.fuel ?? "";
  const notes: MessageKey[] = [];
  if (only !== "noisy" && isFaultMismatch(check, fuel)) notes.push("diag.faultMismatch");
  if (only !== "noisy" && isLowConfidence(check)) notes.push("diag.lowConfidence");
  if (only !== "blocking" && isNoisy(check)) notes.push("diag.noisyRecording");
  if (notes.length === 0) return null;
  return (
    <div className="flex flex-col gap-1.5">
      {notes.map((key) => (
        <p
          key={key}
          className="flex gap-2 rounded-md border border-warning/50 bg-warning/10 p-2 text-sm leading-snug text-foreground"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          {t(key)}
        </p>
      ))}
    </div>
  );
}
