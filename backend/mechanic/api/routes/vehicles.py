"""Парк: машины с историей проверок из файла парка (vehicles.json) и справочник неисправностей.

Список машин и проверки ML-сервис не отдаёт: они лежат в файле парка заказчика.
Сам результат проверки агент получает у ML-сервиса инструментом диагностики.
"""

from fastapi import APIRouter

from mechanic.api.services import registry
from mechanic.domain import FaultType, Vehicle

router = APIRouter()


@router.get("/vehicles", summary="Машины парка с историей проверок")
def list_vehicles() -> list[Vehicle]:
    return registry.vehicles()


@router.get("/fault-types", summary="Справочник типов неисправностей F01…F14")
def list_fault_types() -> list[FaultType]:
    return registry.fault_types()
