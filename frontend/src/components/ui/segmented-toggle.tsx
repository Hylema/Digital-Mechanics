import { cn } from "@/lib/utils";

/**
 * Сегмент-переключатель на два-три варианта: выбранный сегмент залит акцентом,
 * остальные — приглушённый текст. Один компонент на все такие места (режим ввода
 * «Поля / JSON», источник значения справочника): вид у них общий, и расходиться
 * ему нельзя.
 */
export function SegmentedToggle<T extends string>({
  value,
  options,
  onChange,
  gap = "gap-0.5",
  className,
}: {
  value: T;
  options: ReadonlyArray<{ value: T; label: string; title?: string }>;
  onChange: (value: T) => void;
  /** Tailwind-класс зазора обёртки: `gap-0.5` (встроенные формы) или `gap-1` (диалоги). */
  gap?: "gap-0.5" | "gap-1";
  className?: string;
}) {
  return (
    <div className={cn("flex items-center rounded-md border border-border bg-muted/40 p-0.5", gap, className)}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          onClick={() => onChange(option.value)}
          title={option.title}
          className={cn(
            "rounded px-2 py-0.5 text-[11px] font-medium transition-colors",
            option.value === value
              ? "bg-primary text-primary-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
