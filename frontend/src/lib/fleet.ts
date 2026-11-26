import type { CheckStatus, Vehicle } from "@/lib/types";

/** Статус машины для сводки по парку: статус её последней проверки. Без проверок — норма. */
export function lastStatus(vehicle: Vehicle): CheckStatus {
  return vehicle.checks.at(-1)?.status ?? "normal";
}

const ORDER: Record<CheckStatus, number> = { anomaly: 0, check_failed: 1, normal: 2 };

/** Приоритетный список: отклонения (сильные выше), затем сбои проверки, затем норма. */
export function byPriority(a: Vehicle, b: Vehicle): number {
  const status = ORDER[lastStatus(a)] - ORDER[lastStatus(b)];
  if (status !== 0) return status;
  return (b.checks.at(-1)?.anomalyScore ?? 0) - (a.checks.at(-1)?.anomalyScore ?? 0);
}
