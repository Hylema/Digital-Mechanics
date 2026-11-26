"use client";

import { useEffect, useRef, useState } from "react";
import { recognizeSpeech } from "@/lib/api";
import { useT } from "@/lib/use-t";
import { useAppStore } from "@/stores/app-store";

export type VoiceState = "idle" | "recording" | "recognizing";

/** Сколько раз в секунду обновлять уровень громкости на экране. */
const LEVEL_FPS = 15;

/**
 * Голосовой ввод: запись с микрофона и распознавание на сервере (Whisper).
 * `scope` — к чему относится запись (чат или машина). Сменился scope или компонент
 * ушёл с экрана — запись останавливается, текст отбрасывается, микрофон выключается,
 * в том числе если это случилось, пока система спрашивала разрешение на микрофон.
 */
export function useVoiceInput(scope: string | null, onText: (text: string) => void) {
  const t = useT();
  const language = useAppStore((s) => s.language);
  const [state, setState] = useState<VoiceState>("idle");
  const [error, setError] = useState<string | null>(null);
  // Громкость с микрофона 0..1 и секунды записи: механик видит, что запись идёт и его слышно.
  const [level, setLevel] = useState(0);
  const [seconds, setSeconds] = useState(0);
  const meterStopRef = useRef<(() => void) | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  // Поколение записи: растёт при смене scope и уходе с экрана. Запись и распознавание
  // старого поколения ничего не вставляют.
  const generationRef = useRef(0);
  // Запись уже запускается (идёт запрос разрешения): второй тап не начинает вторую.
  const startingRef = useRef(false);
  const onTextRef = useRef(onText);

  useEffect(() => {
    onTextRef.current = onText;
  }, [onText]);

  useEffect(() => {
    return () => {
      generationRef.current += 1;
      meterStopRef.current?.();
      if (recorderRef.current?.state === "recording") recorderRef.current.stop();
      streamRef.current?.getTracks().forEach((track) => track.stop());
      setState("idle");
    };
  }, [scope]);

  async function start() {
    if (startingRef.current) return;
    startingRef.current = true;
    setError(null);
    const generation = generationRef.current;
    try {
      // Микрофон доступен только по HTTPS (или на localhost).
      if (!window.isSecureContext || !navigator.mediaDevices || typeof MediaRecorder === "undefined") {
        setError(t("input.micDenied"));
        return;
      }
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch {
        setError(t("input.micDenied"));
        return;
      }
      // Пока система спрашивала разрешение, механик ушёл в другой чат или с экрана.
      if (generation !== generationRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      let recorder: MediaRecorder;
      try {
        recorder = new MediaRecorder(stream);
      } catch {
        stream.getTracks().forEach((track) => track.stop());
        setError(t("input.micDenied"));
        return;
      }
      streamRef.current = stream;
      const chunks: Blob[] = [];
      recorder.ondataavailable = (event) => chunks.push(event.data);
      recorder.onstop = () => {
        meterStopRef.current?.();
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        if (generation !== generationRef.current) return;
        setState("recognizing");
        recognizeSpeech(new Blob(chunks, { type: recorder.mimeType }), language)
          .then((text) => {
            if (text && generation === generationRef.current) onTextRef.current(text);
          })
          .catch((reason: unknown) => {
            if (generation === generationRef.current) {
              setError(reason instanceof Error ? reason.message : t("error.unknown"));
            }
          })
          .finally(() => {
            if (generation === generationRef.current) setState("idle");
          });
      };
      recorderRef.current = recorder;
      recorder.start();
      meterStopRef.current = startMeter(stream, setLevel, setSeconds);
      setState("recording");
    } finally {
      startingRef.current = false;
    }
  }

  function toggle() {
    if (state === "recording") recorderRef.current?.stop();
    else if (state === "idle") void start();
  }

  return { state, error, toggle, level, seconds };
}

/**
 * Уровень громкости и время записи. Возвращает функцию остановки: она закрывает
 * анализатор звука и сбрасывает показания.
 */
function startMeter(
  stream: MediaStream,
  setLevel: (level: number) => void,
  setSeconds: (seconds: number) => void,
): () => void {
  const started = Date.now();
  setSeconds(0);
  const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 250);
  let context: AudioContext | null = null;
  let frame = 0;
  try {
    context = new AudioContext();
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);
    let last = 0;
    const tick = (now: number) => {
      frame = requestAnimationFrame(tick);
      if (now - last < 1000 / LEVEL_FPS) return;
      last = now;
      analyser.getByteTimeDomainData(samples);
      // Среднеквадратичное отклонение от тишины (128), усиленное: речь даёт около 0,1–0,3.
      let sum = 0;
      for (const sample of samples) sum += ((sample - 128) / 128) ** 2;
      setLevel(Math.min(1, Math.sqrt(sum / samples.length) * 4));
    };
    frame = requestAnimationFrame(tick);
  } catch {
    // Без анализатора звука остаётся таймер: запись при этом идёт.
  }
  let stopped = false;
  return () => {
    if (stopped) return;
    stopped = true;
    window.clearInterval(timer);
    cancelAnimationFrame(frame);
    void context?.close();
    setLevel(0);
  };
}
