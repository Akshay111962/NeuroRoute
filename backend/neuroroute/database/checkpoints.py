"""Run setup separately with migration credentials, never as a runtime role."""

import asyncio
import os

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection
from psycopg.rows import dict_row


def saver(connection):
    return AsyncPostgresSaver(connection, serde=JsonPlusSerializer(allowed_msgpack_modules=None))


async def setup(url, sslmode="verify-full"):
    async with await AsyncConnection.connect(
        url,
        sslmode=sslmode,
        autocommit=True,
        row_factory=dict_row,
        options="-c search_path=nr_checkpoints,pg_temp",
    ) as conn:
        await saver(conn).setup()
        await conn.execute("""grant select,insert,update,delete on
            nr_checkpoints.checkpoints,nr_checkpoints.checkpoint_blobs,
            nr_checkpoints.checkpoint_writes to nr_checkpoint""")


if __name__ == "__main__":
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(setup(os.environ["MIGRATION_DATABASE_URL"]))
