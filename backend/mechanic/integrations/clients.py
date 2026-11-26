"""HTTP-клиенты внешних систем по контракту раздела 5 ТЗ v6: ML-сервис диагностики и ТОиР."""

import httpx

from mechanic.domain import CheckResult, TicketDraft


class MlNotFoundError(Exception):
    """ML-сервис не знает такую машину или проверку (404)."""


class ServiceUnavailableError(Exception):
    """Внешний сервис недоступен или ответил ошибкой."""


class MlClient:
    """Клиент ML-сервиса: результат акустической проверки по паре машина + проверка."""

    def __init__(self, base_url: str) -> None:
        self._http = httpx.AsyncClient(base_url=base_url, timeout=20.0)

    async def diagnose(self, vehicle_id: str, session_id: str) -> CheckResult:
        try:
            response = await self._http.post("/diagnose", json={"vehicle_id": vehicle_id, "session_id": session_id})
        except httpx.HTTPError as error:
            raise ServiceUnavailableError(f"ML-сервис недоступен: {error!r}") from error
        if response.status_code == 404:
            raise MlNotFoundError(f"{vehicle_id} {session_id}: {response.text}")
        if response.status_code >= 400:
            raise ServiceUnavailableError(f"ML-сервис ответил {response.status_code}: {response.text}")
        return CheckResult.model_validate(response.json())

    async def close(self) -> None:
        await self._http.aclose()


class ToirRejectedError(Exception):
    """ТОиР отклонил заявку: текст — причина из ответа."""


class ToirClient:
    """Клиент ТОиР: приём заявок на дефектовку."""

    def __init__(self, base_url: str) -> None:
        self._http = httpx.AsyncClient(base_url=base_url, timeout=20.0)

    async def create_ticket(self, draft: TicketDraft) -> str:
        """Отправить заявку, вернуть её номер (ticket_id)."""
        try:
            response = await self._http.post("/tickets", json=draft.toir_payload())
        except httpx.HTTPError as error:
            raise ServiceUnavailableError(f"ТОиР недоступен: {error!r}") from error
        if response.status_code >= 400:
            raise ToirRejectedError(f"{response.status_code}: {response.text}")
        return str(response.json()["ticket_id"])

    async def close(self) -> None:
        await self._http.aclose()
