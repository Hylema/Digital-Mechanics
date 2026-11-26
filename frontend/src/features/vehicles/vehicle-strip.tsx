"use client";

import type { Vehicle } from "@/lib/types";
import { useT } from "@/lib/use-t";

/** Узкая полоса выбранной машины над всеми вкладками: госномер, машина, двигатель. На телефоне без подписей полей, чтобы все уместилось в строку. */
export function VehicleStrip({ vehicle }: { vehicle: Vehicle }) {
  const t = useT();
  return (
    <div className="flex shrink-0 items-baseline gap-x-3 gap-y-0.5 overflow-hidden border-b border-border px-3 py-1.5 text-xs">
      <span className="shrink-0 font-mono text-sm font-semibold tracking-wide">{vehicle.plate}</span>
      <span className="min-w-0 truncate">
        <span className="hidden text-muted-foreground sm:inline">{t("diag.vehicle")}: </span>
        {vehicle.model}
      </span>
      <span className="min-w-0 truncate">
        <span className="hidden text-muted-foreground sm:inline">{t("diag.engine")}: </span>
        {vehicle.engine}
      </span>
    </div>
  );
}
