import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * Общий каркас пузыря агента (левая сторона чата). Колонка ширины чата дорогая,
 * поэтому аватара-кружка нет: пузырь тянется на всю ширину, а иконку типа
 * сообщения конкретные пузыри рисуют сами внутри своей шапки.
 */
export function AgentBubble({
  bubbleClass,
  children,
}: {
  bubbleClass: string;
  children: ReactNode;
}) {
  return (
    <div className="chat-msg-in min-w-0">
      <div className={cn("w-full rounded-lg px-3 py-2 text-xs min-w-0", bubbleClass)}>
        {children}
      </div>
    </div>
  );
}
