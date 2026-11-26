"use client";

import { useRef, useState, type ChangeEvent, type KeyboardEvent } from "react";
import { ArrowUp, Loader2, Mic, Paperclip, Square, X } from "lucide-react";
import { imageToBase64Jpeg, MAX_PHOTOS } from "@/lib/photos";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/use-t";
import { useVoiceInput } from "@/lib/use-voice-input";
import { useAppStore } from "@/stores/app-store";

const MAX_HEIGHT_PX = 160;

/** Фото, приложенное к сообщению: превью и данные для агента. */
interface Photo {
  id: number;
  preview: string;
  base64: string;
}

let photoSeq = 0;

export function ChatInput() {
  const t = useT();
  const sendMessage = useAppStore((s) => s.sendMessage);
  // Диалог начинается с результата диагностики: пока чата нет, писать некуда.
  const chatId = useAppStore((s) => s.chatId);
  const noChat = chatId === null;
  // Пока агент отвечает, новое сообщение не отправляем: прервать ход нельзя.
  const isProcessing = useAppStore((s) => s.isProcessing);

  const [input, setInput] = useState("");
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [photoError, setPhotoError] = useState<string | null>(null);
  const [isFocused, setIsFocused] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const loadDiagnosis = useAppStore((s) => s.loadDiagnosis);
  const voice = useVoiceInput(chatId, (text) => {
    // Чата ещё нет: сказанное начинает разбор проверки на экране (или последней).
    const state = useAppStore.getState();
    if (state.chatId === null) {
      void loadDiagnosis(state.loadedCheck?.id ?? null, text);
      return;
    }
    setInput((current) => (current ? `${current} ${text}` : text));
    requestAnimationFrame(autoResize);
  });
  // Поле ввода есть только на экране машины: голосом можно начать разбор и до чата.

  function autoResize() {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT_PX)}px`;
  }

  function handleSend() {
    const text = input.trim();
    if ((!text && photos.length === 0) || isProcessing) return;
    void sendMessage(text || t("input.photoOnly"), photos.map((photo) => photo.base64));
    setInput("");
    setPhotos([]);
    if (textareaRef.current) textareaRef.current.style.height = "auto";
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  }

  async function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []).slice(0, MAX_PHOTOS - photos.length);
    event.target.value = "";
    setPhotoError(null);
    // По одному: несколько полноразмерных снимков сразу могут не уместиться в память телефона.
    for (const file of files) {
      try {
        const photo = await imageToBase64Jpeg(file);
        photoSeq += 1;
        const id = photoSeq;
        setPhotos((current) => [...current, { id, ...photo }].slice(0, MAX_PHOTOS));
      } catch {
        setPhotoError(t("input.photoError"));
      }
    }
  }

  const inputDisabled = noChat;
  const canSend = !noChat && !isProcessing && (input.trim().length > 0 || photos.length > 0);
  const notice = voice.error ?? photoError ?? (voice.state === "recognizing" ? t("input.recognizing") : null);

  return (
    <div className="px-3 pt-1 pb-3 lg:pb-[max(0.75rem,env(safe-area-inset-bottom))]">
      {photos.length > 0 && (
        <div className="mx-auto mb-1.5 flex max-w-3xl gap-1.5">
          {photos.map((photo) => (
            <div key={photo.id} className="relative">
              {/* eslint-disable-next-line @next/next/no-img-element -- превью из памяти браузера */}
              <img src={photo.preview} alt="" className="h-14 w-14 rounded-md border border-border object-cover" />
              <button
                type="button"
                aria-label={t("list.remove")}
                onClick={() => setPhotos((current) => current.filter((item) => item.id !== photo.id))}
                className="absolute -right-1.5 -top-1.5 flex h-6 w-6 items-center justify-center rounded-full bg-foreground text-background"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
      <div
        className={cn(
          "mx-auto flex max-w-3xl items-end gap-1.5 rounded-2xl border bg-background p-1.5 transition-all duration-200",
          isFocused
            ? "border-primary/40 shadow-md shadow-primary/5 ring-2 ring-primary/10"
            : "border-input shadow-sm",
          inputDisabled && "opacity-60",
        )}
      >
        <input
          ref={fileRef}
          type="file"
          // Без capture: телефон сам предлагает снять фото, выбрать из галереи или из файлов.
          accept="image/*"
          multiple
          className="hidden"
          onChange={(event) => void handleFiles(event)}
        />
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          disabled={noChat || photos.length >= MAX_PHOTOS}
          aria-label={t("input.attach")}
          title={t("input.attach")}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Paperclip className="h-4 w-4" />
        </button>
        {voice.state === "recording" && <RecordingMeter level={voice.level} seconds={voice.seconds} />}
        <textarea
          ref={textareaRef}
          rows={1}
          placeholder={t("input.placeholder")}
          value={input}
          onChange={(e) => {
            setInput(e.target.value);
            autoResize();
          }}
          onKeyDown={handleKeyDown}
          onFocus={() => setIsFocused(true)}
          onBlur={() => setIsFocused(false)}
          disabled={inputDisabled || voice.state !== "idle"}
          hidden={voice.state === "recording"}
          className={cn(
            // 16px: при меньшем шрифте iOS приближает страницу на фокусе поля.
            "min-h-10 min-w-0 flex-1 resize-none bg-transparent px-1.5 py-2 text-base leading-snug sm:text-sm",
            "placeholder:text-muted-foreground/70",
            "focus:outline-none",
            "disabled:cursor-not-allowed",
          )}
          style={{ maxHeight: `${MAX_HEIGHT_PX}px` }}
        />
        <VoiceButton state={voice.state} disabled={isProcessing && voice.state === "idle"} onClick={voice.toggle} />
        <button
          type="button"
          onClick={handleSend}
          disabled={!canSend}
          aria-label={t("input.send")}
          title={t("input.send")}
          className={cn(
            "flex h-10 w-10 shrink-0 items-center justify-center rounded-xl transition-colors",
            canSend
              ? "bg-primary text-primary-foreground hover:bg-brand-dark"
              : "cursor-not-allowed bg-secondary text-muted-foreground/50",
          )}
        >
          <ArrowUp className="h-4 w-4" strokeWidth={2.5} />
        </button>
      </div>
      {notice !== null && (
        <p
          className={cn(
            "mx-auto mt-1 max-w-3xl px-2 text-xs",
            voice.error || photoError ? "text-destructive" : "text-muted-foreground",
          )}
        >
          {notice}
        </p>
      )}
    </div>
  );
}

/** Идёт запись: мигающая точка, столбики громкости с микрофона и время. */
function RecordingMeter({ level, seconds }: { level: number; seconds: number }) {
  const t = useT();
  // Столбики разной высоты от одного уровня: центр выше краёв, как у эквалайзера.
  const weights = [0.35, 0.6, 0.85, 1, 0.85, 0.6, 0.35];
  return (
    <div className="flex min-h-10 min-w-0 flex-1 items-center gap-2 px-1.5" role="status" aria-live="polite">
      <span className="h-2.5 w-2.5 shrink-0 animate-pulse rounded-full bg-destructive" />
      <span className="truncate text-sm text-muted-foreground">{t("input.recording")}</span>
      <span className="flex h-6 shrink-0 items-center gap-0.5" aria-hidden>
        {weights.map((weight, index) => (
          <span
            key={index}
            className="w-1 rounded-full bg-destructive transition-[height] duration-75"
            style={{ height: `${Math.max(12, Math.min(100, level * weight * 100))}%` }}
          />
        ))}
      </span>
      <span className="ml-auto shrink-0 font-mono text-xs text-muted-foreground">
        {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}
      </span>
    </div>
  );
}

/** Кнопка микрофона: запись, остановка, распознавание. */
export function VoiceButton({
  state,
  disabled,
  onClick,
  className,
}: {
  state: "idle" | "recording" | "recognizing";
  disabled: boolean;
  onClick: () => void;
  className?: string;
}) {
  const t = useT();
  const blocked = disabled || state === "recognizing";
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={blocked}
      aria-label={state === "recording" ? t("input.stop") : t("input.mic")}
      title={state === "recording" ? t("input.stop") : t("input.mic")}
      className={cn(
        "flex h-10 w-10 shrink-0 items-center justify-center rounded-xl transition-colors",
        state === "recording"
          ? "animate-pulse bg-destructive text-destructive-foreground"
          : "bg-secondary text-foreground hover:bg-secondary/80",
        blocked && "cursor-not-allowed opacity-60",
        className,
      )}
    >
      {state === "recognizing" ? (
        <Loader2 className="h-4 w-4 animate-spin" />
      ) : state === "recording" ? (
        <Square className="h-4 w-4" />
      ) : (
        <Mic className="h-4 w-4" />
      )}
    </button>
  );
}
