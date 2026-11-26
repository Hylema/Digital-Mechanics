"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, Loader2, XCircle } from "lucide-react";
import { isMessageKey } from "@/lib/i18n";
import type { ChatMessage } from "@/lib/types";
import { StepBubble } from "./step-bubble";
import { useT } from "@/lib/use-t";

type StepMessage = Extract<ChatMessage, { kind: "step" }>;

/**
 * Подряд идущие шаги агента одной строкой: пока агент работает — текущий шаг,
 * после — число шагов. По нажатию раскрывается полный список. Ошибки шагов видны
 * и в свёрнутом виде.
 */
export function StepGroup({ steps }: { steps: StepMessage[] }) {
  const [open, setOpen] = useState(false);
  const t = useT();
  const running = steps.findLast((step) => step.status === "running");
  const errors = steps.filter((step) => step.status === "error").length;

  if (steps.length === 1) {
    const [step] = steps;
    return <StepBubble label={step.label} detail={step.detail} status={step.status} />;
  }

  return (
    <div className="chat-msg-in min-w-0 px-1 text-xs text-muted-foreground">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex min-h-8 w-full min-w-0 items-center gap-1.5 text-left hover:text-foreground"
      >
        {open ? <ChevronDown className="h-3.5 w-3.5 shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" />}
        {running ? (
          <>
            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-primary" />
            <span className="min-w-0 truncate">
              <span className="font-medium text-foreground/80">
                {isMessageKey(running.label) ? t(running.label) : running.label}
              </span>
              {running.detail && <span> · {running.detail}</span>}
            </span>
          </>
        ) : (
          <span className="font-medium text-foreground/80">{t("steps.count", { n: steps.length })}</span>
        )}
        {errors > 0 && (
          <span className="flex shrink-0 items-center gap-1 text-destructive">
            <XCircle className="h-3.5 w-3.5" />
            {t("steps.errors", { n: errors })}
          </span>
        )}
      </button>
      {open && (
        <div className="mt-1 flex flex-col gap-1 border-l border-border pl-2">
          {steps.map((step) => (
            <StepBubble key={step.id} label={step.label} detail={step.detail} status={step.status} />
          ))}
        </div>
      )}
    </div>
  );
}
