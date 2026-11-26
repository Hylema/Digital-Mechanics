"use client";

import { Loader2, MessagesSquare, Minus } from "lucide-react";
import { CHECK_STATUS_META, checkTitle } from "@/features/diagnosis/check-status-meta";
import { useT } from "@/lib/use-t";
import { cn, formatRuDateTime } from "@/lib/utils";
import { useAppStore } from "@/stores/app-store";

/**
 * Вкладки чатов машины полосой над чатом, новые слева: открыть прежний разбор без
 * нового запроса к агенту или свернуть вкладку. Свёрнутые и удаление — в списке всех чатов.
 */
export function ChatHistory() {
  const t = useT();
  const chats = useAppStore((s) => s.chats);
  const chatId = useAppStore((s) => s.chatId);
  const openChat = useAppStore((s) => s.openChat);
  const minimizeChat = useAppStore((s) => s.minimizeChat);
  const setAllChatsOpen = useAppStore((s) => s.setAllChatsOpen);

  if (chats !== null && chats.length === 0) return null;
  const tabs = (chats ?? []).filter((chat) => !chat.minimized);

  return (
    <div className="flex shrink-0 items-center border-b border-border">
      {chats === null ? (
        <Loader2 className="mx-3 my-3 h-4 w-4 animate-spin text-muted-foreground" />
      ) : (
        <ul className="scrollbar-hidden flex min-w-0 flex-1 gap-1.5 overflow-x-auto py-2 pl-3 pr-2">
          {tabs.map((chat) => (
            <li
              key={chat.id}
              className={cn(
                // Мягкая подсветка вкладки: фон и тонкая обводка вместо красной рамки.
                "flex shrink-0 items-center rounded-md transition-colors",
                chat.id === chatId ? "bg-secondary ring-1 ring-inset ring-border" : "bg-muted/40 hover:bg-secondary",
              )}
            >
              <button
                type="button"
                onClick={() => {
                  if (chat.id !== chatId) void openChat(chat.id);
                }}
                className="flex max-w-60 items-center gap-2 py-1.5 pl-2.5 pr-1 text-left text-sm"
              >
                <span className={cn("h-2 w-2 shrink-0 rounded-full", CHECK_STATUS_META[chat.check.status].dot)} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{checkTitle(chat.check, t)}</span>
                  <span className="block text-xs text-muted-foreground">{formatRuDateTime(chat.createdAt)}</span>
                </span>
                {chat.running ? (
                  <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />
                ) : (
                  chat.ticketNumber !== null && (
                    <span className="shrink-0 font-mono text-xs text-muted-foreground">{chat.ticketNumber}</span>
                  )
                )}
              </button>
              <button
                type="button"
                aria-label={t("chat.minimize")}
                title={t("chat.minimize")}
                onClick={() => void minimizeChat(chat.id)}
                className="flex h-9 w-8 shrink-0 items-center justify-center text-muted-foreground hover:text-foreground disabled:opacity-40"
              >
                <Minus className="h-4 w-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {chats !== null && (
        <button
          type="button"
          onClick={() => setAllChatsOpen(true)}
          aria-label={t("chat.allChats")}
          title={t("chat.allChats")}
          className="flex h-10 shrink-0 items-center gap-1 border-l border-border px-3 text-xs text-muted-foreground hover:bg-secondary hover:text-foreground"
        >
          <MessagesSquare className="h-4 w-4" />
          {chats.length}
        </button>
      )}
    </div>
  );
}
