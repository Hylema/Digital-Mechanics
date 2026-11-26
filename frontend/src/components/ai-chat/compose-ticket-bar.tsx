"use client";

import { ClipboardList } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/use-t";
import { useAppStore, useSelectedVehicle } from "@/stores/app-store";
import { CheckWarnings, isFaultMismatch, isLowConfidence } from "@/features/diagnosis/check-warnings";

/**
 * Кнопка «Составить заявку»: появляется, когда агент получил результат с отклонением,
 * а черновика и отправленной заявки ещё нет. Нажатие просит агента собрать черновик.
 */
export function ComposeTicketBar() {
  const t = useT();
  const composeTicket = useAppStore((s) => s.composeTicket);
  const check = useAppStore((s) => s.loadedCheck);
  const fuel = useSelectedVehicle()?.fuel ?? "";
  // По этой проверке заявка уже отправлена из другого чата: вторая не нужна.
  const sentElsewhere = useAppStore((s) =>
    s.loadedCheck !== null &&
    (s.tickets ?? []).some((ticket) => ticket.number !== null && ticket.check.id === s.loadedCheck?.id),
  );
  const visible = useAppStore((s) => {
    const chat = s.chats?.find((item) => item.id === s.chatId);
    return (
      chat !== undefined &&
      chat.diagnosedStatus === "anomaly" &&
      s.ticketDraft === null &&
      s.ticketNumber === null &&
      !s.isProcessing
    );
  });
  if (!visible || sentElsewhere) return null;
  // Сервис не уверен или тип неисправности не подходит двигателю: вместо кнопки — причина.
  if (check !== null && (isLowConfidence(check) || isFaultMismatch(check, fuel))) {
    return (
      <div className="mx-auto w-full max-w-3xl px-3 pt-2">
        <CheckWarnings check={check} only="blocking" />
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-3xl px-3 pt-2">
      <Button className="h-11 w-full" onClick={() => void composeTicket()}>
        <ClipboardList />
        {t("ticket.compose")}
      </Button>
    </div>
  );
}
