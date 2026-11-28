import type { MessageKey } from "@/lib/i18n";

/** Подпись шага агента (ключ словаря) по имени инструмента и его аргументам. */
export function stepLabel(
  toolName: string,
  input: Record<string, unknown>,
): { label: MessageKey | string; detail: string | null } {
  const text = (key: string): string | null => {
    const value = input[key];
    return typeof value === "string" && value.length > 0 ? value : null;
  };
  const page = (): string | null => {
    const document = text("document");
    const number = input.page;
    return document !== null && typeof number === "number" ? `${document} · ${number}` : document;
  };

  switch (toolName) {
    case "get_diagnosis":
      return { label: "step.diagnosis", detail: null };
    case "get_vehicle_history":
      return { label: "step.history", detail: null };
    case "search_manual":
      return { label: "step.search", detail: text("question") };
    case "read_manual_page":
      return { label: "step.read", detail: page() };
    case "view_manual_page":
      return { label: "step.view", detail: page() };
    case "draft_ticket":
      return { label: "step.draft", detail: null };
    case "submit_ticket":
      return { label: "step.submit", detail: null };
    default:
      return { label: toolName, detail: null };
  }
}
