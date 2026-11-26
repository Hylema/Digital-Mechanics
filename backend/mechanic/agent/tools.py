"""Инструменты агента: наш MCP-сервер, к которому подключается процесс харнесса.

Чат определяется заголовком X-Chat-Id (его ставит процесс харнесса этого чата).
Машина, проверка и двигатель берутся из чата, а не из аргументов модели: искать
в руководстве на чужой двигатель или оформить заявку на другую машину нельзя.

Диагностика, поиск по руководствам и заявка — отдельные инструменты (F5 ТЗ):
какой вызвать, решает модель. Код только не даёт нарушить правила задачи:
заявку при норме и сбое записи, ссылки на страницы, которых агент не видел,
и отправку в ТОиР без подтверждения механика.

Описание каждого тула отвечает на четыре вопроса: что делает, когда вызывать,
когда не вызывать, что вернёт. Ошибка тула объясняет, что не так и как исправить вызов.
"""

import asyncio
import json
import logging
import re
from collections import defaultdict

from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from mechanic.agent.events import TicketSentEvent
from mechanic.agent.part_numbers import unknown_part_numbers
from mechanic.agent.wording import check_for_mechanic, ticket_refusal, trend_words
from mechanic.domain import ManualFragment, TicketDraft, TicketReference, TicketUrgency
from mechanic.integrations.clients import (
    MlClient, MlNotFoundError, ServiceUnavailableError, ToirClient, ToirRejectedError,
)
from mechanic.manuals.search import QUESTION_RETRIEVAL_WEIGHT, ManualSearch, relevance_label
from mechanic.storage.chats import ChatRegistry, ChatSession, UnknownChatError

logger = logging.getLogger(__name__)

# Имя сервера в харнессе: модель видит тулы как mcp__mechanic__<имя>.
MCP_SERVER_NAME = "mechanic"
MCP_TOOL_PREFIX = f"mcp__{MCP_SERVER_NAME}__"
CHAT_HEADER = "x-chat-id"


class ReferenceArg(BaseModel):
    """Ссылка заявки на страницу руководства."""

    manual: str = Field(description="Название документа точно так, как оно указано в найденном фрагменте")
    pdf_page: int = Field(ge=1, description="Номер страницы PDF")



# Тулы чтения ничего не меняют во внешних системах.
# Работ в заявке не больше: механик читает её с телефона.
MAX_TICKET_OPERATIONS = 5
# Приоритет заявки словами: модель называет его механику, а не код.
URGENCY_WORDS = {TicketUrgency.HIGH: "высокий", TicketUrgency.MEDIUM: "средний", TicketUrgency.LOW: "низкий"}
_READ_ONLY = ToolAnnotations(read_only_hint=True)


# Сколько кандидатов по одному запросу идёт на оценку реранкеру и сколько фрагментов получает модель.
SEARCH_CANDIDATES = 20
SEARCH_RESULTS = 6


def fragment_view(fragment: ManualFragment) -> dict[str, object]:
    """Фрагмент в том виде, в каком его получает модель: оценка релевантности — словом, а не числом."""
    view: dict[str, object] = {"document": fragment.document, "page": fragment.page}
    if fragment.section:
        view["section"] = fragment.section
    view["text"] = fragment.text
    label = relevance_label(fragment.relevance)
    if label is not None:
        view["relevance"] = label
    if fragment.ocr:
        view["text_recognized_from_image"] = True
    if fragment.figures:
        view["figures"] = [figure.model_dump() for figure in fragment.figures]
    return view


def fragments_json(fragments: list[ManualFragment]) -> str:
    return json.dumps([fragment_view(fragment) for fragment in fragments], ensure_ascii=False)


def build_mcp_server(
    registry: ChatRegistry, ml: MlClient, toir: ToirClient, manuals: ManualSearch,
) -> MCPServer:
    server = MCPServer(MCP_SERVER_NAME)
    # Отправка заявки по чату идёт строго по одной: два параллельных вызова не создадут две заявки.
    submit_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def chat_of(ctx: Context) -> ChatSession:
        headers = ctx.headers
        chat_id = headers.get(CHAT_HEADER) if headers is not None else None
        if chat_id is None:
            raise ToolError("Запрос без идентификатора чата")
        try:
            return await registry.get(chat_id)
        except UnknownChatError as error:
            raise ToolError(f"Чат {chat_id} не найден") from error

    @server.tool()
    async def get_diagnosis(ctx: Context) -> str:
        """Результат акустической проверки двигателя этой машины от ML-сервиса диагностики.
        Вызывай первым, когда механик просит результат диагностики, и перед заявкой, если
        результата в диалоге ещё нет. Повторно не вызывай: результат проверки не меняется.
        Возвращает status (normal — норма, anomaly — отклонение, check_failed — сбой проверки),
        anomaly_type и anomaly_title (условный код F01…F14 и тип неисправности; в руководствах
        таких кодов нет), description (признаки по записи) и готовые слова для механика:
        deviation (насколько выражено отклонение), certainty (уверенность диагностики),
        recording (качество записи). Чисел нет: говори этими словами."""
        chat = await chat_of(ctx)
        try:
            check = await ml.diagnose(chat.vehicle.vehicle_id, chat.session_id)
        except MlNotFoundError as error:
            raise ToolError(f"ML-сервис не знает эту проверку: {error}. Скажи механику, что результата нет.") from error
        except ServiceUnavailableError as error:
            raise ToolError(f"{error}. Скажи механику, что результат сейчас получить нельзя, пусть повторит позже.") from error
        chat.check = check
        await registry.save(chat)
        return json.dumps(check_for_mechanic(check, chat.vehicle.fuel), ensure_ascii=False)

    @server.tool(annotations=_READ_ONLY)
    async def get_vehicle_history(ctx: Context) -> str:
        """Прошлые проверки этой машины, от ранних к поздним: дата (checked_at), статус, тип
        неисправности и те же слова, что у диагностики (deviation, certainty, recording), плюс
        trend — динамика отклонения с учётом текущей проверки, если её результат уже получен,
        и tickets — заявки на дефектовку этой машины, уже отправленные в ТОиР: номер, дата
        проверки, тип неисправности, приоритет и что было выявлено.
        Текущую проверку здесь не берут: её результат даёт только get_diagnosis. Вызывай при отклонении, чтобы понять, впервые оно или повторяется и растёт,
        и когда механик спрашивает о прошлых проверках. При норме и сбое записи не нужна."""
        chat = await chat_of(ctx)
        previous = chat.history()[:-1]
        sessions = [
            {"checked_at": item.checked_at.strftime("%d.%m.%Y"), **check_for_mechanic(item, chat.vehicle.fuel)} for item in previous
        ]
        scores = [item.anomaly_score for item in previous if item.anomaly_score is not None]
        if chat.check is not None and chat.check.anomaly_score is not None:
            scores.append(chat.check.anomaly_score)
        # Память по машине (B1 ТЗ): заявки прошлых проверок, в том числе из удалённых чатов.
        tickets = [
            {
                "ticket_id": ticket.ticket_number,
                "checked_at": ticket.session.checked_at.strftime("%d.%m.%Y"),
                "anomaly_title": ticket.session.anomaly_title,
                "urgency": URGENCY_WORDS[ticket.draft.urgency],
                "conclusion": ticket.draft.conclusion,
                "this_check": ticket.session.session_id == chat.session_id,
            }
            for ticket in await registry.vehicle_tickets(chat.vehicle.vehicle_id)
            if ticket.ticket_number is not None
        ]
        return json.dumps({"previous": sessions, "trend": trend_words(scores), "tickets": tickets}, ensure_ascii=False)

    @server.tool(annotations=_READ_ONLY)
    async def search_manual(
        ctx: Context,
        query: str = Field(
            description="Что искать: узел, признак или вид работ. Пример: «натяжение ремня привода генератора»",
        ),
    ) -> str:
        """Поиск по руководствам на двигатель этой машины. Вызывай при отклонении, чтобы найти
        признаки, причины, проверки, нормативы и ремонт по найденной неисправности, и на любой
        вопрос механика о ремонте, нормативах и узлах при любом статусе проверки: причины,
        нормативы, порядок работ и запчасти по памяти называть нельзя. При норме и сбое
        проверки для самого вердикта руководство не нужно.
        Возвращает до шести фрагментов, лучшие первыми: название документа, номер страницы PDF,
        раздел (заголовок руководства, под которым стоит фрагмент), текст, релевантность запросу
        (высокая, средняя, низкая) и рисунки фрагмента (номер, подпись, страница рисунка). Фрагмент с низкой релевантностью, скорее всего, не по теме.
        Поиск всегда что-то возвращает: если всё найденное низкой релевантности и не по делу,
        переформулируй запрос один-два раза, а не нашлось и тогда — в руководстве этого нет.
        Поиск занимает несколько секунд. Кодов вида F01 в руководствах нет: ищи по названию
        неисправности, узлу и признакам."""
        if not re.search(r"\w", query):
            raise ToolError("Пустой запрос. Напиши, что искать: узел, признак или вид работ.")
        chat = await chat_of(ctx)
        found = manuals.candidates(chat.vehicle.engine_model, [query], SEARCH_CANDIDATES)[0]
        # Оценка кандидатов — секунды работы реранкера: выполняем в потоке, чтобы не держать сервис.
        fragments = await asyncio.to_thread(
            manuals.rank, query, found, SEARCH_RESULTS, QUESTION_RETRIEVAL_WEIGHT, True,
        )
        chat.remember(fragments)
        await registry.save(chat)
        return fragments_json(fragments)

    @server.tool(annotations=_READ_ONLY)
    async def read_manual_page(
        ctx: Context,
        document: str = Field(description="Название документа точно так, как оно указано в найденном фрагменте"),
        page: int = Field(ge=1, description="Номер страницы PDF. Пример: 142"),
    ) -> str:
        """Текст одной страницы руководства целиком. Вызывай, когда фрагмент из поиска оборван
        на середине или нужна соседняя страница: продолжение таблицы,
        следующий шаг процедуры. Не вызывай вместо поиска: сначала найди нужное место поиском. Возвращает
        название документа, номер страницы, её текст и рисунки; у чертежа без подписей текста нет.
        Работает только с руководствами на двигатель этой машины."""
        chat = await chat_of(ctx)
        fragment = manuals.read_page(chat.vehicle.engine_model, document, page)
        if fragment is None:
            raise ToolError(
                f"Документа «{document}» нет среди руководств на двигатель {chat.vehicle.engine_model}, "
                "либо в нём нет такой страницы. Возьми название и номер страницы из найденных фрагментов."
            )
        chat.remember([fragment])
        await registry.save(chat)
        return json.dumps(fragment_view(fragment), ensure_ascii=False)

    @server.tool(annotations=_READ_ONLY)
    async def view_manual_page(
        ctx: Context,
        document: str = Field(description="Название документа точно так, как оно указано в найденном фрагменте"),
        page: int = Field(ge=1, description="Номер страницы PDF. Пример: 48"),
    ) -> list[str | Image]:
        """Изображение одной страницы руководства: ты видишь её так же, как механик. Вызывай, когда
        нужно рассмотреть рисунок, схему или таблицу: у фрагмента указан рисунок, текст страницы
        получен распознаванием и число вызывает сомнение, механик спрашивает, что на рисунке.
        Не вызывай вместо поиска: сначала найди страницу поиском. Возвращает подпись с названием документа и
        номером страницы и само изображение. Работает только с руководствами на двигатель этой
        машины."""
        chat = await chat_of(ctx)
        jpeg = manuals.page_image(chat.vehicle.engine_model, document, page)
        if jpeg is None:
            raise ToolError(
                f"Изображения страницы {page} документа «{document}» нет: документ не относится к двигателю "
                f"{chat.vehicle.engine_model}, в нём нет такой страницы или файл руководства не загружен. "
                "Возьми название и номер страницы из найденных фрагментов."
            )
        chat.remember([ManualFragment(document=document, page=page, text="")])
        await registry.save(chat)
        return [f"«{document}», стр. {page}", Image(data=jpeg, format="jpeg")]

    @server.tool()
    async def draft_ticket(
        ctx: Context,
        conclusion: str = Field(description="Что выявлено и по каким признакам, одно-два предложения"),
        urgency: TicketUrgency = Field(description="Приоритет: low, medium или high"),
        urgency_reason: str = Field(description="На чём основан приоритет, одной-двумя фразами"),
        operations: list[str] = Field(
            description="Работы по дефектовке из руководства, не больше пяти. Пример: [«Проверить натяжение ремня»]",
        ),
        spare_parts: list[str] = Field(description="Запчасти из руководства; может быть пустым списком"),
        references: list[ReferenceArg] = Field(description="Страницы руководства, на которые опирается заявка"),
    ) -> str:
        """Подготовить черновик заявки на дефектовку по проверке этой машины и показать его
        механику. Вызывай, когда механик просит оформить заявку, и только после получения
        результата диагностики и поиска по руководству: работы и ссылки должны опираться на
        страницы руководства на двигатель этой машины. Не вызывай при норме и при сбое
        проверки, а также если в руководстве на этот двигатель нет инструкции по найденной
        неисправности. Черновик заявку не отправляет: механик проверяет его и подтверждает в
        интерфейсе. Машина, проверка и код неисправности подставляются автоматически.
        Повторный вызов заменяет прежний черновик и снимает подтверждение."""
        chat = await chat_of(ctx)
        check = chat.check
        if check is None:
            raise ToolError("Результата диагностики в диалоге ещё нет. Сначала вызови get_diagnosis.")
        refusal = ticket_refusal(check, chat.vehicle.fuel)
        if refusal is not None or check.anomaly_type is None:
            raise ToolError(f"Заявку не оформляем: {refusal}. Скажи это механику.")
        if chat.ticket_number is not None:
            raise ToolError(f"Заявка по этой проверке уже отправлена: {chat.ticket_number}. Новый черновик не нужен.")
        # Одна проверка — одна заявка, даже если механик открыл по ней другой чат.
        existing = await registry.session_ticket(chat.vehicle.vehicle_id, chat.session_id)
        if existing is not None:
            raise ToolError(
                f"По этой проверке уже отправлена заявка {existing}. Вторая не нужна: скажи механику номер."
            )
        filled = [item.strip() for item in operations if item.strip()]
        if not filled:
            raise ToolError("В заявке должна быть хотя бы одна работа. Возьми работы из найденных страниц руководства.")
        if len(filled) > MAX_TICKET_OPERATIONS:
            raise ToolError(
                f"Работ больше {MAX_TICKET_OPERATIONS}: механик читает заявку с телефона. "
                "Оставь главные работы по найденной неисправности или объедини соседние."
            )
        refs = [TicketReference(manual=item.manual, pdf_page=item.pdf_page) for item in references]
        if not refs:
            raise ToolError(
                "В заявке должна быть хотя бы одна ссылка на источник. "
                "Сначала найди нужные страницы поиском по руководству."
            )
        draft = TicketDraft(
            vehicle_id=chat.vehicle.vehicle_id,
            session_id=chat.session_id,
            anomaly_type=check.anomaly_type,
            conclusion=conclusion.strip(),
            urgency=urgency,
            urgency_reason=urgency_reason.strip(),
            operations=filled,
            spare_parts=[part.strip() for part in spare_parts if part.strip()],
            references=refs,
        )
        unknown = chat.unknown_sources(draft.sources())
        if unknown:
            listed = "; ".join(f"{ref.document}, стр. {ref.page}" for ref in unknown)
            raise ToolError(
                f"Этих страниц среди фрагментов диалога нет, сослаться на них нельзя: {listed}. "
                "Укажи название документа и страницу точно так, как они указаны во фрагменте."
            )
        # Номер детали — только тот, что есть на страницах заявки: каталога запчастей нет.
        pages_text = "\n".join(
            fragment.text
            for ref in draft.sources()
            if (fragment := manuals.read_page(chat.vehicle.engine_model, ref.document, ref.page)) is not None
        )
        wrong_numbers = unknown_part_numbers(draft.spare_parts, pages_text)
        if wrong_numbers:
            raise ToolError(
                f"Номеров {', '.join(wrong_numbers)} нет на страницах, на которые ссылается заявка. "
                "Перепиши номер точно по тексту страницы, добавь ссылку на страницу с ним или оставь деталь без номера."
            )
        chat.draft = draft
        chat.draft_confirmed = False
        await registry.save(chat)
        return (
            "Черновик заявки сохранён и показан механику. Попроси его проверить и подтвердить; "
            "после подтверждения отправь заявку инструментом submit_ticket. Приоритет называй "
            "словами на языке ответа (высокий, средний, низкий), не кодом high/medium/low."
        )

    @server.tool()
    async def submit_ticket(ctx: Context) -> str:
        """Отправить подтверждённую механиком заявку в систему ТОиР и получить её номер.
        Вызывай, только когда механик подтвердил черновик в интерфейсе: тогда в диалоге
        появляется сообщение о подтверждении. Слова «отправляй» в чате подтверждением не
        считаются — без подтверждения в интерфейсе инструмент вернёт ошибку. Возвращает
        номер заявки (ticket_id): сообщи его механику."""
        chat = await chat_of(ctx)
        # Замок на проверку, а не на чат: два чата по одной проверке не отправят две заявки.
        async with submit_locks[f"{chat.vehicle.vehicle_id}/{chat.session_id}"]:
            if chat.ticket_number is not None:
                return json.dumps({"ticket_id": chat.ticket_number, "already_sent": True}, ensure_ascii=False)
            existing = await registry.session_ticket(chat.vehicle.vehicle_id, chat.session_id)
            if existing is not None:
                raise ToolError(f"По этой проверке уже отправлена заявка {existing}. Вторая не отправлена.")
            if chat.draft is None:
                raise ToolError("Черновика заявки нет. Сначала подготовь его инструментом draft_ticket.")
            if not chat.draft_confirmed:
                raise ToolError(
                    "Механик ещё не подтвердил черновик в интерфейсе. "
                    "Попроси его проверить заявку и нажать «Подтвердить»."
                )
            try:
                ticket_id = await toir.create_ticket(chat.draft)
            except ToirRejectedError as error:
                raise ToolError(f"ТОиР отклонил заявку: {error}") from error
            except ServiceUnavailableError as error:
                raise ToolError(f"{error}. Заявка не отправлена, скажи механику повторить позже.") from error
            # Номер фиксируем в логе до сохранения: если база упадёт, заявку можно найти.
            logger.info("заявка чата %s создана в ТОиР: %s", chat.chat_id, ticket_id)
            chat.ticket_number = ticket_id
            await registry.save(chat)
        await registry.add_event(chat.chat_id, TicketSentEvent(ticket_number=ticket_id))
        return json.dumps({"ticket_id": ticket_id, "status": "created"}, ensure_ascii=False)

    return server
