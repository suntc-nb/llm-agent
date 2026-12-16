from types import TracebackType
from typing import Self

import pytest
from sqlalchemy.exc import SQLAlchemyError

from llm_app.core import database


class FakeSession:
    def __init__(self) -> None:
        self.closed = False
        self.rolled_back = False

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.closed = True

    async def __aenter__(self) -> Self:
        return self

    async def rollback(self) -> None:
        self.rolled_back = True


async def test_get_db_closes_session(monkeypatch) -> None:
    fake = FakeSession()
    monkeypatch.setattr(database, 'SessionLocal', lambda: fake)

    gen = database.get_db()
    assert await anext(gen) is fake
    with pytest.raises(StopAsyncIteration):
        await anext(gen)
    assert fake.closed is True


async def test_get_db_rolls_back_on_sqlalchemy_error(monkeypatch) -> None:
    fake = FakeSession()
    monkeypatch.setattr(database, 'SessionLocal', lambda: fake)

    gen = database.get_db()
    await anext(gen)
    with pytest.raises(SQLAlchemyError):
        await gen.athrow(SQLAlchemyError('boom'))

    assert fake.rolled_back is True
    assert fake.closed is True
