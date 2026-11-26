"use client";

import { create } from "zustand";
import * as api from "@/lib/api";
import { DEFAULT_LANGUAGE, isLanguage, translate, type Language } from "@/lib/i18n";
import { stepLabel } from "@/components/ai-chat/step-meta";
import type { ChatEvent, ChatMessage, ChatSummary, Citation, DiagnosticCheck, Manual, SourceRef, TicketDraft, TicketEdit, Vehicle, VehicleChats, VehicleTicket } from "@/lib/types";

/** Вкладка экрана машины на телефоне; на широком экране обе колонки видны сразу. */
export type MobileTab = "diagnosis" | "chat" | "tickets";

/** Первое сообщение агенту: отправляется по кнопке получения результата, в ленте не показывается. */
const OPENING_MESSAGE = "Получи результат диагностики и разбери его.";

/** Сообщение агенту по кнопке «Составить заявку». */
const COMPOSE_MESSAGE = "Составь заявку на дефектовку по этой проверке.";

/** Ключ выбранного языка в браузере. */
const LANGUAGE_KEY = "mechanic.language";

/** Язык из браузера; хранилище может быть недоступно (приватный режим). */
function storedLanguage(): Language {
  try {
    const value = typeof window === "undefined" ? null : window.localStorage.getItem(LANGUAGE_KEY);
    return value !== null && isLanguage(value) ? value : DEFAULT_LANGUAGE;
  } catch {
    return DEFAULT_LANGUAGE;
  }
}

/** Сообщение агенту после подтверждения черновика в форме: агент отправляет заявку в ТОиР. */
const CONFIRM_MESSAGE = "[Интерфейс] Механик подтвердил черновик заявки в форме.";

/**
 * Как часто перечитывать ленту открытого чата, в котором агент отвечает, а поток
 * его ответа читает не этот экран (ход начат до открытия чата или до перезагрузки).
 */
const FEED_POLL_MS = 1500;

type LoadStatus = "loading" | "ready" | "error";

interface AppState {
  /** Язык интерфейса и ответов агента. */
  language: Language;
  /** Открытые чаты по машинам: значки в списке машин. */
  vehicleChats: Record<string, VehicleChats>;
  /** Открыт список всех чатов машины. */
  allChatsOpen: boolean;
  vehicles: Vehicle[];
  vehiclesStatus: LoadStatus;
  /** Текст ошибки загрузки парка; null — ошибки нет. */
  vehiclesError: string | null;
  /** Руководства, PDF которых доступны для просмотра. */
  manuals: Manual[];

  selectedVehicleId: string | null;
  /** История проверок выбранной машины, от старых к новым; null — ещё грузится. */
  checks: DiagnosticCheck[] | null;
  /** Чаты выбранной машины, новые первыми; null — ещё грузятся. */
  chats: ChatSummary[] | null;
  /** Заявки выбранной машины в ТОиР; null — ещё загружаются. */
  tickets: VehicleTicket[] | null;
  /**
   * Проверка на экране: её разбирает открытый чат, а без чата — её выбрали в истории
   * проверок, разбора по ней ещё нет. null — проверка не выбрана.
   */
  loadedCheck: DiagnosticCheck | null;
  /** Ошибка загрузки истории, чатов или результата проверки; null — ошибки нет. */
  panelError: string | null;

  /** Открытый чат с агентом; null — чат не открыт. */
  chatId: string | null;
  messages: ChatMessage[];
  /** Агент сейчас отвечает в открытом чате. */
  isProcessing: boolean;

  ticketDraft: TicketDraft | null;
  /** Механик подтвердил текущий черновик. */
  ticketConfirmed: boolean;
  /** Номер заявки из ТОиР; null — заявка ещё не отправлена. */
  ticketNumber: string | null;
  ticketDialogOpen: boolean;
  /** Идёт подтверждение черновика. */
  ticketSending: boolean;
  /** Ошибка подтверждения заявки; null — ошибки нет. */
  ticketError: string | null;

  /** Источник, открытый в просмотре; null — просмотр закрыт. */
  openedSource: SourceRef | null;
  /** Сноска, открытая в карточке места на странице; null — карточка закрыта. */
  openedCitation: Citation | null;
  mobileTab: MobileTab;

  init: () => Promise<void>;
  setLanguage: (language: Language) => void;
  setAllChatsOpen: (open: boolean) => void;
  /** Кнопка «Составить заявку»: попросить агента собрать черновик. */
  composeTicket: () => Promise<void>;
  /** Свернуть вкладку чата: он остаётся в списке всех чатов. */
  minimizeChat: (chatId: string) => Promise<void>;
  /** Удалить чат из списка всех чатов. */
  deleteChat: (chatId: string) => Promise<void>;
  selectVehicle: (vehicleId: string) => Promise<void>;
  clearVehicle: () => void;
  /**
   * Новый разбор: чат по проверке checkId, null — по последней проверке машины.
   * spoken — что механик сказал голосом: уходит агенту первым сообщением и видно в ленте.
   */
  loadDiagnosis: (checkId: string | null, spoken?: string) => Promise<void>;
  /** Выбрать проверку в истории: открыть её последний чат, а без чата — показать проверку. */
  selectCheck: (checkId: string) => void;
  openChat: (chatId: string) => Promise<void>;
  sendMessage: (content: string, images?: string[]) => Promise<void>;
  setMobileTab: (tab: MobileTab) => void;
  openSource: (source: SourceRef) => void;
  closeSource: () => void;
  openCitation: (citation: Citation) => void;
  closeCitation: () => void;
  openTicketDialog: () => void;
  closeTicketDialog: () => void;
  /** Подтвердить черновик с правками; заявку в ТОиР отправляет агент. */
  confirmTicket: (edit: TicketEdit) => Promise<void>;
}

/** Состояние открытого чата: сбрасывается при открытии другого чата. */
const EMPTY_CHAT = {
  loadedCheck: null,
  chatId: null,
  messages: [] as ChatMessage[],
  isProcessing: false,
  ticketDraft: null,
  ticketConfirmed: false,
  ticketNumber: null,
  ticketDialogOpen: false,
  ticketSending: false,
  ticketError: null,
  openedSource: null,
  openedCitation: null,
};

/** Состояние экрана машины: сбрасывается при смене машины. */
const EMPTY_VEHICLE = {
  ...EMPTY_CHAT,
  checks: null,
  chats: null,
  tickets: null,
  panelError: null,
  mobileTab: "diagnosis" as MobileTab,
};

let messageSeq = 0;

function nextMessageId(): string {
  messageSeq += 1;
  return `m-${messageSeq}`;
}

/**
 * Номер того, что сейчас на экране (машина и открытый чат). Растёт при каждой
 * смене: ответы запросов и события хода, начатых для прежнего экрана, не применяются.
 */
let view = 0;

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : translate(useAppStore.getState().language, "error.unknown");
}

/**
 * Применить событие к ленте. Одна функция и для живого хода, и для восстановления
 * ленты из базы — так открытый из истории чат выглядит так же, как во время ответа.
 */
function applyEvent(messages: ChatMessage[], event: ChatEvent): ChatMessage[] {
  switch (event.type) {
    case "user":
      return [...messages, { id: nextMessageId(), kind: "user", content: event.content, images: event.images }];
    case "tool_start": {
      const { label, detail } = stepLabel(event.name, event.input);
      return [
        ...messages,
        { id: nextMessageId(), kind: "step", callId: event.callId, tool: event.name, label, detail, status: "running" },
      ];
    }
    case "tool_end": {
      // Последний шаг с этим вызовом: служебные шаги сбора данных повторяются, если первый разбор сорвался.
      const step = messages.findLast((message) => message.kind === "step" && message.callId === event.callId);
      const updated = messages.map((message) =>
        message === step && message.kind === "step"
          ? { ...message, status: event.isError ? ("error" as const) : ("done" as const) }
          : message,
      );
      // Агент собрал черновик заявки: карточка черновика — сразу после шага.
      if (step?.kind === "step" && step.tool === "draft_ticket" && !event.isError) {
        return [...updated, { id: nextMessageId(), kind: "ticket_draft" }];
      }
      return updated;
    }
    case "token":
      // После отправки заявки агент повторяет номер текстом: зелёной плашки и шага достаточно.
      if (messages.at(-1)?.kind === "ticket_sent") return messages;
      return [
        ...messages,
        { id: nextMessageId(), kind: "agent", content: event.text, sources: [], citations: [], markers: [] },
      ];
    case "sources": {
      // Источники относятся к последнему ответу агента.
      const lastAgent = messages.findLast((message) => message.kind === "agent");
      return messages.map((message) =>
        message === lastAgent && message.kind === "agent"
          ? { ...message, sources: event.sources, citations: event.citations, markers: event.markers }
          : message,
      );
    }
    case "error":
      return [...messages, { id: nextMessageId(), kind: "error", content: event.message }];
    case "ticket_sent": {
      if (messages.some((message) => message.kind === "ticket_sent" && message.ticketNumber === event.ticketNumber)) {
        return messages;
      }
      const sent = { id: nextMessageId(), kind: "ticket_sent" as const, ticketNumber: event.ticketNumber };
      // В живом ходе номер приходит после текста агента: текст с тем же номером заменяем плашкой.
      const last = messages.at(-1);
      if (last?.kind === "agent" && last.content.includes(event.ticketNumber)) {
        return [...messages.slice(0, -1), sent];
      }
      return [...messages, sent];
    }
  }
}

/** Ход закончился: шаги, которые так и не завершились (ход сорвался посередине), — ошибка. */
function settleSteps(messages: ChatMessage[]): ChatMessage[] {
  return messages.map((message) =>
    message.kind === "step" && message.status === "running" ? { ...message, status: "error" as const } : message,
  );
}

export const useAppStore = create<AppState>((set, get) => {
  function append(message: ChatMessage): void {
    set((state) => ({ messages: [...state.messages, message] }));
  }

  /** Перечитать чаты выбранной машины: число ходов, номер заявки, идёт ли ответ. */
  async function refreshChats(vehicleId: string): Promise<void> {
    void refreshVehicleChats();
    try {
      const chats = await api.fetchVehicleChats(vehicleId);
      if (get().selectedVehicleId === vehicleId) set({ chats });
    } catch (error) {
      if (get().selectedVehicleId === vehicleId) set({ panelError: errorMessage(error) });
    }
  }

  /** Значки чатов в списке машин. Ошибка не мешает работе: значки просто не обновятся. */
  async function refreshVehicleChats(): Promise<void> {
    try {
      const items = await api.fetchChatsByVehicle();
      set({ vehicleChats: Object.fromEntries(items.map((item) => [item.vehicleId, item])) });
    } catch {
      // Значки необязательны.
    }
  }

  async function refreshTickets(vehicleId: string): Promise<void> {
    try {
      const tickets = await api.fetchVehicleTickets(vehicleId);
      if (get().selectedVehicleId === vehicleId) set({ tickets });
    } catch {
      // Блок заявок вспомогательный: без него экран машины работает.
      if (get().selectedVehicleId === vehicleId) set({ tickets: [] });
    }
  }

  async function refreshTicket(chatId: string, chatView: number): Promise<void> {
    const ticket = await api.fetchTicket(chatId);
    if (view !== chatView) return;
    const sentNow = ticket.ticketNumber !== null && get().ticketNumber === null;
    const draftedNow = ticket.draft !== null && get().ticketDraft === null;
    set({ ticketDraft: ticket.draft, ticketConfirmed: ticket.confirmed, ticketNumber: ticket.ticketNumber });
    // Агент собрал черновик: он появляется в блоке заявок машины.
    if (draftedNow && !sentNow) {
      const vehicleId = get().selectedVehicleId;
      if (vehicleId !== null) void refreshTickets(vehicleId);
    }
    // Заявку отправил агент в этом ходе: номер в ленте и на вкладке чата, заявка — в блоке заявок.
    if (sentNow && ticket.ticketNumber !== null) {
      const vehicleId = get().selectedVehicleId;
      if (vehicleId !== null) void refreshTickets(vehicleId);
      const ticketNumber = ticket.ticketNumber;
      set((state) => ({
        messages: applyEvent(state.messages, { type: "ticket_sent", ticketNumber }),
        chats: state.chats?.map((chat) => (chat.id === chatId ? { ...chat, ticketNumber } : chat)) ?? null,
      }));
    }
  }

  /**
   * Восстановить ленту открытого чата из базы. Если агент в нём ещё отвечает,
   * перечитывать ленту, пока ход не закончится.
   */
  async function loadFeed(chatId: string, chatView: number, shownEvents: number): Promise<void> {
    try {
      const [feed, ticket] = await Promise.all([api.fetchChatFeed(chatId), api.fetchTicket(chatId)]);
      if (view !== chatView) return;
      set({
        ticketDraft: ticket.draft,
        ticketConfirmed: ticket.confirmed,
        ticketNumber: ticket.ticketNumber,
        isProcessing: feed.running,
      });
      if (feed.events.length !== shownEvents || !feed.running) {
        const messages = feed.events.reduce(applyEvent, []);
        set({ messages: feed.running ? messages : settleSteps(messages) });
      }
      if (feed.running) {
        setTimeout(() => void loadFeed(chatId, chatView, feed.events.length), FEED_POLL_MS);
      } else if (shownEvents >= 0) {
        // Дождались конца хода, начатого не здесь: обновить отметку «отвечает» в списке чатов.
        const vehicleId = get().selectedVehicleId;
        if (vehicleId !== null) void refreshChats(vehicleId);
      }
    } catch (error) {
      if (view === chatView) {
        set({ isProcessing: false });
        append({ id: nextMessageId(), kind: "error", content: errorMessage(error) });
      }
    }
  }

  /** Один ход: отправить сообщение и разложить события по ленте. hidden — служебное сообщение, в ленте его нет. */
  async function runTurn(
    chatId: string, content: string, chatView: number, hidden: boolean, images: string[] = [],
  ): Promise<void> {
    set({ isProcessing: true });
    const isCurrent = () => view === chatView;
    try {
      await api.streamTurn(chatId, content, hidden, get().language, images, (event) => {
        if (!isCurrent() || event.type === "thinking" || event.type === "done") return;
        set((state) => ({ messages: applyEvent(state.messages, event) }));
        const drafted =
          event.type === "tool_end" &&
          !event.isError &&
          get().messages.some((m) => m.kind === "step" && m.callId === event.callId && m.tool === "draft_ticket");
        if (drafted) void refreshTicket(chatId, chatView).catch(() => undefined);
      });
    } catch (error) {
      if (isCurrent()) append({ id: nextMessageId(), kind: "error", content: errorMessage(error) });
    } finally {
      if (isCurrent()) set((state) => ({ isProcessing: false, messages: settleSteps(state.messages) }));
      // Агент мог отправить заявку: номер берём из состояния чата.
      if (isCurrent()) void refreshTicket(chatId, chatView).catch(() => undefined);
      const vehicleId = get().selectedVehicleId;
      if (vehicleId !== null) void refreshChats(vehicleId);
      else void refreshVehicleChats();
    }
  }

  return {
    // Язык из браузера читается в init: при отрисовке на сервере его нет.
    language: DEFAULT_LANGUAGE,
    vehicleChats: {},
    allChatsOpen: false,
    vehicles: [],
    vehiclesStatus: "loading",
    vehiclesError: null,
    manuals: [],
    selectedVehicleId: null,
    ...EMPTY_VEHICLE,

    init: async () => {
      set({ vehiclesStatus: "loading", vehiclesError: null, language: storedLanguage() });
      try {
        const [vehicles, manuals] = await Promise.all([api.fetchVehicles(), api.fetchManuals()]);
        set({ vehicles, manuals, vehiclesStatus: "ready" });
        void refreshVehicleChats();
      } catch (error) {
        set({ vehiclesStatus: "error", vehiclesError: errorMessage(error) });
      }
    },

    // Выбор машины: история проверок и чаты. Последний чат открывается сразу —
    // разбор не запускается заново, лента берётся из базы.
    selectVehicle: async (vehicleId) => {
      view += 1;
      const vehicleView = view;
      // История проверок — из файла парка, она уже пришла со списком машин.
      const checks = get().vehicles.find((vehicle) => vehicle.id === vehicleId)?.checks ?? [];
      set({ selectedVehicleId: vehicleId, ...EMPTY_VEHICLE, checks });
      const isCurrent = () => get().selectedVehicleId === vehicleId;
      await Promise.all([
        refreshTickets(vehicleId),
        api.fetchVehicleChats(vehicleId).then(
          (chats) => {
            if (!isCurrent()) return;
            set({ chats });
            // Пока грузились чаты, механик мог уже начать новый разбор: тогда последний не открываем.
            const shown = chats.find((chat) => !chat.minimized);
            if (view === vehicleView && shown !== undefined) void get().openChat(shown.id);
          },
          (error: unknown) => {
            if (isCurrent()) set({ chats: [], panelError: errorMessage(error) });
          },
        ),
      ]);
    },

    setLanguage: (language) => {
      set({ language });
      try {
        window.localStorage.setItem(LANGUAGE_KEY, language);
      } catch {
        // Без хранилища язык действует до перезагрузки страницы.
      }
    },

    setAllChatsOpen: (open) => set({ allChatsOpen: open }),

    composeTicket: async () => {
      const chatId = get().chatId;
      if (chatId === null || get().isProcessing) return;
      await runTurn(chatId, COMPOSE_MESSAGE, view, true);
    },

    clearVehicle: () => {
      view += 1;
      set({ selectedVehicleId: null, ...EMPTY_VEHICLE });
    },

    // Кнопка «Получить результат диагностики» или «Разобрать эту проверку»: новый чат
    // по проверке (бэкенд закрепляет её за чатом) и просьба к агенту разобрать результат.
    loadDiagnosis: async (checkId, spoken) => {
      const vehicleId = get().selectedVehicleId;
      if (vehicleId === null || get().isProcessing) return;
      view += 1;
      const chatView = view;
      set({ ...EMPTY_CHAT, isProcessing: true, panelError: null });
      let chat: ChatSummary;
      try {
        chat = await api.createChat(vehicleId, checkId);
      } catch (error) {
        if (view === chatView) set({ isProcessing: false, panelError: errorMessage(error) });
        return;
      }
      if (view !== chatView) return;
      set((state) => ({
        chatId: chat.id,
        loadedCheck: chat.check,
        chats: [{ ...chat, running: true }, ...(state.chats ?? [])],
        mobileTab: "chat",
      }));
      if (spoken !== undefined) {
        set((state) => ({ messages: applyEvent(state.messages, { type: "user", content: spoken, images: 0 }) }));
      }
      const turn = runTurn(chat.id, spoken ?? OPENING_MESSAGE, chatView, spoken === undefined);
      void refreshVehicleChats();
      await turn;
    },

    selectCheck: (checkId) => {
      if (get().loadedCheck?.id === checkId) return;
      // Чаты новые первыми: открывается последний разбор этой проверки.
      const chat = get().chats?.find((item) => item.check.id === checkId);
      if (chat !== undefined) {
        void get().openChat(chat.id);
        return;
      }
      const check = get().checks?.find((item) => item.id === checkId);
      if (check === undefined) return;
      view += 1;
      set({ ...EMPTY_CHAT, loadedCheck: check });
    },

    // Открыть чат из истории: лента и заявка из базы, модель не вызывается.
    openChat: async (chatId) => {
      const chat = get().chats?.find((item) => item.id === chatId);
      if (chat === undefined) return;
      if (chat.minimized) {
        void api.setChatMinimized(chatId, false).catch(() => undefined);
        set((state) => ({
          chats: state.chats?.map((item) => (item.id === chatId ? { ...item, minimized: false } : item)) ?? null,
        }));
      }
      view += 1;
      const chatView = view;
      set({ ...EMPTY_CHAT, chatId, loadedCheck: chat.check, isProcessing: chat.running });
      // -1: ленты на экране ещё нет, и ход, который идёт сейчас, начат не здесь.
      await loadFeed(chatId, chatView, -1);
    },

    minimizeChat: async (chatId) => {
      try {
        await api.setChatMinimized(chatId, true);
      } catch (error) {
        set({ panelError: errorMessage(error) });
        return;
      }
      set((state) => ({
        chats: state.chats?.map((chat) => (chat.id === chatId ? { ...chat, minimized: true } : chat)) ?? null,
      }));
      if (get().chatId !== chatId) return;
      // Свернули открытую вкладку: открывается соседняя, а без вкладок — пустой чат машины.
      const next = (get().chats ?? []).find((chat) => !chat.minimized);
      if (next !== undefined) {
        void get().openChat(next.id);
      } else {
        view += 1;
        set({ ...EMPTY_CHAT });
      }
    },

    deleteChat: async (chatId) => {
      const chat = get().chats?.find((item) => item.id === chatId);
      if (chat === undefined || chat.running) return;
      try {
        await api.deleteChat(chatId);
      } catch (error) {
        set({ panelError: errorMessage(error) });
        return;
      }
      set((state) => ({ chats: (state.chats ?? []).filter((item) => item.id !== chatId) }));
      void refreshVehicleChats();
      if (get().chatId === chatId) {
        view += 1;
        set({ ...EMPTY_CHAT });
      }
    },

    sendMessage: async (content, images = []) => {
      const chatId = get().chatId;
      if (chatId === null || get().isProcessing) return;
      set((state) => ({ messages: applyEvent(state.messages, { type: "user", content, images: images.length }) }));
      await runTurn(chatId, content, view, false, images);
    },

    setMobileTab: (tab) => set({ mobileTab: tab }),

    openSource: (source) => set({ openedSource: source }),
    closeSource: () => set({ openedSource: null }),
    openCitation: (citation) => set({ openedCitation: citation }),
    closeCitation: () => set({ openedCitation: null }),

    openTicketDialog: () => set({ ticketDialogOpen: true, ticketError: null }),
    closeTicketDialog: () => set({ ticketDialogOpen: false }),

    // Механик подтверждает черновик в форме, затем просит агента отправить заявку:
    // в ТОиР её отправляет агент инструментом, но только подтверждённую.
    confirmTicket: async (edit) => {
      const chatId = get().chatId;
      if (chatId === null || get().isProcessing) return;
      set({ ticketSending: true, ticketError: null });
      try {
        const state = await api.confirmTicket(chatId, edit);
        if (get().chatId !== chatId) return;
        set({ ticketDraft: state.draft, ticketConfirmed: state.confirmed, ticketDialogOpen: false });
      } catch (error) {
        if (get().chatId === chatId) set({ ticketError: errorMessage(error) });
        return;
      } finally {
        if (get().chatId === chatId) set({ ticketSending: false });
      }
      if (get().chatId === chatId && !get().isProcessing) await runTurn(chatId, CONFIRM_MESSAGE, view, true);
    },
  };
});

export function useSelectedVehicle(): Vehicle | null {
  return useAppStore((s) => s.vehicles.find((v) => v.id === s.selectedVehicleId) ?? null);
}

/** Руководство, на которое указывает источник; null — его PDF недоступен для просмотра. */
export function useManualOf(source: SourceRef | null): Manual | null {
  return useAppStore((s) => (source ? (s.manuals.find((m) => m.title === source.document) ?? null) : null));
}
