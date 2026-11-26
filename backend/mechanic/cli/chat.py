"""Консольный клиент к сервису агента — для проверки без интерфейса.

Сервис агента и заглушки должны быть запущены. Запуск:
    python -m mechanic.cli.chat VEH-001
"""

import argparse
import json
import sys

import httpx

OPENING_MESSAGE = "Разбери результат диагностики."


def print_turn(http: httpx.Client, chat_id: str, content: str) -> None:
    """Отправить сообщение и печатать события хода по мере прихода."""
    with http.stream("POST", f"/chats/{chat_id}/messages", json={"content": content}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line.removeprefix("data: "))
            match event["type"]:
                case "token":
                    print(event["text"], end="", flush=True)
                case "tool_start":
                    print(f"\n  → {event['name']} {json.dumps(event['input'], ensure_ascii=False)}", flush=True)
                case "tool_end":
                    mark = "ошибка" if event["is_error"] else "готово"
                    print(f"  ← {mark}: {event['result'][:200]}", flush=True)
                case "error":
                    print(f"\n[ошибка] {event['message']}", flush=True)
                case "done":
                    print("\n", flush=True)


def print_ticket(http: httpx.Client, chat_id: str) -> None:
    state = http.get(f"/chats/{chat_id}/ticket").json()
    print(json.dumps(state, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Чат с агентом «Цифровой механик»")
    parser.add_argument("vehicle_id", help="Идентификатор машины, например VEH-001")
    parser.add_argument("--url", default="http://127.0.0.1:8200", help="Адрес сервиса агента")
    args = parser.parse_args()

    with httpx.Client(base_url=args.url, timeout=None) as http:
        created = http.post("/chats", json={"vehicle_id": args.vehicle_id})
        if created.status_code != 201:
            sys.exit(f"Чат не создан: {created.text}")
        chat_id = created.json()["chat_id"]
        print(f"Чат {chat_id}. Команды: /ticket — черновик заявки, /confirm — отправить в ТОиР, /exit.\n")

        print_turn(http, chat_id, OPENING_MESSAGE)
        while True:
            try:
                content = input("> ").strip()
            except EOFError:
                break
            if content in ("/exit", ""):
                break
            if content == "/ticket":
                print_ticket(http, chat_id)
            elif content == "/confirm":
                confirmed = http.post(f"/chats/{chat_id}/ticket/confirm")
                print(confirmed.text)
            else:
                print_turn(http, chat_id, content)


if __name__ == "__main__":
    main()
