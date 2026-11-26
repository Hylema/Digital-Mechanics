import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import { isMessageKey } from "@/lib/i18n";
import type { StepStatus } from "@/lib/types";
import { useT } from "@/lib/use-t";

/**
 * Шаг работы агента одной компактной строкой: что делает и над чем. Пока шаг
 * идёт — спиннер, по завершении — галочка, при ошибке инструмента — крестик.
 */
export function StepBubble({
  label,
  detail,
  status,
}: {
  label: string;
  detail: string | null;
  status: StepStatus;
}) {
  const t = useT();
  return (
    <div className="chat-msg-in flex min-w-0 items-start gap-1.5 px-1 text-xs text-muted-foreground">
      {status === "running" && <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin text-primary" />}
      {status === "done" && <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" />}
      {status === "error" && <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-destructive" />}
      <span className="min-w-0 break-words">
        <span className="font-medium text-foreground/80">{isMessageKey(label) ? t(label) : label}</span>
        {detail && <span> · {detail}</span>}
      </span>
    </div>
  );
}
