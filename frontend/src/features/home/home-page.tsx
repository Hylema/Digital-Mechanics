"use client";

import { useEffect } from "react";
import { AiChat } from "@/components/ai-chat/ai-chat";
import { AppHeader } from "@/components/layout/app-header";
import { SegmentedToggle } from "@/components/ui/segmented-toggle";
import { DiagnosisPanel } from "@/features/diagnosis/diagnosis-panel";
import { VehicleTickets } from "@/features/diagnosis/vehicle-tickets";
import { CitationViewer } from "@/features/sources/citation-viewer";
import { SourceViewer } from "@/features/sources/source-viewer";
import { TicketDialog } from "@/features/ticket/ticket-dialog";
import { VehicleList } from "@/features/vehicles/vehicle-list";
import { VehicleStrip } from "@/features/vehicles/vehicle-strip";
import type { MessageKey } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { useAppStore, useSelectedVehicle, type MobileTab } from "@/stores/app-store";
import { useT } from "@/lib/use-t";

const MOBILE_TABS: ReadonlyArray<{ value: MobileTab; label: MessageKey }> = [
  { value: "diagnosis", label: "home.tabDiagnosis" },
  { value: "chat", label: "home.tabChat" },
  { value: "tickets", label: "home.tabTickets" },
];

// На широком экране чат виден всегда, а левая колонка переключается: диагностика или заявки.
const SIDE_TABS = MOBILE_TABS.filter((tab) => tab.value !== "chat");

/**
 * Единственный экран приложения.
 *
 * Широкий экран (от `lg`): три колонки — парк, машина с результатом диагностики, чат.
 * Планшет (от `md`): парк слева, справа экран машины с переключателем
 * «Диагностика / Чат».
 * Телефон: сначала список машин, после выбора — экран машины с тем же
 * переключателем внизу экрана. Заявка и просмотр источника открываются поверх.
 */
export function HomePage() {
  const vehicle = useSelectedVehicle();
  const mobileTab = useAppStore((s) => s.mobileTab);
  const setMobileTab = useAppStore((s) => s.setMobileTab);
  const init = useAppStore((s) => s.init);
  const t = useT();
  const ticketsCount = useAppStore((s) => s.tickets?.length ?? 0);
  const tabLabel = (tab: { value: MobileTab; label: MessageKey }) =>
    tab.value === "tickets" && ticketsCount > 0 ? `${t(tab.label)} (${ticketsCount})` : t(tab.label);
  // Какая из двух вкладок левой колонки открыта на широком экране.
  const sideTab: MobileTab = mobileTab === "tickets" ? "tickets" : "diagnosis";

  useEffect(() => {
    void init();
  }, [init]);

  return (
    <div className="flex h-dvh flex-col overflow-hidden pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]">
      <AppHeader />

      <div className="flex min-h-0 flex-1">
        <aside
          className={cn(
            "min-h-0 w-full bg-background md:block md:w-64 md:shrink-0 md:border-r md:border-border lg:w-72",
            vehicle && "hidden",
          )}
        >
          <VehicleList />
        </aside>

        {vehicle ? (
          <main className="flex min-h-0 min-w-0 flex-1 flex-col">
            <VehicleStrip vehicle={vehicle} />
            <div className="flex min-h-0 min-w-0 flex-1 flex-col lg:flex-row">
            <section
              className={cn(
                "min-h-0 flex-1 overflow-y-auto lg:flex lg:w-[340px] lg:flex-none lg:flex-col lg:border-r lg:border-border xl:w-[380px]",
                mobileTab === "chat" && "hidden",
              )}
            >
              <div className="hidden shrink-0 border-b border-border p-2 lg:block">
                <SegmentedToggle
                  value={sideTab}
                  options={SIDE_TABS.map((tab) => ({ value: tab.value, label: tabLabel(tab) }))}
                  onChange={setMobileTab}
                  gap="gap-1"
                  className="[&>button]:flex-1 [&>button]:py-1.5 [&>button]:text-sm"
                />
              </div>
              <div className="min-h-0 lg:flex-1 lg:overflow-y-auto">
                {sideTab === "tickets" ? (
                  <div className="mx-auto w-full max-w-2xl p-3">
                    <VehicleTickets />
                  </div>
                ) : (
                  <DiagnosisPanel />
                )}
              </div>
            </section>

            <section
              className={cn("min-h-0 min-w-0 flex-1 lg:block", mobileTab !== "chat" && "hidden")}
            >
              <AiChat />
            </section>
            </div>

            {/* На телефоне переключатель внизу, под большим пальцем, как нижняя панель приложений. */}
            <div className="shrink-0 border-t border-border p-2 pb-[max(0.5rem,env(safe-area-inset-bottom))] lg:hidden">
              <SegmentedToggle
                value={mobileTab}
                options={MOBILE_TABS.map((tab) => ({ value: tab.value, label: tabLabel(tab) }))}
                onChange={setMobileTab}
                gap="gap-1"
                className="[&>button]:flex-1 [&>button]:py-2 [&>button]:text-sm"
              />
            </div>
          </main>
        ) : (
          <div className="hidden flex-1 items-center justify-center text-sm text-muted-foreground md:flex">
            {t("home.selectVehicle")}
          </div>
        )}
      </div>

      <TicketDialog />
      <SourceViewer />
      <CitationViewer />
    </div>
  );
}
