"""Служебные маршруты: доступность сервиса и сводка расхода агента."""

from fastapi import APIRouter

from mechanic.api.services import registry

router = APIRouter()


@router.get("/health", summary="Проверка доступности")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/stats", summary="Сводка расхода агента по всем ходам: время, вызовы, токены")
async def usage_stats() -> dict[str, int]:
    return await registry.usage_summary()
