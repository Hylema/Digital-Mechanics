"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, ChevronDown, Flag, Languages, Moon, Sun, Wrench } from "lucide-react";
import { ReportDialog } from "@/features/report/report-dialog";
import { LANGUAGES } from "@/lib/i18n";
import { useTheme } from "next-themes";
import { useAppStore, useSelectedVehicle } from "@/stores/app-store";
import { useT } from "@/lib/use-t";

export function AppHeader() {
  const vehicle = useSelectedVehicle();
  const clearVehicle = useAppStore((s) => s.clearVehicle);
  const t = useT();

  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border bg-background px-2 pt-[env(safe-area-inset-top)] box-content">
      {/* На телефоне список машин и экран машины — разные экраны: нужна кнопка «назад». От `md` список виден всегда. */}
      {vehicle && (
        <HeaderIconButton label={t("header.back")} onClick={clearVehicle} className="md:hidden">
          <ArrowLeft className="h-5 w-5" />
        </HeaderIconButton>
      )}

      <div className="flex min-w-0 items-center gap-2 px-1">
        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary">
          <Wrench className="h-4 w-4 text-primary-foreground" />
        </div>
        <span className="truncate text-sm font-semibold">
          {vehicle ? (
            <>
              <span className="md:hidden">
                {vehicle.model} · <span className="font-mono">{vehicle.plate}</span>
              </span>
              <span className="hidden md:inline">{t("app.title")}</span>
            </>
          ) : (
            t("app.title")
          )}
        </span>
      </div>

      <div className="flex-1" />
      <LanguageSelect />
      {vehicle && <ReportButton />}
      <ThemeToggle />
    </header>
  );
}

/** Небольшой значок в шапке: сообщить о проблеме в чате этой машины. */
function ReportButton() {
  const t = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <HeaderIconButton label={t("report.title")} onClick={() => setOpen(true)}>
        <Flag className="h-4 w-4" />
      </HeaderIconButton>
      <ReportDialog open={open} onClose={() => setOpen(false)} />
    </>
  );
}

/**
 * Язык интерфейса и ответов агента. Список рисуется на странице, а не системным
 * select: системный выпадает отдельным окном, которое не попадает в запись экрана.
 */
function LanguageSelect() {
  const t = useT();
  const language = useAppStore((s) => s.language);
  const setLanguage = useAppStore((s) => s.setLanguage);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const current = LANGUAGES.find((item) => item.code === language);

  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={root} className="relative shrink-0">
      <button
        type="button"
        aria-label={t("header.language")}
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex h-9 items-center gap-1 rounded-md px-1.5 text-muted-foreground hover:bg-secondary"
      >
        <Languages className="h-4 w-4" />
        <span className="max-w-28 truncate text-sm text-foreground">{current?.name}</span>
        <ChevronDown className="h-4 w-4" />
      </button>
      {open && (
        <ul
          aria-label={t("header.language")}
          className="absolute right-0 top-full z-50 mt-1 max-h-[70vh] w-48 overflow-y-auto rounded-md border border-border bg-popover p-1 shadow-lg"
        >
          {LANGUAGES.map((item) => (
            <li key={item.code}>
              <button
                type="button"
                aria-current={item.code === language ? "true" : undefined}
                onClick={() => {
                  setLanguage(item.code);
                  setOpen(false);
                }}
                className={`flex w-full items-center justify-between rounded px-2 py-2 text-left text-sm hover:bg-secondary ${
                  item.code === language ? "font-medium text-foreground" : "text-muted-foreground"
                }`}
              >
                {item.name}
                {item.code === language && <Check className="h-4 w-4" />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const t = useT();

  return (
    <HeaderIconButton
      label={t("header.theme")}
      onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
    >
      {/* Обе иконки в разметке, видимость — классом темы: так нет расхождения при гидрации. */}
      <Sun className="hidden h-4 w-4 dark:block" />
      <Moon className="h-4 w-4 dark:hidden" />
    </HeaderIconButton>
  );
}

function HeaderIconButton({
  label,
  onClick,
  className,
  children,
}: {
  label: string;
  onClick: () => void;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className={`inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground ${className ?? ""}`}
    >
      {children}
    </button>
  );
}
