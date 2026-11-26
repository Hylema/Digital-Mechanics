import { AlertTriangle, CheckCircle2, MicOff, type LucideIcon } from "lucide-react";
import type { MessageKey } from "@/lib/i18n";
import type { CheckStatus, DiagnosticCheck, RecordingQuality } from "@/lib/types";

interface CheckStatusMeta {
  label: MessageKey;
  icon: LucideIcon;
  /** Классы плашки статуса: фон, рамка, цвет текста. */
  badge: string;
  /** Цвет точки и столбика в истории проверок. */
  dot: string;
  /** Заливка точки на графике оценки. */
  fill: string;
}

export const CHECK_STATUS_META: Record<CheckStatus, CheckStatusMeta> = {
  normal: {
    label: "status.normal",
    icon: CheckCircle2,
    badge: "border-success/35 bg-success/10 text-success",
    dot: "bg-success",
    fill: "fill-success",
  },
  anomaly: {
    label: "status.anomaly",
    icon: AlertTriangle,
    badge: "border-destructive/35 bg-destructive/10 text-destructive",
    dot: "bg-destructive",
    fill: "fill-destructive",
  },
  check_failed: {
    label: "status.check_failed",
    icon: MicOff,
    badge: "border-warning/50 bg-warning/15 text-foreground",
    dot: "bg-warning",
    fill: "fill-warning",
  },
};

export const RECORDING_QUALITY_LABELS: Record<RecordingQuality, MessageKey> = {
  good: "quality.good",
  warning: "quality.warning",
  bad: "quality.bad",
};

/** Подпись проверки в списках: тип неисправности, а без неисправности — статус. */
export function checkTitle(check: DiagnosticCheck, t: (key: MessageKey) => string): string {
  return check.faultName ?? t(CHECK_STATUS_META[check.status].label);
}
