"use client";

import { Activity, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn, formatPercent, formatRuDateTime } from "@/lib/utils";
import { useAppStore } from "@/stores/app-store";
import type { DiagnosticCheck } from "@/lib/types";
import { CheckStatusBadge } from "./check-status-badge";
import { ScoreChart } from "./score-chart";
import { CHECK_STATUS_META, RECORDING_QUALITY_LABELS, checkTitle } from "./check-status-meta";
import { CheckWarnings } from "./check-warnings";
import { useT } from "@/lib/use-t";

/**
 * Колонка машины: карточка, получение результата диагностики, история проверок,
 * результат выбранной проверки, график.
 */
export function DiagnosisPanel() {
  const t = useT();
  const check = useAppStore((s) => s.loadedCheck);
  const chatId = useAppStore((s) => s.chatId);
  const checks = useAppStore((s) => s.checks);
  const panelError = useAppStore((s) => s.panelError);
  const isProcessing = useAppStore((s) => s.isProcessing);
  const loadDiagnosis = useAppStore((s) => s.loadDiagnosis);
  // Пока не известно, есть ли у машины чаты, кнопку не красим: иначе она мигает красным
  // и гаснет, когда открывается уже начатый разбор.
  const settled = useAppStore((s) => s.chats !== null && s.checks !== null);

  const latest = checks === null ? null : (checks.at(-1) ?? null);
  // Проверку из прошлого выбрали в истории, а разбора по ней нет: кнопка разбирает её.
  const reviewSelected = check !== null && chatId === null && (latest === null || !sameCheck(check, latest));
  // Без выбранной проверки показываем последнюю: механик сразу видит результат.
  const shown = check ?? latest;
  // Иначе новый разбор нужен, если чата нет или у ML-сервиса последняя проверка не та, что разобрана в чате.
  // Выбор последней проверки в истории разбора не создаёт: кнопка остаётся главной.
  const hasNewResult = chatId === null || check === null || (latest !== null && !sameCheck(latest, check));

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col gap-3 p-3 lg:pb-[max(0.75rem,env(safe-area-inset-bottom))]">
      <Button
        size="lg"
        variant={settled && (reviewSelected || hasNewResult) ? "default" : "outline"}
        className="h-12 w-full px-4 text-base"
        disabled={isProcessing}
        onClick={() => void loadDiagnosis(reviewSelected && check !== null ? check.id : null)}
      >
        {isProcessing ? <Loader2 className="animate-spin" /> : <Activity />}
        <span className="truncate">{reviewSelected ? t("diag.reviewThis") : t("diag.getResult")}</span>
      </Button>

      {/* История сразу под кнопкой: видно, какую проверку разбирает кнопка и что показано ниже. */}
      <CheckHistory checks={checks} loadedCheckId={shown === null ? null : shown.id} />

      {shown !== null && <CheckResult check={shown} />}

      {panelError !== null && (
        <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-sm text-destructive">
          {panelError}
        </div>
      )}


      {checks !== null && <ScoreChart checks={checks} />}
    </div>
  );
}

/** Та же ли это проверка с теми же данными: данные заглушки ML могли поправить после разбора. */
function sameCheck(a: DiagnosticCheck, b: DiagnosticCheck): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}


function CheckResult({ check }: { check: DiagnosticCheck }) {
  const t = useT();
  return (
    <section className="rounded-lg border border-border bg-card p-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">{t("diag.result")}</h2>
        <CheckStatusBadge status={check.status} />
      </div>
      <p className="mt-0.5 text-xs text-muted-foreground">{formatRuDateTime(check.performedAt)}</p>

      {/* Код неисправности (F01…F14) механику не нужен: в руководствах его нет. */}
      {check.faultName !== null && (
        <p className="mt-3 text-base font-semibold leading-snug">{check.faultName}</p>
      )}

      <p className="mt-2 text-sm leading-relaxed">{check.signs}</p>

      <div className="mt-3 empty:hidden">
        <CheckWarnings check={check} />
      </div>

      <div className="mt-3 flex flex-col gap-2.5">
        {check.anomalyScore !== null && (
          <Meter label={t("diag.deviation")} share={check.anomalyScore} barClass={CHECK_STATUS_META[check.status].dot} />
        )}
        {check.confidence !== null && (
          <Meter label={t("diag.certainty")} share={check.confidence} barClass="bg-info" />
        )}
      </div>

      <dl className="mt-3 grid grid-cols-2 gap-2 border-t border-border pt-3 text-xs">
        <div>
          <dt className="text-muted-foreground">{t("diag.quality")}</dt>
          <dd className="font-medium">{t(RECORDING_QUALITY_LABELS[check.recordingQuality])}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">{t("diag.modelVersion")}</dt>
          <dd className="truncate font-mono">{check.modelVersion}</dd>
        </div>
      </dl>
    </section>
  );
}

/** Шкала доли 0..1 с подписью и значением в процентах. */
function Meter({ label, share, barClass }: { label: string; share: number; barClass: string }) {
  return (
    <div>
      <div className="flex items-center justify-between text-xs">
        <span className="text-muted-foreground">{label}</span>
        <span className="font-mono font-medium">{formatPercent(share)}</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted">
        <div className={cn("h-full rounded-full", barClass)} style={{ width: formatPercent(share) }} />
      </div>
    </div>
  );
}

function CheckHistory({
  checks,
  loadedCheckId,
}: {
  /** null — история ещё загружается. */
  checks: DiagnosticCheck[] | null;
  loadedCheckId: string | null;
}) {
  const t = useT();
  const selectCheck = useAppStore((s) => s.selectCheck);
  // В списке свежие сверху: механику важнее последнее состояние.
  const newestFirst = checks === null ? [] : [...checks].reverse();

  return (
    <section className="rounded-lg border border-border bg-card p-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">{t("diag.history")}</h2>
      </div>
      {checks === null && <Loader2 className="mt-3 h-4 w-4 animate-spin text-muted-foreground" />}
      <ul className="mt-2 flex flex-col">
        {newestFirst.map((check) => (
          <li key={check.id} className="-mx-1.5">
            <button
              type="button"
              onClick={() => selectCheck(check.id)}
              className={cn(
                "flex w-full items-center gap-2 rounded-md px-1.5 py-2 text-left text-sm transition-colors hover:bg-secondary",
                check.id === loadedCheckId && "bg-secondary",
              )}
            >
              <span className={cn("h-2 w-2 shrink-0 rounded-full", CHECK_STATUS_META[check.status].dot)} />
              <span className="min-w-0 flex-1">
                <span className="block truncate">{checkTitle(check, t)}</span>
                <span className="block text-xs text-muted-foreground">
                  {formatRuDateTime(check.performedAt)}
                </span>
              </span>
              {check.status === "anomaly" && check.anomalyScore !== null && (
                <span className="shrink-0 font-mono text-xs text-muted-foreground">
                  {formatPercent(check.anomalyScore)}
                </span>
              )}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
