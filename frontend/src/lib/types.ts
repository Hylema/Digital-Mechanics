/**
 * Типы предметной области интерфейса.
 *
 * Поля повторяют ответы бэкенда (backend/), переведённые в lib/api.ts. Бэкенд
 * отдаёт данные в формате заказчика (ТЗ v6, vehicles.json); значения статусов
 * и качества записи — те же, что у заказчика.
 */

/** Статус проверки: норма, отклонение, сбой проверки. */
export type CheckStatus = "normal" | "anomaly" | "check_failed";

/** Качество записи: `warning` — помехи, уверенность снижена; `bad` — запись непригодна. */
export type RecordingQuality = "good" | "warning" | "bad";

/** Карточка машины из файла парка. Модель двигателя живёт здесь, в ответе ML-сервиса её нет. */
export interface Vehicle {
  /** Госномер латиницей: идентификатор машины у заказчика. */
  id: string;
  plate: string;
  garageNo: string;
  /** Модель машины, а если её нет в данных — марка. */
  model: string;
  vehicleType: string;
  engine: string;
  fuel: string;
  /** Проверки от ранних к поздним. */
  checks: DiagnosticCheck[];
}

/** Результат одной акустической проверки двигателя. */
export interface DiagnosticCheck {
  /** session_id проверки. */
  id: string;
  performedAt: string;
  status: CheckStatus;
  /** Код типа неисправности F01…F14; нет при норме и сбое проверки. */
  faultCode: string | null;
  faultName: string | null;
  /** Оценка отклонения 0..1. */
  anomalyScore: number | null;
  /** Уверенность модели 0..1. */
  confidence: number | null;
  recordingQuality: RecordingQuality;
  /** Текстовое описание признаков. */
  signs: string;
  modelVersion: string;
}


/** Ссылка на источник: документ и страница PDF. */
export interface SourceRef {
  document: string;
  page: number;
}

/** Сноска ответа: страница руководства и место на ней, на которое опирается фраза рядом со ссылкой. */
export interface Citation {
  number: number;
  document: string;
  page: number;
  /** Строки страницы вокруг места. */
  lines: string[];
  /** Номер первой из lines на странице, с нуля: по нему место выделяется на изображении страницы. */
  firstLine: number;
  /** Какие из lines выделить; пусто — место не нашлось, показано начало страницы. */
  highlight: number[];
  /** Текст страницы распознан с изображения: на изображении место не выделить. */
  ocr: boolean;
}

/** Ссылка, как она написана в ответе агента, и номера её сносок. */
export interface CitationMarker {
  text: string;
  numbers: number[];
}

/** Руководство, PDF которого можно открыть в просмотре. */
export interface Manual {
  id: string;
  title: string;
  engines: string[];
}

export type TicketUrgency = "low" | "medium" | "high";

/** Заявка на дефектовку для ТОиР. Запчасти могут быть пустыми, работы и источники — нет. */
export interface TicketDraft {
  vehicleId: string;
  sessionId: string;
  anomalyType: string;
  conclusion: string;
  urgency: TicketUrgency;
  /** На чём основан приоритет — показываем механику. */
  urgencyReason: string;
  operations: string[];
  spareParts: string[];
  /** Ссылки на источники (references): документ и страница PDF. */
  references: SourceRef[];
}

/** Правки механика к черновику перед подтверждением. */
export interface TicketEdit {
  conclusion: string;
  urgency: TicketUrgency;
  operations: string[];
  spareParts: string[];
  /** Механик видел предупреждение о помехах в записи. */
  warningAcknowledged: boolean;
}

/** Заявка машины: отправленная в ТОиР или черновик. */
export interface VehicleTicket {
  /** null — черновик, в ТОиР не отправлен. */
  number: string | null;
  chatId: string;
  createdAt: string;
  /** Проверка, по которой составлена заявка. */
  check: DiagnosticCheck;
  draft: TicketDraft;
  /** Чат заявки не удалён: его можно открыть. */
  chatOpen: boolean;
}

/** Чат с агентом по одной проверке машины. */
export interface ChatSummary {
  id: string;
  createdAt: string;
  /** Проверка, которую разбирает чат (из файла парка). */
  check: DiagnosticCheck;
  /** Сколько сообщений отправлено агенту; 0 — разбор ещё не начинался. */
  turns: number;
  ticketNumber: string | null;
  /** Агент сейчас отвечает в этом чате. */
  running: boolean;
  /** Вкладка свёрнута: чат виден только в списке всех чатов машины. */
  minimized: boolean;
  /** Статус ответа ML-сервиса, если агент его уже получил. */
  diagnosedStatus: CheckStatus | null;
}

/** Открытые чаты машины для значков в списке машин. */
export interface VehicleChats {
  vehicleId: string;
  openChats: number;
  /** Агент сейчас отвечает в одном из чатов машины. */
  running: boolean;
  /** Сколько заявок по машине отправлено в ТОиР. */
  tickets: number;
}

export type StepStatus = "running" | "done" | "error";

export type ChatMessage =
  | { id: string; kind: "user"; content: string; images: number }
  | {
      id: string;
      kind: "agent";
      content: string;
      sources: SourceRef[];
      /** Сноски: ссылки ответа с местом на странице. Пусто у ответов, записанных до сносок. */
      citations: Citation[];
      markers: CitationMarker[];
    }
  /** Шаг работы агента: вызов инструмента (поиск по руководству, история проверок и т.п.). */
  | {
      id: string;
      kind: "step";
      callId: string;
      /** Имя инструмента: по успешному `draft_ticket` в ленте появляется черновик заявки. */
      tool: string;
      label: string;
      detail: string | null;
      status: StepStatus;
    }
  /** Черновик заявки собран и ждёт подтверждения механика. */
  | { id: string; kind: "ticket_draft" }
  | { id: string; kind: "ticket_sent"; ticketNumber: string }
  | { id: string; kind: "error"; content: string };

/** Событие хода агента из SSE-потока бэкенда. */
export type AgentEvent =
  | { type: "token"; text: string }
  | { type: "thinking"; text: string }
  | { type: "tool_start"; callId: string; name: string; input: Record<string, unknown> }
  | { type: "tool_end"; callId: string; result: string; isError: boolean }
  | { type: "sources"; sources: SourceRef[]; citations: Citation[]; markers: CitationMarker[] }
  | { type: "done" }
  | { type: "error"; message: string };

/**
 * Событие ленты чата из базы бэкенда: события ходов (без размышлений и конца хода),
 * сообщения механика и отправка заявки. По ним лента восстанавливается при открытии чата.
 */
export type ChatEvent =
  | Exclude<AgentEvent, { type: "thinking" } | { type: "done" }>
  | { type: "user"; content: string; images: number }
  | { type: "ticket_sent"; ticketNumber: string };
