"use client";

import { ChevronRight, Loader2 } from "lucide-react";
import { PriorityBadge } from "@/features/ticket/priority-badge";
import type { MessageKey } from "@/lib/i18n";
import type { VehicleTicket } from "@/lib/types";
import { useT } from "@/lib/use-t";
import { cn, formatRuDateTime } from "@/lib/utils";
import { useAppStore } from "@/stores/app-store";
import { checkTitle } from "./check-status-meta";

/**
 * Блок заявок машины: черновики (ждут подтверждения механика) и отправленные в ТОиР.
 * Нажатие открывает чат заявки и её карточку: черновик там можно править, отправленную — нет.
 */
export function VehicleTickets() {
  const t = useT();
  const tickets = useAppStore((s) => s.tickets);
  const drafts = (tickets ?? []).filter((ticket) => ticket.number === null);
  const sent = (tickets ?? []).filter((ticket) => ticket.number !== null);

  return (
    <section className="rounded-lg border border-border bg-card p-3">
      <h2 className="text-sm font-semibold">{t("diag.tickets")}</h2>
      {tickets === null && <Loader2 className="mt-3 h-4 w-4 animate-spin text-muted-foreground" />}
      {tickets !== null && tickets.length === 0 && (
        <p className="mt-2 text-sm text-muted-foreground">{t("diag.noTickets")}</p>
      )}
      <TicketGroup title="diag.drafts" tickets={drafts} />
      <TicketGroup title="diag.sentTickets" tickets={sent} />
    </section>
  );
}

function TicketGroup({ title, tickets }: { title: MessageKey; tickets: VehicleTicket[] }) {
  const t = useT();
  const openChat = useAppStore((s) => s.openChat);
  const openTicketDialog = useAppStore((s) => s.openTicketDialog);
  if (tickets.length === 0) return null;

  async function openTicket(chatId: string) {
    await openChat(chatId);
    if (useAppStore.getState().chatId === chatId) openTicketDialog();
  }

  return (
    <div className="mt-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t(title)}</h3>
      <ul className="mt-1.5 flex flex-col gap-2">
        {tickets.map((ticket) => (
          <li key={ticket.chatId}>
            <button
              type="button"
              disabled={!ticket.chatOpen}
              onClick={() => void openTicket(ticket.chatId)}
              className={cn(
                // Каждая заявка — отдельная карточка: видно, где одна кончается и куда нажимать.
                "flex w-full items-center gap-2 rounded-md border border-border bg-background p-2.5 text-left text-sm transition-colors",
                ticket.chatOpen ? "hover:border-primary/40 hover:bg-secondary" : "opacity-70",
              )}
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate">
                  {ticket.number !== null && <span className="font-mono font-semibold">{ticket.number} · </span>}
                  {checkTitle(ticket.check, t)}
                </span>
                <span className="block text-xs text-muted-foreground">
                  {ticket.number !== null ? t("diag.ticketSentMark") : t("diag.ticketDraftMark")}
                  {" · "}
                  {formatRuDateTime(ticket.check.performedAt)}
                  {!ticket.chatOpen && ` · ${t("diag.chatDeleted")}`}
                </span>
              </span>
              <PriorityBadge priority={ticket.draft.urgency} className="shrink-0" />
              {ticket.chatOpen && <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
