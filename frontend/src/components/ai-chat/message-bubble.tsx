import { memo } from "react";
import { withFootnotes } from "@/lib/citations";
import { cn } from "@/lib/utils";
import type { ChatMessage } from "@/lib/types";
import { useAppStore } from "@/stores/app-store";
import { AgentBubble } from "./agent-bubble";
import { CitationList } from "./citation-list";
import { Markdown } from "./markdown";
import { SourceChip } from "./source-chip";
import { StepBubble } from "./step-bubble";
import { TicketDraftBubble, TicketSentBubble } from "./ticket-bubble";
import { useT } from "@/lib/use-t";

/**
 * memo обязателен: во время стрима агента массив сообщений пересоздаётся много
 * раз в секунду, но объекты неизменённых сообщений сохраняют идентичность. Без
 * memo на каждый флаш заново рендерилась бы вся история с парсом markdown.
 */
export const MessageBubble = memo(function MessageBubble({ msg }: { msg: ChatMessage }) {
  if (msg.kind === "user") {
    return (
      <div className="chat-msg-in flex min-w-0 justify-end">
        <div
          className={cn(
            "max-w-[85%] rounded-2xl rounded-br-md px-3 py-2 text-sm leading-relaxed",
            "bg-primary text-primary-foreground",
            "min-w-0 whitespace-pre-wrap break-words",
          )}
        >
          {msg.content}
          {msg.images > 0 && <PhotosNote count={msg.images} />}
        </div>
      </div>
    );
  }

  if (msg.kind === "step") {
    return <StepBubble label={msg.label} detail={msg.detail} status={msg.status} />;
  }

  if (msg.kind === "ticket_draft") {
    return <TicketDraftBubble />;
  }

  if (msg.kind === "ticket_sent") {
    return <TicketSentBubble ticketNumber={msg.ticketNumber} />;
  }

  if (msg.kind === "error") {
    return (
      <AgentBubble bubbleClass="border border-destructive/25 bg-destructive/10 text-sm text-destructive break-words">
        {msg.content}
      </AgentBubble>
    );
  }

  return <AgentMessage msg={msg} />;
});

/** Ответ агента. Ссылки на руководство — сноски [1], [2]; под ответом — свёрнутый список источников. */
function AgentMessage({ msg }: { msg: Extract<ChatMessage, { kind: "agent" }> }) {
  const t = useT();
  const openCitation = useAppStore((s) => s.openCitation);

  if (msg.citations.length > 0) {
    return (
      <AgentBubble bubbleClass="border border-border/60 bg-secondary/70 text-sm leading-relaxed text-foreground break-words">
        <Markdown
          content={withFootnotes(msg.content, msg.markers)}
          onCite={(number) => {
            const citation = msg.citations.find((item) => item.number === number);
            if (citation) openCitation(citation);
          }}
        />
        <CitationList citations={msg.citations} onOpen={openCitation} />
      </AgentBubble>
    );
  }

  // Ответы, записанные до сносок: источники списком страниц.
  return (
    <AgentBubble bubbleClass="border border-border/60 bg-secondary/70 text-sm leading-relaxed text-foreground break-words">
      <Markdown content={msg.content} />
      {msg.sources.length > 0 && (
        <div className="mt-2.5 flex flex-col gap-1.5 border-t border-border/60 pt-2.5">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
            {t("sources.title")}
          </span>
          <div className="flex flex-wrap gap-1.5">
            {msg.sources.map((source) => (
              <SourceChip key={`${source.document}:${source.page}`} source={source} />
            ))}
          </div>
        </div>
      )}
    </AgentBubble>
  );
}

/** Отметка о приложенных фото: сами фото в ленте не хранятся. */
function PhotosNote({ count }: { count: number }) {
  const t = useT();
  return <span className="mt-1 block text-xs opacity-80">{t("input.photos", { n: count })}</span>;
}
