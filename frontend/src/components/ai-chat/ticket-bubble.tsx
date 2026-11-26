"use client";

import { CheckCircle2, ClipboardList } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAppStore } from "@/stores/app-store";
import { PriorityBadge } from "@/features/ticket/priority-badge";
import { AgentBubble } from "./agent-bubble";
import { useT } from "@/lib/use-t";

/** Черновик заявки в ленте чата: краткая сводка и переход к форме подтверждения. */
export function TicketDraftBubble() {
  const draft = useAppStore((s) => s.ticketDraft);
  const faultName = useAppStore((s) => s.loadedCheck?.faultName ?? null);
  const ticketNumber = useAppStore((s) => s.ticketNumber);
  const ticketConfirmed = useAppStore((s) => s.ticketConfirmed);
  const openTicketDialog = useAppStore((s) => s.openTicketDialog);
  const t = useT();
  if (!draft) return null;

  return (
    <AgentBubble bubbleClass="border border-primary/30 bg-primary/5 text-sm">
      <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        <ClipboardList className="h-3.5 w-3.5 shrink-0 text-primary" />
        {ticketNumber ? t("ticket.dialogTitle") : t("ticket.draftTitle")}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <span className="font-medium">
          {ticketNumber !== null && <span className="font-mono">{ticketNumber} · </span>}
          {faultName ?? draft.anomalyType}
        </span>
        <PriorityBadge priority={draft.urgency} />
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        {t("ticket.summary", { w: draft.operations.length, p: draft.spareParts.length, s: draft.references.length })}
      </p>
      <Button
        className="mt-3 w-full sm:w-auto"
        variant={ticketNumber || ticketConfirmed ? "outline" : "default"}
        onClick={openTicketDialog}
      >
        {ticketNumber ? t("ticket.open") : ticketConfirmed ? t("ticket.confirmed") : t("ticket.review")}
      </Button>
    </AgentBubble>
  );
}

/** Заявка принята ТОиР: показываем выданный номер. */
export function TicketSentBubble({ ticketNumber }: { ticketNumber: string }) {
  const t = useT();
  return (
    <AgentBubble bubbleClass="border border-success/30 bg-success/10 text-sm">
      <div className="flex items-center gap-2">
        <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />
        <span>
          {t("ticket.sent")} <span className="font-mono font-semibold">{ticketNumber}</span>
        </span>
      </div>
    </AgentBubble>
  );
}
