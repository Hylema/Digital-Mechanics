"use client";

import { useAppStore } from "@/stores/app-store";
import { ChatBody } from "./chat-body";
import { ChatHistory } from "./chat-history";
import { AllChatsDialog } from "./all-chats-dialog";
import { ChatInput } from "./chat-input";
import { ComposeTicketBar } from "./compose-ticket-bar";

export function AiChat() {
  const isProcessing = useAppStore((s) => s.isProcessing);
  const chatId = useAppStore((s) => s.chatId);

  return (
    <div className="relative flex h-full min-h-0 flex-col bg-card">
      <ChatHistory />
      <ChatBody />
      <ComposeTicketBar />
      <ChatInput key={chatId ?? "no-chat"} />
      <AllChatsDialog />
      {/* Оверлей-подсветка «агент работает»: дышащая рамка поверх всей колонки чата. */}
      {isProcessing && (
        <div className="chat-working pointer-events-none absolute inset-0 z-20" />
      )}
    </div>
  );
}
