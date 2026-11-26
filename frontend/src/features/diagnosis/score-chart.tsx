import { cn, formatPercent } from "@/lib/utils";
import type { MessageKey } from "@/lib/i18n";
import type { DiagnosticCheck } from "@/lib/types";
import { CHECK_STATUS_META } from "./check-status-meta";
import { useT } from "@/lib/use-t";

/** Сколько последних проверок показывает график (B2 ТЗ: 3–5 проверок). */
const LAST_CHECKS = 5;
/** Изменение оценки меньше этого считается стабильным. */
const STABLE_DELTA = 0.05;

const WIDTH = 300;
const HEIGHT = 128;
// Слева место под шкалу процентов, снизу — под даты проверок.
const PAD_LEFT = 34;
const PAD_RIGHT = 14;
const PAD_TOP = 16;
const PAD_BOTTOM = 22;
const PLOT_HEIGHT = HEIGHT - PAD_TOP - PAD_BOTTOM;

/** Высота точки для оценки 0..1. */
function yOf(score: number): number {
  return PAD_TOP + (1 - score) * PLOT_HEIGHT;
}

/** Дата проверки коротко, для подписи под точкой. */
function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" });
}

/**
 * Выраженность отклонения (anomaly_score) по последним проверкам машины с пояснением тенденции.
 * По вертикали — выраженность в процентах, по горизонтали — проверки по дате, у каждой точки
 * её значение. Проверки со сбоем записи оценки не имеют: на графике их нет, в подписи они учтены.
 */
export function ScoreChart({ checks }: { checks: DiagnosticCheck[] }) {
  const t = useT();
  const recent = checks.slice(-LAST_CHECKS);
  const scored = recent.filter((check) => check.anomalyScore !== null);
  if (scored.length < 2) return null;

  const step = (WIDTH - PAD_LEFT - PAD_RIGHT) / (recent.length - 1);
  const points = recent.flatMap((check, index) =>
    check.anomalyScore === null
      ? []
      : [{ check, score: check.anomalyScore, x: PAD_LEFT + index * step, y: yOf(check.anomalyScore) }],
  );

  return (
    <section className="rounded-lg border border-border bg-card p-3">
      <h2 className="text-sm font-semibold">{t("chart.title")}</h2>
      <p className="mt-0.5 text-xs text-muted-foreground">{trend(scored, t)}</p>
      <p className="mt-1 text-[11px] text-muted-foreground">{t("chart.axes")}</p>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="mt-1 h-32 w-full"
        role="img"
        aria-label={t("chart.title")}
      >
        {/* Шкала: 0, 50 и 100%. От 50% диагностика ставит статус «отклонение». */}
        {[0, 0.5, 1].map((level) => (
          <g key={level}>
            <line
              x1={PAD_LEFT}
              x2={WIDTH - PAD_RIGHT}
              y1={yOf(level)}
              y2={yOf(level)}
              className={level === 0.5 ? "stroke-muted-foreground/50" : "stroke-muted-foreground/15"}
              strokeDasharray={level === 0.5 ? "4 4" : undefined}
            />
            <text x={PAD_LEFT - 6} y={yOf(level) + 3} textAnchor="end" className="fill-muted-foreground text-[9px]">
              {formatPercent(level)}
            </text>
          </g>
        ))}
        <text x={WIDTH - PAD_RIGHT} y={yOf(0.5) - 4} textAnchor="end" className="fill-muted-foreground text-[8px]">
          {t("chart.threshold")}
        </text>
        <polyline
          points={points.map((point) => `${point.x},${point.y}`).join(" ")}
          className="fill-none stroke-foreground/50"
          strokeWidth={1.5}
        />
        {points.map((point) => (
          <g key={point.check.id}>
            <circle
              cx={point.x}
              cy={point.y}
              r={4}
              className={cn("stroke-card", CHECK_STATUS_META[point.check.status].fill)}
              strokeWidth={1.5}
            />
            <text x={point.x} y={point.y - 7} textAnchor="middle" className="fill-foreground text-[9px] font-semibold">
              {formatPercent(point.score)}
            </text>
          </g>
        ))}
        {recent.map((check, index) => (
          <text
            key={check.id}
            x={PAD_LEFT + index * step}
            y={HEIGHT - 6}
            textAnchor="middle"
            className="fill-muted-foreground text-[9px]"
          >
            {shortDate(check.performedAt)}
          </text>
        ))}
      </svg>
    </section>
  );
}

/** Пояснение тенденции по первой и последней оценке. */
function trend(scored: DiagnosticCheck[], t: (key: MessageKey, vars?: Record<string, string>) => string): string {
  const first = scored[0].anomalyScore ?? 0;
  const last = scored[scored.length - 1].anomalyScore ?? 0;
  const vars = { a: formatPercent(first), b: formatPercent(last) };
  if (last - first > STABLE_DELTA) return t("chart.rising", vars);
  if (first - last > STABLE_DELTA) return t("chart.falling", vars);
  return t("chart.stable", vars);
}
