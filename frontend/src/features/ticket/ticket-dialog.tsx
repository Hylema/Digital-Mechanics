"use client";

import { useState } from "react";
import { CheckCircle2, Loader2 } from "lucide-react";
import { SourceChip } from "@/components/ai-chat/source-chip";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { SegmentedToggle } from "@/components/ui/segmented-toggle";
import { Textarea } from "@/components/ui/textarea";
import { formatRuDateTime } from "@/lib/utils";
import { useAppStore, useSelectedVehicle } from "@/stores/app-store";
import type { TicketDraft, TicketUrgency, Vehicle } from "@/lib/types";
import { PRIORITY_LABELS } from "./priority-badge";
import { StringListEditor } from "./string-list-editor";
import { CheckWarnings, isNoisy } from "@/features/diagnosis/check-warnings";
import { useT } from "@/lib/use-t";

const PRIORITIES: ReadonlyArray<TicketUrgency> = ["low", "medium", "high"];

/** Заявка на дефектовку: механик проверяет черновик, правит и подтверждает отправку. */
export function TicketDialog() {
  const open = useAppStore((s) => s.ticketDialogOpen);
  const draft = useAppStore((s) => s.ticketDraft);
  const closeTicketDialog = useAppStore((s) => s.closeTicketDialog);
  const vehicle = useSelectedVehicle();

  return (
    <Dialog open={open} onOpenChange={(next) => !next && closeTicketDialog()}>
      <DialogContent>
        {/* Форма монтируется при каждом открытии и берёт начальные значения из черновика. */}
        {draft && vehicle && <TicketForm draft={draft} vehicle={vehicle} />}
      </DialogContent>
    </Dialog>
  );
}

function TicketForm({ draft, vehicle }: { draft: TicketDraft; vehicle: Vehicle }) {
  const ticketNumber = useAppStore((s) => s.ticketNumber);
  const check = useAppStore((s) => s.loadedCheck);
  const sending = useAppStore((s) => s.ticketSending);
  const sendError = useAppStore((s) => s.ticketError);
  const confirmTicket = useAppStore((s) => s.confirmTicket);
  const closeTicketDialog = useAppStore((s) => s.closeTicketDialog);
  const isProcessing = useAppStore((s) => s.isProcessing);
  const t = useT();

  const [diagnosis, setDiagnosis] = useState(draft.conclusion);
  const [priority, setPriority] = useState(draft.urgency);
  const [works, setWorks] = useState(draft.operations);
  const [parts, setParts] = useState(draft.spareParts);
  // Запись с помехами: заявка уходит, только если механик отметил, что видел предупреждение.
  const noisy = check !== null && isNoisy(check);
  const [warningAcknowledged, setWarningAcknowledged] = useState(false);

  const sent = ticketNumber !== null;
  const filledWorks = works.map((w) => w.trim()).filter((w) => w.length > 0);
  const filledParts = parts.map((p) => p.trim()).filter((p) => p.length > 0);
  // Работы и ссылки на источники в заявке обязательны, запчасти — нет.
  const canConfirm =
    diagnosis.trim().length > 0 &&
    filledWorks.length > 0 &&
    draft.references.length > 0 &&
    (!noisy || warningAcknowledged);

  function handleConfirm() {
    void confirmTicket({
      conclusion: diagnosis.trim(),
      urgency: priority,
      operations: filledWorks,
      spareParts: filledParts,
      warningAcknowledged,
    });
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("ticket.dialogTitle")}</DialogTitle>
        {sent && (
          <p className="flex items-center gap-1.5 text-sm text-success">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            {t("ticket.sentShort")} <span className="font-mono font-semibold">{ticketNumber}</span>
          </p>
        )}
      </DialogHeader>

      <DialogBody className="flex flex-col gap-4">
        {noisy && check !== null && !sent && (
          <div className="flex flex-col gap-2">
            <CheckWarnings check={check} only="noisy" />
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-0.5 h-4 w-4 shrink-0 accent-primary"
                checked={warningAcknowledged}
                onChange={(e) => setWarningAcknowledged(e.target.checked)}
              />
              {t("ticket.warningAck")}
            </label>
          </div>
        )}
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2 rounded-lg border border-border bg-background p-3 text-sm">
          <div>
            <dt className="text-sm font-semibold">{t("diag.vehicle")}</dt>
            <dd className="text-muted-foreground">
              {vehicle.model} · <span className="font-mono">{vehicle.plate}</span>
            </dd>
          </div>
          <div>
            <dt className="text-sm font-semibold">{t("diag.engine")}</dt>
            <dd className="text-muted-foreground">{vehicle.engine}</dd>
          </div>
          <div>
            <dt className="text-sm font-semibold">{t("ticket.check")}</dt>
            <dd className="text-muted-foreground">
              <span className="font-mono">{draft.sessionId}</span>
              {check && <span className="text-muted-foreground"> · {formatRuDateTime(check.performedAt)}</span>}
            </dd>
          </div>
          <div>
            <dt className="text-sm font-semibold">{t("ticket.faultType")}</dt>
            <dd className="text-muted-foreground">
              {check?.faultName ?? draft.anomalyType}
            </dd>
          </div>
        </dl>

        <div className="flex flex-col gap-1.5">
          <Label htmlFor="ticket-diagnosis">{t("ticket.diagnosis")}</Label>
          <Textarea
            id="ticket-diagnosis"
            value={diagnosis}
            readOnly={sent}
            onChange={(e) => setDiagnosis(e.target.value)}
            className="min-h-24 text-base sm:text-sm"
          />
        </div>

        <div className="flex flex-col gap-1.5">
          <Label>{t("ticket.priority")}</Label>
          {sent ? (
            <span className="text-sm font-medium">{t(PRIORITY_LABELS[priority])}</span>
          ) : (
            <SegmentedToggle
              value={priority}
              options={PRIORITIES.map((value) => ({ value, label: t(PRIORITY_LABELS[value]) }))}
              onChange={setPriority}
              gap="gap-1"
              className="self-start [&>button]:px-3 [&>button]:py-2 [&>button]:text-sm"
            />
          )}
          <p className="text-xs text-muted-foreground">{draft.urgencyReason}</p>
        </div>

        <StringListEditor label={t("ticket.works")} items={works} onChange={setWorks} readOnly={sent} />
        <StringListEditor label={t("ticket.parts")} items={parts} onChange={setParts} readOnly={sent} />

        <div className="flex flex-col gap-1.5">
          <Label>{t("ticket.sources")}</Label>
          <div className="flex flex-wrap gap-1.5">
            {draft.references.map((source) => (
              <SourceChip key={`${source.document}:${source.page}`} source={source} />
            ))}
          </div>
        </div>
        {sendError !== null && (
          <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-sm text-destructive">
            {sendError}
          </div>
        )}
      </DialogBody>

      <DialogFooter>
        {sent ? (
          <Button variant="outline" className="h-11 flex-1 sm:flex-none" onClick={closeTicketDialog}>
            {t("ticket.close")}
          </Button>
        ) : (
          <>
            <Button variant="outline" className="h-11 flex-1 sm:flex-none" onClick={closeTicketDialog}>
              {t("ticket.cancel")}
            </Button>
            <Button
              className="h-11 flex-1 sm:flex-none"
              disabled={!canConfirm || sending || isProcessing}
              onClick={handleConfirm}
            >
              {sending && <Loader2 className="animate-spin" />}
              {t("ticket.confirm")}
            </Button>
          </>
        )}
      </DialogFooter>
    </>
  );
}
