import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest
from sqlalchemy.engine import Connection, CursorResult
from sqlalchemy.ext.asyncio import AsyncConnection

from agno.agents.codex import _subscription
from agno.db.base import AsyncBaseDb


@pytest.fixture
def lock_database(is_async):
    if is_async:
        connection = Mock(spec=AsyncConnection)
        db = Mock(spec=AsyncBaseDb)
        db.db_engine = SimpleNamespace(connect=AsyncMock(return_value=connection))
    else:
        connection = Mock(spec=Connection)
        db = Mock(db_engine=SimpleNamespace(connect=Mock(return_value=connection)))
    connection.execute.return_value = Mock(spec=CursorResult)
    return db, connection


@pytest.mark.parametrize("operation", ["execute", "commit"])
@pytest.mark.parametrize(
    ("is_async", "error_type"),
    [(False, ConnectionError), (True, ConnectionError), (True, asyncio.CancelledError)],
    ids=["sync-error", "async-error", "async-cancelled"],
)
async def test_failed_lock_acquire_discards_connection(lock_database, is_async, operation, error_type):
    db, connection = lock_database
    connection.execute.return_value.scalar.return_value = True
    error = error_type("advisory lock acquisition interrupted")
    getattr(connection, operation).side_effect = error

    with pytest.raises(error_type) as exc_info:
        await _subscription._database_lock(db, "agent-1")

    assert exc_info.value is error
    assert connection.mock_calls[-2:] == [call.invalidate(), call.close()]
    if is_async:
        connection.invalidate.assert_awaited_once_with()
        connection.close.assert_awaited_once_with()


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
async def test_busy_lock_returns_healthy_connection_to_pool(lock_database, is_async):
    db, connection = lock_database
    connection.execute.return_value.scalar.return_value = False

    assert await _subscription._database_lock(db, "agent-1") is None

    connection.invalidate.assert_not_called()
    if is_async:
        connection.close.assert_awaited_once_with()
    else:
        connection.close.assert_called_once_with()
