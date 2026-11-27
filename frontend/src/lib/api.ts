/**
 * Клиент бэкенда «Цифрового механика» (backend/, порт 8200).
 *
 * Единственное место, где интерфейс ходит в сеть. Ответы бэкенда в snake_case
 * здесь переводятся в типы интерфейса из lib/types.ts.
 */
import type {
  AgentEvent,
  ChatEvent,
  Citation,
  CitationMarker,
  ChatSummary,
  CheckStatus,
  DiagnosticCheck,
  Manual,
  RecordingQuality,
  SourceRef,
  TicketDraft,
  TicketEdit,
  TicketUrgency,
  Vehicle,
  VehicleChats,
  VehicleTicket,
} from "./types";
import type { Language } from "./i18n";

/** Адрес бэкенда. Для телефона в локальной сети задаётся NEXT_PUBLIC_API_URL. */
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8200";

/** Проверка в файле парка заказчика: ответ /diagnose плюс время проверки. */
interface SessionDto {
  session_id: string;
  checked_at: string;
  status: CheckStatus;
  anomaly_type: string | null;
  anomaly_title: string | null;
  anomaly_score: number | null;
  confidence: number | null;
  signal_quality: RecordingQuality;
  description: string;
  model_version: string;
}

interface VehicleDto {
  vehicle_id: string;
  garage_no: string;
  make: string;
  model: string | null;
  vehicle_type: string;
  engine_model: string;
  fuel: string;
  sessions: SessionDto[];
}

interface ReferenceDto {
  manual: string;
  pdf_page: number;
}

interface TicketDraftDto {
  vehicle_id: string;
  session_id: string;
  anomaly_type: string;
  conclusion: string;
  urgency: TicketUrgency;
  urgency_reason: string;
  operations: string[];
  spare_parts: string[];
  references: ReferenceDto[];
}

interface TicketStateDto {
  draft: TicketDraftDto | null;
  confirmed: boolean;
  ticket_number: string | null;
}

export interface TicketState {
  draft: TicketDraft | null;
  /** Механик подтвердил текущий черновик. */
  confirmed: boolean;
  ticketNumber: string | null;
}

type AgentEventDto =
  | { type: "token"; text: string }
  | { type: "thinking"; text: string }
  | { type: "tool_start"; call_id: string; name: string; input: Record<string, unknown> }
  | { type: "tool_end"; call_id: string; result: string; is_error: boolean }
  | { type: "sources"; sources: SourceRef[]; citations?: CitationDto[]; markers?: CitationMarker[] }
  | { type: "done" }
  | { type: "error"; message: string };

/** Сноски и разметка ссылок есть только в лентах, записанных после их появления. */
interface CitationDto {
  number: number;
  document: string;
  page: number;
  lines: string[];
  first_line: number;
  highlight: number[];
  ocr: boolean;
}

type ChatEventDto =
  | Exclude<AgentEventDto, { type: "thinking" } | { type: "done" }>
  | { type: "user"; content: string; images?: number }
  | { type: "ticket_sent"; ticket_number: string };

interface ChatSummaryDto {
  chat_id: string;
  created_at: string;
  session: SessionDto;
  turns: number;
  ticket_number: string | null;
  running: boolean;
  minimized: boolean;
  check: { status: CheckStatus } | null;
}

interface VehicleChatsDto {
  vehicle_id: string;
  open_chats: number;
  running: boolean;
  tickets: number;
}

interface ChatFeedDto {
  events: ChatEventDto[];
  running: boolean;
}

/** Лента чата: события по порядку и признак, что агент ещё отвечает. */
export interface ChatFeed {
  events: ChatEvent[];
  running: boolean;
}

function toCheck(dto: SessionDto): DiagnosticCheck {
  return {
    id: dto.session_id,
    performedAt: dto.checked_at,
    status: dto.status,
    faultCode: dto.anomaly_type,
    faultName: dto.anomaly_title,
    anomalyScore: dto.anomaly_score,
    confidence: dto.confidence,
    recordingQuality: dto.signal_quality,
    signs: dto.description,
    modelVersion: dto.model_version,
  };
}

function toVehicle(dto: VehicleDto): Vehicle {
  return {
    id: dto.vehicle_id,
    plate: dto.vehicle_id,
    garageNo: dto.garage_no,
    model: dto.model ?? dto.make,
    vehicleType: dto.vehicle_type,
    engine: dto.engine_model,
    fuel: dto.fuel,
    checks: dto.sessions.map(toCheck),
  };
}

function toDraft(dto: TicketDraftDto): TicketDraft {
  return {
    vehicleId: dto.vehicle_id,
    sessionId: dto.session_id,
    anomalyType: dto.anomaly_type,
    conclusion: dto.conclusion,
    urgency: dto.urgency,
    urgencyReason: dto.urgency_reason,
    operations: dto.operations,
    spareParts: dto.spare_parts,
    references: dto.references.map((item) => ({ document: item.manual, page: item.pdf_page })),
  };
}

function toTicketState(dto: TicketStateDto): TicketState {
  return { draft: dto.draft ? toDraft(dto.draft) : null, confirmed: dto.confirmed, ticketNumber: dto.ticket_number };
}

function toCitation(dto: CitationDto): Citation {
  return {
    number: dto.number,
    document: dto.document,
    page: dto.page,
    lines: dto.lines,
    firstLine: dto.first_line,
    highlight: dto.highlight,
    ocr: dto.ocr,
  };
}

function toAgentEvent(dto: AgentEventDto): AgentEvent {
  switch (dto.type) {
    case "sources":
      return { type: "sources", sources: dto.sources, citations: (dto.citations ?? []).map(toCitation), markers: dto.markers ?? [] };
    case "tool_start":
      return { type: "tool_start", callId: dto.call_id, name: dto.name, input: dto.input };
    case "tool_end":
      return { type: "tool_end", callId: dto.call_id, result: dto.result, isError: dto.is_error };
    default:
      return dto;
  }
}

function toChatEvent(dto: ChatEventDto): ChatEvent {
  switch (dto.type) {
    case "user":
      return { type: "user", content: dto.content, images: dto.images ?? 0 };
    case "ticket_sent":
      return { type: "ticket_sent", ticketNumber: dto.ticket_number };
    case "tool_start":
      return { type: "tool_start", callId: dto.call_id, name: dto.name, input: dto.input };
    case "tool_end":
      return { type: "tool_end", callId: dto.call_id, result: dto.result, isError: dto.is_error };
    case "sources":
      return { type: "sources", sources: dto.sources, citations: (dto.citations ?? []).map(toCitation), markers: dto.markers ?? [] };
    default:
      return dto;
  }
}

function toChatSummary(dto: ChatSummaryDto): ChatSummary {
  return {
    id: dto.chat_id,
    createdAt: dto.created_at,
    check: toCheck(dto.session),
    turns: dto.turns,
    ticketNumber: dto.ticket_number,
    running: dto.running,
    minimized: dto.minimized,
    diagnosedStatus: dto.check?.status ?? null,
  };
}

/** Текст ошибки из ответа бэкенда: поле detail у FastAPI, иначе статус. */
async function errorText(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => null);
  if (body !== null && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
    return body.detail;
  }
  return `HTTP ${response.status}`;
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(`${API_URL}${path}`, init);
  if (!response.ok) throw new Error(await errorText(response));
  return response;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await (await send(path, init)).json()) as T;
}

function post(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

/** Машины парка с историей проверок из файла парка заказчика. */
export async function fetchVehicles(): Promise<Vehicle[]> {
  return (await request<VehicleDto[]>("/vehicles")).map(toVehicle);
}

export async function fetchManuals(): Promise<Manual[]> {
  return request<Manual[]>("/manuals");
}

/** Изображение страницы руководства с выделенными строками (номера строк на странице, с нуля). */
export function manualPageImageUrl(manualId: string, page: number, lines: number[]): string {
  return `${API_URL}/manuals/${manualId}/pages/${page}/image?lines=${lines.join(",")}`;
}


/** Начать чат по проверке машины, sessionId null — по последней. Бэкенд закрепляет проверку за чатом. */
export async function createChat(vehicleId: string, sessionId: string | null): Promise<ChatSummary> {
  return toChatSummary(await request<ChatSummaryDto>("/chats", post({ vehicle_id: vehicleId, session_id: sessionId })));
}

/** Удалить чат: он пропадает из интерфейса (в базе строка остаётся ради расхода токенов). */
export async function deleteChat(chatId: string): Promise<void> {
  await send(`/chats/${chatId}`, { method: "DELETE" });
}

/** Свернуть вкладку чата или вернуть её. */
export async function setChatMinimized(chatId: string, minimized: boolean): Promise<void> {
  await send(`/chats/${chatId}/minimize`, post({ minimized }));
}

/** Открытые чаты по машинам: значки в списке машин. */
export async function fetchChatsByVehicle(): Promise<VehicleChats[]> {
  return (await request<VehicleChatsDto[]>("/chats/by-vehicle")).map((dto) => ({
    vehicleId: dto.vehicle_id,
    openChats: dto.open_chats,
    running: dto.running,
    tickets: dto.tickets,
  }));
}

/** Распознать голосовое сообщение на сервере (Whisper). */
export async function recognizeSpeech(audio: Blob, language: Language): Promise<string> {
  const form = new FormData();
  // Расширение по формату записи: Safari пишет mp4, Chrome — webm. Сервер разбирает по содержимому.
  form.append("audio", audio, audio.type.includes("mp4") ? "voice.mp4" : "voice.webm");
  const response = await send(`/speech?language=${language}`, { method: "POST", body: form });
  return ((await response.json()) as { text: string }).text;
}

/** Чаты машины, новые первыми. */
interface TicketSummaryDto {
  ticket_number: string | null;
  chat_id: string;
  created_at: string;
  session: SessionDto;
  draft: TicketDraftDto;
  chat_open: boolean;
}

/** Заявки машины: отправленные в ТОиР и черновики, новые первыми. */
export async function fetchVehicleTickets(vehicleId: string): Promise<VehicleTicket[]> {
  return (await request<TicketSummaryDto[]>(`/vehicles/${vehicleId}/tickets`)).map((dto) => ({
    number: dto.ticket_number,
    chatId: dto.chat_id,
    createdAt: dto.created_at,
    check: toCheck(dto.session),
    draft: toDraft(dto.draft),
    chatOpen: dto.chat_open,
  }));
}

export async function fetchVehicleChats(vehicleId: string): Promise<ChatSummary[]> {
  return (await request<ChatSummaryDto[]>(`/vehicles/${vehicleId}/chats`)).map(toChatSummary);
}

export async function fetchChatFeed(chatId: string): Promise<ChatFeed> {
  const dto = await request<ChatFeedDto>(`/chats/${chatId}/messages`);
  return { events: dto.events.map(toChatEvent), running: dto.running };
}

export async function fetchTicket(chatId: string): Promise<TicketState> {
  return toTicketState(await request<TicketStateDto>(`/chats/${chatId}/ticket`));
}

/** Подтвердить черновик с правками механика. Отправляет заявку в ТОиР агент. */
export async function confirmTicket(chatId: string, edit: TicketEdit): Promise<TicketState> {
  const body = {
    conclusion: edit.conclusion,
    urgency: edit.urgency,
    operations: edit.operations,
    spare_parts: edit.spareParts,
    warning_acknowledged: edit.warningAcknowledged,
  };
  return toTicketState(await request<TicketStateDto>(`/chats/${chatId}/ticket/confirm`, post(body)));
}

/**
 * Отправить сообщение агенту и получать события хода по мере прихода.
 * Бэкенд отвечает SSE-потоком на POST, поэтому читаем тело ответа сами:
 * EventSource умеет только GET.
 */
export async function streamTurn(
  chatId: string,
  content: string,
  hidden: boolean,
  language: Language,
  images: string[],
  onEvent: (event: AgentEvent) => void,
): Promise<void> {
  const response = await fetch(`${API_URL}/chats/${chatId}/messages`, post({ content, hidden, language, images }));
  if (!response.ok) throw new Error(await errorText(response));
  if (response.body === null) throw new Error("Бэкенд не прислал поток ответа");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    // События SSE разделены пустой строкой; хвост без разделителя ждёт следующего куска.
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      for (const line of frame.split("\n")) {
        if (line.startsWith("data: ")) {
          onEvent(toAgentEvent(JSON.parse(line.slice(6)) as AgentEventDto));
        }
      }
    }
  }
}

export type ReportKind = "wrong_answer" | "no_answer" | "error" | "other";

/** Сообщить о проблеме в чате; возвращает номер обращения. */
export async function sendReport(chatId: string, kind: ReportKind, comment: string): Promise<number> {
  const created = await request<{ report_id: number }>("/reports", post({ chat_id: chatId, kind, comment }));
  return created.report_id;
}
