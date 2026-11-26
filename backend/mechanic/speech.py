"""Распознавание голосового ввода механика: Whisper (faster-whisper) на сервере.

Модель грузится при первом запросе и остаётся в памяти; файлы модели скачиваются
один раз в папку моделей сервиса. Распознавание идёт на процессоре в отдельном
потоке, чтобы сервис не замирал.
"""

import threading
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

from mechanic.languages import WHISPER_UNSUPPORTED

if TYPE_CHECKING:
    from faster_whisper import WhisperModel


class SpeechRecognizer:
    def __init__(self, model_name: str, models_dir: Path) -> None:
        self._model_name = model_name
        self._models_dir = models_dir
        self._model: "WhisperModel | None" = None
        self._lock = threading.Lock()

    def _loaded(self) -> "WhisperModel":
        # Импорт здесь: библиотека тяжёлая и нужна только голосовому вводу.
        from faster_whisper import WhisperModel

        with self._lock:
            if self._model is None:
                self._model = WhisperModel(
                    self._model_name, device="cpu", compute_type="int8", download_root=str(self._models_dir),
                )
            return self._model

    def transcribe(self, audio: bytes, language: str) -> str:
        """Текст записи. Язык, которого Whisper не знает, распознаётся без подсказки языка."""
        segments, _info = self._loaded().transcribe(
            BytesIO(audio),
            language=None if language in WHISPER_UNSUPPORTED else language,
            vad_filter=True,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()
