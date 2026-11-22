import logging
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.core.errors import DatabaseError
from app.db.schema import SCHEMA

logger = logging.getLogger(__name__)


class QuestDB:
    def __init__(self, dsn: str):
        self.dsn = dsn

    async def execute(self, sql: str, params: tuple = (), fetch: bool = False) -> list[dict]:
        try:
            async with await psycopg.AsyncConnection.connect(
                self.dsn, autocommit=True, row_factory=dict_row
            ) as connection:
                async with connection.cursor() as cursor:
                    await cursor.execute(sql, params, prepare=False)
                    rows = await cursor.fetchall() if fetch else []
                    return [{k: self._utc(v) for k, v in row.items()} for row in rows]
        except psycopg.Error:
            logger.exception("questdb_operation_failed")
            raise DatabaseError() from None

    @staticmethod
    def _utc(value: Any) -> Any:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value

    async def initialize(self) -> None:
        for statement in SCHEMA:
            await self.execute(statement)

    async def health(self) -> None:
        await self.execute("SELECT 1", fetch=True)
