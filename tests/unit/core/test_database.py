import pytest
from sqlalchemy.exc import SQLAlchemyError

from llm_app.core import database


class FakeSession:
    def __init__(self) -> None:
        self.closed = False
        self.rolled_back = False

    def close(self) -> None:
        self.closed = True

    def rollback(self) -> None:
        self.rolled_back = True


def test_get_db_closes_session(monkeypatch) -> None:
    fake = FakeSession()
    monkeypatch.setattr(database, 'SessionLocal', lambda: fake)

    gen = database.get_db()
    assert next(gen) is fake
    with pytest.raises(StopIteration):
        next(gen)
    assert fake.closed is True


def test_get_db_rolls_back_on_sqlalchemy_error(monkeypatch) -> None:
    fake = FakeSession()
    monkeypatch.setattr(database, 'SessionLocal', lambda: fake)

    gen = database.get_db()
    next(gen)
    with pytest.raises(SQLAlchemyError):
        gen.throw(SQLAlchemyError('boom'))

    assert fake.rolled_back is True
    assert fake.closed is True
