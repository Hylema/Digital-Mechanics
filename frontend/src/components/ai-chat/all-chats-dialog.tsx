"use client";

import { Loader2, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { CHECK_STATUS_META, checkTitle } from "@/features/diagnosis/check-status-meta";
import { useT } from "@/lib/use-t";
import { cn, formatRuDateTime } from "@/lib/utils";
import { useAppStore } from "@/stores/app-store";

/** Все чаты машины, включая свёрнутые: открыть или удалить. */
export function AllChatsDialog() {
  const t = useT();
  const open = useAppStore((s) => s.allChatsOpen);
  const setOpen = useAppStore((s) => s.setAllChatsOpen);
  const chats = useAppStore((s) => s.chats);
  const chatId = useAppStore((s) => s.chatId);
  const openChat = useAppStore((s) => s.openChat);
  const deleteChat = useAppStore((s) => s.deleteChat);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("chat.allChatsTitle")}</DialogTitle>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-2">
          {chats !== null && chats.length === 0 && (
            <p className="text-sm text-muted-foreground">{t("chat.noChats")}</p>
          )}
          {(chats ?? []).map((chat) => (
            <div
              key={chat.id}
              className={cn(
                "flex items-center gap-2 rounded-md border p-2",
                chat.id === chatId ? "border-primary/40 bg-secondary" : "border-border",
              )}
            >
              <span className={cn("h-2.5 w-2.5 shrink-0 rounded-full", CHECK_STATUS_META[chat.check.status].dot)} />
              <button
                type="button"
                className="min-w-0 flex-1 text-left text-sm"
                onClick={() => {
                  setOpen(false);
                  if (chat.id !== chatId || chat.minimized) void openChat(chat.id);
                }}
              >
                <span className="block truncate font-medium">{checkTitle(chat.check, t)}</span>
                <span className="block text-xs text-muted-foreground">
                  {formatRuDateTime(chat.createdAt)}
                  {chat.minimized && ` · ${t("chat.minimized")}`}
                  {chat.ticketNumber !== null && ` · ${chat.ticketNumber}`}
                </span>
              </button>
              {chat.running ? (
                <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />
              ) : (
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={t("chat.delete")}
                  title={t("chat.delete")}
                  className="h-10 w-10 shrink-0 text-muted-foreground hover:text-destructive"
                  onClick={() => {
                    if (window.confirm(t("chat.deleteConfirm"))) void deleteChat(chat.id);
                  }}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              )}
            </div>
          ))}
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}
