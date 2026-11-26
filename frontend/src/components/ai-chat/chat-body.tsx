"use client";

import { useEffect, useRef } from "react";
import type { ChatMessage } from "@/lib/types";
import { useAppStore } from "@/stores/app-store";
import { MessageBubble } from "./message-bubble";
import { StepGroup } from "./step-group";

const STICK_TO_BOTTOM_THRESHOLD_PX = 80;

export function ChatBody() {
  const messages = useAppStore((s) => s.messages);
  const isProcessing = useAppStore((s) => s.isProcessing);
  const chatId = useAppStore((s) => s.chatId);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickToBottomRef = useRef(true);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    stickToBottomRef.current = distanceFromBottom <= STICK_TO_BOTTOM_THRESHOLD_PX;
  };

  // Чтение scrollHeight переносим в rAF: один пересчёт layout'а на кадр, а не
  // на каждый флаш стрима агента.
  useEffect(() => {
    if (!stickToBottomRef.current) return;
    const frame = requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (el && stickToBottomRef.current) el.scrollTop = el.scrollHeight;
    });
    return () => cancelAnimationFrame(frame);
  }, [messages, isProcessing]);

  useEffect(() => {
    stickToBottomRef.current = true;
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [chatId]);

  return (
    <div
      ref={scrollRef}
      onScroll={handleScroll}
      className="min-w-0 flex-1 overflow-y-auto overflow-x-hidden px-3 py-4 [contain:layout]"
    >
      <div className="mx-auto max-w-3xl space-y-3">
        {groupSteps(messages).map((item) =>
          Array.isArray(item) ? <StepGroup key={item[0].id} steps={item} /> : <MessageBubble key={item.id} msg={item} />,
        )}
        {isProcessing && <ThinkingIndicator />}
      </div>
    </div>
  );
}

function ThinkingIndicator() {
  return (
    <div className="flex items-center gap-1 px-1 py-1.5">
      <span className="chat-dot h-1.5 w-1.5 rounded-full bg-primary/70" style={{ animationDelay: "0ms" }} />
      <span className="chat-dot h-1.5 w-1.5 rounded-full bg-primary/70" style={{ animationDelay: "160ms" }} />
      <span className="chat-dot h-1.5 w-1.5 rounded-full bg-primary/70" style={{ animationDelay: "320ms" }} />
    </div>
  );
}

type StepMessage = Extract<ChatMessage, { kind: "step" }>;

/** Подряд идущие шаги агента собираются в одну группу; остальные сообщения остаются как есть. */
function groupSteps(messages: ChatMessage[]): Array<ChatMessage | StepMessage[]> {
  const items: Array<ChatMessage | StepMessage[]> = [];
  for (const message of messages) {
    const last = items.at(-1);
    if (message.kind === "step" && Array.isArray(last)) last.push(message);
    else items.push(message.kind === "step" ? [message] : message);
  }
  return items;
}
