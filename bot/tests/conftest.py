from collections import Counter
from datetime import UTC, datetime
from itertools import count

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Chat, Message, User


class TelegramSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.ids = count(100)

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if method.__api_method__ in {"answerCallbackQuery", "setMyCommands"}:
            return True
        return Message(
            message_id=next(self.ids),
            date=datetime.now(UTC),
            chat=Chat(id=int(method.chat_id), type="private"),
            from_user=User(id=bot.id, is_bot=True, first_name="AST"),
            text=getattr(method, "text", None),
        ).as_(bot)

    async def stream_content(self, *args, **kwargs):
        yield b""


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.filters = {}
        self.listings = []
        self.requests = []
        self.role = "admin"
        self.status = "completed"
        self.users = [
            {"id": "u1", "name": "Иван", "role": "manager", "department": "AST", "active": True}
        ]
        self.calculations = []
        self.proposals = []

    async def call(self, user, method, endpoint, **kwargs):
        self.calls.append((user, method, endpoint, kwargs))
        if endpoint == "me":
            return {"id": "admin", "role": self.role, "name": "Админ", "department": "AST"}
        if endpoint == "users":
            return self.users if method == "GET" else {"id": "u2", **kwargs["json"]}
        if endpoint.startswith("users/"):
            return {"id": "u1"}
        if endpoint == "requests":
            if method == "GET":
                return self.requests
            self.filters = kwargs["json"]["filters"]
            return {"id": "r1", "filters": self.filters}
        if endpoint.endswith("/pdf"):
            return b"%PDF-1.4\ntest"
        if endpoint.endswith("/calculate"):
            return {"id": "c1", "data": {"total_rub": "3000000", "currency": "RUB", "lines": []}}
        if endpoint.endswith("/proposals"):
            return {"id": "p1"}
        if endpoint.endswith("/seller-message"):
            return {"id": "s1", "text": "Guten Tag!"}
        if endpoint.endswith("/favorite"):
            row = next(row for row in self.listings if row["id"] == endpoint.split("/")[-2])
            row["favorite"] = not row.get("favorite", False)
            return {"favorite": row["favorite"]}
        if endpoint.endswith("/retry"):
            return {"retried": 1}
        if endpoint.endswith("/search"):
            return {"id": "j1", "status": "pending"}
        if method == "GET" and "/listings/" in endpoint:
            return next(row for row in self.listings if row["id"] == endpoint.rsplit("/", 1)[1])
        if endpoint.endswith("/listings"):
            params = kwargs.get("params", {})
            start = (params.get("page", 1) - 1) * params.get("page_size", 5)
            rows = [
                row
                for row in self.listings
                if not params.get("source") or row.get("source") == params["source"]
            ]
            counts = Counter(row["source"] for row in self.listings if row.get("source"))
            return {
                "items": rows[start : start + params.get("page_size", 5)],
                "total": len(rows),
                "source_counts": counts,
            }
        if endpoint == "import" or endpoint.endswith(("/manual", "/import")):
            return {
                "id": "l1",
                "request_id": "r1",
                "brand": "BMW",
                "model": "X5",
                "price": "25000",
                "currency": "EUR",
                "country": "DE",
            }
        if method == "PATCH" and "filters" in kwargs.get("json", {}):
            self.filters = kwargs["json"]["filters"]
        return {
            "id": "r1",
            "filters": self.filters,
            "status": "searching",
            "jobs": [{"id": "j1", "status": self.status}],
            "source_tasks": [],
            "calculations": self.calculations,
            "proposals": self.proposals,
        }


class FakePoller:
    def __init__(self):
        self.started = []

    def start(self, *args):
        self.started.append(args)
        return True


@pytest.fixture
async def harness():
    session = TelegramSession()
    bot = Bot("123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi", session=session)
    state = FSMContext(MemoryStorage(), StorageKey(bot_id=bot.id, chat_id=42, user_id=42))
    message = Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=42, type="private"),
        from_user=User(id=42, is_bot=False, first_name="Тест"),
        text="текст",
    ).as_(bot)
    yield bot, session, state, message, FakeAPI(), FakePoller()
    await bot.session.close()
