"""Голосовой ввод: запись с микрофона телефона превращается в текст сообщения."""

import asyncio
import logging

from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel

from mechanic.api.services import speech
from mechanic.languages import LANGUAGES

logger = logging.getLogger(__name__)
router = APIRouter()

# Предел размера записи: около минуты речи в webm/opus с запасом.
MAX_AUDIO_BYTES = 5 * 1024 * 1024


class SpeechText(BaseModel):
    text: str


@router.post("/speech", summary="Распознать голосовое сообщение механика")
async def recognize(audio: UploadFile, language: str = "ru") -> SpeechText:
    if language not in LANGUAGES:
        raise HTTPException(status_code=422, detail=f"Неизвестный язык {language}")
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Запись слишком длинная")
    if not data:
        raise HTTPException(status_code=422, detail="Пустая запись")
    try:
        text = await asyncio.to_thread(speech.transcribe, data, language)
    except Exception as error:
        logger.exception("голосовая запись не распознана")
        raise HTTPException(status_code=422, detail="Не удалось распознать запись") from error
    return SpeechText(text=text)
