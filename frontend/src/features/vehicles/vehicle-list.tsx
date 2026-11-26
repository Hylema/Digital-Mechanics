"use client";

import { useState, type ReactNode } from "react";
import { ChevronRight, Loader2, MessageSquare, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { CHECK_STATUS_META } from "@/features/diagnosis/check-status-meta";
import { byPriority, lastStatus } from "@/lib/fleet";
import type { MessageKey } from "@/lib/i18n";
import { useT } from "@/lib/use-t";
import { cn } from "@/lib/utils";
import type { CheckStatus, Vehicle, VehicleChats } from "@/lib/types";
import { useAppStore } from "@/stores/app-store";

/** Фильтр сводки: статус последней проверки (как в карточке проверки) или отправленные заявки. */
type Filter = CheckStatus | "repair";

const FILTERS: ReadonlyArray<{ value: Filter; label: MessageKey; dot: string; active: string }> = [
  { value: "anomaly", label: "status.anomaly", dot: "bg-destructive", active: "border-destructive/50 bg-destructive/10" },
  { value: "check_failed", label: "status.check_failed", dot: "bg-warning", active: "border-warning/60 bg-warning/15" },
  { value: "normal", label: "status.normal", dot: "bg-success", active: "border-success/50 bg-success/10" },
  { value: "repair", label: "fleet.inRepair", dot: "bg-primary", active: "border-primary/50 bg-primary/10" },
];

function matches(filter: Filter | null, vehicle: Vehicle, chats: VehicleChats | undefined): boolean {
  if (filter === null) return true;
  if (filter === "repair") return (chats?.tickets ?? 0) > 0;
  return lastStatus(vehicle) === filter;
}

/** Выбор машины и сводка по парку: поиск, фильтр по состоянию, приоритетный список. */
export function VehicleList() {
  const selectedVehicleId = useAppStore((s) => s.selectedVehicleId);
  const selectVehicle = useAppStore((s) => s.selectVehicle);
  const allVehicles = useAppStore((s) => s.vehicles);
  const status = useAppStore((s) => s.vehiclesStatus);
  const error = useAppStore((s) => s.vehiclesError);
  const init = useAppStore((s) => s.init);
  const vehicleChats = useAppStore((s) => s.vehicleChats);
  const t = useT();
  const [query, setQuery] = useState("");
  // Фильтр главного механика по состоянию парка; null — все машины.
  const [filter, setFilter] = useState<Filter | null>(null);

  const needle = query.trim().toLowerCase();
  // Приоритетный список: сначала отклонения, затем сбои проверки.
  const vehicles = allVehicles
    .filter((v) => searchKey(`${v.plate} ${v.garageNo} ${v.model} ${v.engine}`).includes(searchKey(needle)))
    .filter((v) => matches(filter, v, vehicleChats[v.id]))
    .sort(byPriority);
  const counts: Record<Filter, number> = {
    anomaly: allVehicles.filter((v) => lastStatus(v) === "anomaly").length,
    check_failed: allVehicles.filter((v) => lastStatus(v) === "check_failed").length,
    normal: allVehicles.filter((v) => lastStatus(v) === "normal").length,
    repair: allVehicles.filter((v) => (vehicleChats[v.id]?.tickets ?? 0) > 0).length,
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 border-b border-border p-3">
        <div className="flex h-10 items-center gap-2 rounded-md border border-input bg-background px-3 focus-within:ring-2 focus-within:ring-ring">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("vehicles.search")}
            className="min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-muted-foreground sm:text-sm"
          />
        </div>
        {/* Сводка по парку для главного механика: нажатие фильтрует список. */}
        <div className="mt-2 grid grid-cols-2 gap-1.5">
          {FILTERS.map((item) => (
            <button
              key={item.value}
              type="button"
              onClick={() => setFilter(filter === item.value ? null : item.value)}
              aria-pressed={filter === item.value}
              className={cn(
                "flex min-h-10 items-center justify-between gap-2 rounded-md border px-2.5 py-1.5 text-left text-xs transition-colors",
                filter === item.value ? item.active : "border-border hover:bg-secondary",
              )}
            >
              <span className="flex min-w-0 items-center gap-1.5">
                <span className={cn("h-2 w-2 shrink-0 rounded-full", item.dot)} />
                <span className="truncate">{t(item.label)}</span>
              </span>
              <span className="font-mono text-sm font-semibold">{counts[item.value]}</span>
            </button>
          ))}
        </div>
      </div>

      {status === "loading" && (
        <div className="flex flex-1 items-center justify-center">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      )}

      {status === "error" && (
        <div className="flex flex-col gap-2 p-3">
          <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-sm text-destructive">
            {error}
          </div>
          <Button variant="outline" onClick={() => void init()}>
            {t("vehicles.retry")}
          </Button>
        </div>
      )}

      {status === "ready" && vehicles.length === 0 && (
        <p className="p-4 text-center text-sm text-muted-foreground">{t("vehicles.notFound")}</p>
      )}
      <ul className={cn("min-h-0 flex-1 overflow-y-auto p-1.5 pb-[max(0.375rem,env(safe-area-inset-bottom))]", status !== "ready" && "hidden")}>
        {vehicles.map((vehicle) => (
          <li key={vehicle.id}>
            <button
              type="button"
              onClick={() => void selectVehicle(vehicle.id)}
              className={cn(
                "flex w-full items-center gap-2 rounded-md px-2.5 py-2.5 text-left transition-colors hover:bg-secondary",
                vehicle.id === selectedVehicleId && "bg-secondary",
              )}
            >
              <StatusIcon vehicle={vehicle} />
              <span className="min-w-0 flex-1">
                <span className="block font-mono text-sm font-semibold tracking-wide">
                  {vehicle.plate}
                  <span className="ml-2 font-sans text-xs font-normal text-muted-foreground">
                    {t("vehicles.garageNo")} {vehicle.garageNo}
                  </span>
                </span>
                <Field label={t("diag.vehicle")}>{vehicle.model}</Field>
                <Field label={t("diag.engine")}>{vehicle.engine}</Field>
                <Field label={t("vehicles.checksLabel")}>{vehicle.checks.length}</Field>
                <StatusCaption vehicle={vehicle} />
              </span>
              <ChatsMark chats={vehicleChats[vehicle.id]} />
              <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Значок последней проверки машины: норма, отклонение, сбой. Помехи в записи — жёлтая точка. */
function StatusIcon({ vehicle }: { vehicle: Vehicle }) {
  const t = useT();
  const last = vehicle.checks.at(-1);
  if (last === undefined) return <span className="h-5 w-5 shrink-0" />;
  const meta = CHECK_STATUS_META[last.status];
  const Icon = meta.icon;
  return (
    <span className="relative shrink-0" title={t(meta.label)}>
      <span className={cn("flex h-8 w-8 items-center justify-center rounded-full border", meta.badge)}>
        <Icon className="h-4 w-4" />
      </span>
      {last.recordingQuality === "warning" && (
        <span
          className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full border-2 border-background bg-warning"
          title={t("quality.warning")}
        />
      )}
    </span>
  );
}

/** Открытые чаты машины: число и признак, что агент сейчас отвечает. */
function ChatsMark({ chats }: { chats: VehicleChats | undefined }) {
  const t = useT();
  if (chats === undefined || chats.openChats === 0) return null;
  return (
    <span
      className="flex shrink-0 items-center gap-1 rounded-md bg-primary/10 px-1.5 py-0.5 text-xs font-medium text-primary"
      title={chats.running ? t("vehicles.agentWorking") : t("vehicles.openChats", { n: chats.openChats })}
    >
      {chats.running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <MessageSquare className="h-3.5 w-3.5" />}
      {chats.openChats}
    </span>
  );
}

/** Подпись к значку: статус последней проверки, неисправность и помехи в записи. */
function StatusCaption({ vehicle }: { vehicle: Vehicle }) {
  const t = useT();
  const last = vehicle.checks.at(-1);
  if (last === undefined) return null;
  const parts = [t(CHECK_STATUS_META[last.status].label)];
  if (last.faultName !== null) parts.push(last.faultName);
  return (
    <span className="mt-0.5 block text-xs">
      <span className="text-muted-foreground">{t("vehicles.lastCheck")}: </span>
      <span className={cn("break-words font-medium", STATUS_TEXT[last.status])}>{parts.join(" · ")}</span>
      {last.recordingQuality === "warning" && (
        <span className="ml-1.5 whitespace-nowrap rounded bg-warning/20 px-1 text-[11px] text-foreground">
          {t("quality.warning").toLowerCase()}
        </span>
      )}
    </span>
  );
}

const STATUS_TEXT: Record<CheckStatus, string> = {
  normal: "text-success",
  anomaly: "text-destructive",
  check_failed: "text-warning",
};

/** Строка карточки машины с подписью: «Машина: УАЗ Патриот». */
function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className="block truncate text-xs">
      <span className="text-muted-foreground">{label}: </span>
      {children}
    </span>
  );
}

// Буквы госномера, одинаковые в кириллице и латинице (ГОСТ Р 50577): номера в данных латиницей.
const PLATE_LETTERS: Record<string, string> = {
  а: "a", в: "b", е: "e", к: "k", м: "m", н: "h", о: "o", р: "p", с: "c", т: "t", у: "y", х: "x",
};

/** Строка для поиска: нижний регистр, кириллические буквы госномера заменены латинскими. */
function searchKey(text: string): string {
  return [...text.toLowerCase()].map((char) => PLATE_LETTERS[char] ?? char).join("");
}
