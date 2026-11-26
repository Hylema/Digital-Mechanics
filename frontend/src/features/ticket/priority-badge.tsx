import type { MessageKey } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { TicketUrgency } from "@/lib/types";
import { useT } from "@/lib/use-t";

export const PRIORITY_LABELS: Record<TicketUrgency, MessageKey> = {
  low: "priority.low",
  medium: "priority.medium",
  high: "priority.high",
};

const PRIORITY_BADGE: Record<TicketUrgency, string> = {
  low: "border-border bg-secondary text-foreground",
  medium: "border-warning/50 bg-warning/15 text-foreground",
  high: "border-destructive/35 bg-destructive/10 text-destructive",
};

export function PriorityBadge({ priority, className }: { priority: TicketUrgency; className?: string }) {
  const t = useT();
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded-md border px-1.5 py-0.5 text-xs font-medium",
        PRIORITY_BADGE[priority],
        className,
      )}
    >
      {t("ticket.priorityBadge", { p: t(PRIORITY_LABELS[priority]).toLowerCase() })}
    </span>
  );
}
