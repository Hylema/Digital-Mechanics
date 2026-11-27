"use client";

import { useState } from "react";
import { CheckCircle2, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { checkTitle } from "@/features/diagnosis/check-status-meta";
import { sendReport, type ReportKind } from "@/lib/api";
import type { MessageKey } from "@/lib/i18n";
import { useT } from "@/lib/use-t";
import { cn, formatRuDateTime } from "@/lib/utils";
import { useAppStore } from "@/stores/app-store";

const KINDS: ReadonlyArray<{ value: ReportKind; label: MessageKey }> = [
  { value: "wrong_answer", label: "report.wrongAnswer" },
  { value: "no_answer", label: "report.noAnswer" },
  { value: "error", label: "report.error" },
  { value: "other", label: "report.other" },
];

/** Сообщение о проблеме в чате машины: какой чат, что случилось, комментарий. */
export function ReportDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        {/* Форма монтируется при каждом открытии: по умолчанию выбран открытый чат. */}
        {open && <ReportForm onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function ReportForm({ onClose }: { onClose: () => void }) {
  const t = useT();
  const chats = useAppStore((s) => s.chats) ?? [];
  const currentChatId = useAppStore((s) => s.chatId);
  const [chatId, setChatId] = useState(currentChatId ?? chats[0]?.id ?? "");
  const [kind, setKind] = useState<ReportKind>("wrong_answer");
  const [comment, setComment] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sentId, setSentId] = useState<number | null>(null);

  async function submit() {
    setSending(true);
    setError(null);
    try {
      setSentId(await sendReport(chatId, kind, comment.trim()));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("error.unknown"));
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("report.title")}</DialogTitle>
      </DialogHeader>

      <DialogBody className="flex flex-col gap-4">
        {sentId !== null ? (
          <p className="flex items-center gap-2 text-sm text-success">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            {t("report.sent", { n: String(sentId) })}
          </p>
        ) : chats.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("chat.noChats")}</p>
        ) : (
          <>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="report-chat">{t("report.chat")}</Label>
              <Select id="report-chat" value={chatId} onChange={(event) => setChatId(event.target.value)}>
                {chats.map((chat) => (
                  <option key={chat.id} value={chat.id}>
                    {checkTitle(chat.check, t)} · {formatRuDateTime(chat.createdAt)}
                  </option>
                ))}
              </Select>
            </div>

            <div className="flex flex-col gap-1.5">
              <Label>{t("report.kind")}</Label>
              <div className="grid grid-cols-2 gap-1.5">
                {KINDS.map((item) => (
                  <button
                    key={item.value}
                    type="button"
                    onClick={() => setKind(item.value)}
                    className={cn(
                      "rounded-md border px-2 py-2 text-left text-sm transition-colors",
                      kind === item.value ? "border-primary/60 bg-primary/10" : "border-border hover:bg-secondary",
                    )}
                  >
                    {t(item.label)}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <Label htmlFor="report-comment">{t("report.comment")}</Label>
              <Textarea
                id="report-comment"
                value={comment}
                maxLength={2000}
                placeholder={t("report.commentPlaceholder")}
                onChange={(event) => setComment(event.target.value)}
                className="min-h-24 text-base sm:text-sm"
              />
            </div>

            {error !== null && (
              <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-sm text-destructive">
                {error}
              </div>
            )}
          </>
        )}
      </DialogBody>

      <DialogFooter>
        {sentId !== null || chats.length === 0 ? (
          <Button variant="outline" className="h-11 flex-1 sm:flex-none" onClick={onClose}>
            {t("ticket.close")}
          </Button>
        ) : (
          <>
            <Button variant="outline" className="h-11 flex-1 sm:flex-none" onClick={onClose}>
              {t("ticket.cancel")}
            </Button>
            <Button className="h-11 flex-1 sm:flex-none" disabled={sending || !chatId} onClick={() => void submit()}>
              {sending && <Loader2 className="animate-spin" />}
              {t("report.send")}
            </Button>
          </>
        )}
      </DialogFooter>
    </>
  );
}
