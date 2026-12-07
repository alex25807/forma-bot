"""SQLite FSM storage so in-progress forms survive process restarts."""

from __future__ import annotations

import json
from typing import Any, Mapping

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey

from app.services.database import arun, _conn


def _key_tuple(key: StorageKey) -> tuple:
    return (
        key.bot_id,
        key.chat_id,
        key.user_id,
        key.thread_id or 0,
        key.business_connection_id or "",
        key.destiny or "default",
    )


def _ensure_row(conn, parts: tuple) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO fsm_storage
            (bot_id, chat_id, user_id, thread_id, business_connection_id, destiny, state, data)
        VALUES (?, ?, ?, ?, ?, ?, NULL, '{}')
        """,
        parts,
    )


def _set_state_sync(parts: tuple, state: str | None) -> None:
    conn = _conn()
    _ensure_row(conn, parts)
    conn.execute(
        """
        UPDATE fsm_storage SET state = ?
        WHERE bot_id=? AND chat_id=? AND user_id=? AND thread_id=?
          AND business_connection_id=? AND destiny=?
        """,
        (state, *parts),
    )
    conn.close()


def _get_state_sync(parts: tuple) -> str | None:
    conn = _conn()
    row = conn.execute(
        """
        SELECT state FROM fsm_storage
        WHERE bot_id=? AND chat_id=? AND user_id=? AND thread_id=?
          AND business_connection_id=? AND destiny=?
        """,
        parts,
    ).fetchone()
    conn.close()
    return row[0] if row else None


def _set_data_sync(parts: tuple, data: Mapping[str, Any]) -> None:
    conn = _conn()
    _ensure_row(conn, parts)
    conn.execute(
        """
        UPDATE fsm_storage SET data = ?
        WHERE bot_id=? AND chat_id=? AND user_id=? AND thread_id=?
          AND business_connection_id=? AND destiny=?
        """,
        (json.dumps(data, ensure_ascii=False), *parts),
    )
    conn.close()


def _get_data_sync(parts: tuple) -> dict[str, Any]:
    conn = _conn()
    row = conn.execute(
        """
        SELECT data FROM fsm_storage
        WHERE bot_id=? AND chat_id=? AND user_id=? AND thread_id=?
          AND business_connection_id=? AND destiny=?
        """,
        parts,
    ).fetchone()
    conn.close()
    if not row or not row[0]:
        return {}
    try:
        loaded = json.loads(row[0])
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


class SQLiteFSMStorage(BaseStorage):
    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        value: str | None
        if state is None:
            value = None
        elif isinstance(state, State):
            value = state.state
        else:
            value = str(state)
        await arun(_set_state_sync, _key_tuple(key), value)

    async def get_state(self, key: StorageKey) -> str | None:
        return await arun(_get_state_sync, _key_tuple(key))

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        await arun(_set_data_sync, _key_tuple(key), dict(data))

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        return await arun(_get_data_sync, _key_tuple(key))

    async def close(self) -> None:
        return None
