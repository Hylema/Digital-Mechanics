import { cn } from "@/lib/utils";
import type { CheckStatus } from "@/lib/types";
import { CHECK_STATUS_META } from "./check-status-meta";
import { useT } from "@/lib/use-t";

export function CheckStatusBadge({ status, className }: { status: CheckStatus; className?: string }) {
  const t = useT();
  const meta = CHECK_STATUS_META[status];
  const Icon = meta.icon;
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium",
        meta.badge,
        className,
      )}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" />
      {t(meta.label)}
    </span>
  );
}
