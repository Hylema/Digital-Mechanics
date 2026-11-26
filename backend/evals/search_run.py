"""Замер поиска по руководствам на эталонных вопросах. Модель DeepSeek не вызывается.

Эталон — `cases.json`: вопросы механика к руководствам заказчика со страницами ответа,
проверенными по тексту руководства. Поиск вызывается тем же инструментом `search_manual`,
что и у агента, через MCP-сервер работающего бэкенда (индекс держит бэкенд, второй
процесс его не откроет). Для каждого вопроса создаётся чат с машиной нужного двигателя
и после замера удаляется.

Что считается:
- найдено — хотя бы одна страница ответа есть в выдаче (страниц ответа обычно несколько,
  механику хватает одной);
- место — номер первой страницы ответа в выдаче;
- для вопросов без ответа (kind «нет_ответа», «чужой_двигатель») — нет ли в выдаче
  фрагментов с высокой релевантностью: их агент принял бы за ответ.

Запуск в контейнере бэкенда, когда он запущен:
    docker compose exec backend python evals/search_run.py
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

CASES_FILE = Path(__file__).resolve().parent / "cases.json"
NO_ANSWER_KINDS = {"нет_ответа", "чужой_двигатель"}


async def search(url: str, chat_id: str, query: str) -> list[dict[str, object]]:
    """Выдача инструмента search_manual для чата: фрагменты, лучшие первыми."""
    async with create_mcp_http_client(headers={"x-chat-id": chat_id}) as http:
        async with streamable_http_client(f"{url}/mcp", http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                result = await session.call_tool("search_manual", {"query": query})
    text = "".join(getattr(item, "text", "") for item in result.content)
    if result.is_error:
        raise RuntimeError(text)
    return json.loads(text)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Замер поиска по руководствам")
    parser.add_argument("--url", default="http://127.0.0.1:8200", help="Адрес бэкенда")
    parser.add_argument("--only", nargs="*", default=[], help="Вопросы с такими началами id")
    args = parser.parse_args()

    cases = [case for case in json.loads(CASES_FILE.read_text(encoding="utf-8"))
             if not args.only or any(str(case["id"]).startswith(prefix) for prefix in args.only)]
    found = answered = 0
    ranks: list[int] = []
    async with httpx.AsyncClient(base_url=args.url, timeout=120) as api:
        vehicles = (await api.get("/vehicles")).json()
        for case in cases:
            vehicle = next((v for v in vehicles if v["engine_model"] == case["engine"]), None)
            if vehicle is None:
                sys.exit(f"Нет машины с двигателем {case['engine']}")
            chat = (await api.post("/chats", json={"vehicle_id": vehicle["vehicle_id"], "session_id": None})).json()
            try:
                fragments = await search(args.url, chat["chat_id"], str(case["query"]))
            finally:
                await api.delete(f"/chats/{chat['chat_id']}")
            got = [(str(item["document"]), int(item["page"])) for item in fragments]
            if case["kind"] in NO_ANSWER_KINDS:
                strong = [item for item in fragments if item.get("relevance") == "высокая"]
                ok = not strong
                detail = "высокой релевантности нет" if ok else f"высокая релевантность: {len(strong)} фрагм."
            else:
                answered += 1
                relevant = {(str(item["document"]), int(item["page"])) for item in case["relevant"]}
                rank = next((position for position, key in enumerate(got, start=1) if key in relevant), None)
                ok = rank is not None
                if ok:
                    found += 1
                    ranks.append(rank)
                detail = f"место {rank}" if ok else "страницы ответа нет в выдаче"
            pages = ", ".join(f"{document.split('.')[0][:14]} {page}" for document, page in got)
            print(f"{'✓' if ok else '✗'} {case['id']}: {detail}  [{pages}]", flush=True)

    mean_rank = sum(ranks) / len(ranks) if ranks else 0
    print(f"\nНайдено страниц ответа: {found} из {answered}; среднее место {mean_rank:.1f}")


if __name__ == "__main__":
    asyncio.run(main())
