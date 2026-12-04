import unittest
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from modules.chats.repos.message_repo import MessageRepository


class MessagePaginationTests(unittest.IsolatedAsyncioTestCase):
    async def test_history_is_limited_and_chronological_without_citation_query(self):
        conversation_id = uuid4()
        now = datetime.now(UTC)
        rows = [
            dict(
                id=uuid4(),
                conversation_id=conversation_id,
                role="user",
                content=str(i),
                created_at=now - timedelta(seconds=i),
            )
            for i in range(10)
        ]
        cursor = AsyncMock()
        cursor.fetchall.return_value = rows
        db = AsyncMock()
        db.execute.return_value = cursor

        @asynccontextmanager
        async def connection(*args, **kwargs):
            yield db

        with patch("modules.chats.repos.message_repo.async_db_connection", connection):
            history = await MessageRepository("unused").recent_history(conversation_id)
        self.assertEqual(
            [message.content for message in history],
            [str(i) for i in reversed(range(10))],
        )
        self.assertEqual(db.execute.await_count, 1)
        query, params = db.execute.call_args.args
        self.assertIn("limit %s", query)
        self.assertEqual(params, (conversation_id, 10))

    async def test_display_only_fetches_citations_for_the_selected_page(self):
        conversation_id = uuid4()
        row = dict(
            id=uuid4(),
            conversation_id=conversation_id,
            role="user",
            content="hello",
            created_at=datetime.now(UTC),
        )
        messages = AsyncMock()
        messages.fetchall.return_value = [row]
        citations = AsyncMock()
        citations.fetchall.return_value = []
        db = AsyncMock()
        db.execute.side_effect = [messages, citations]

        @asynccontextmanager
        async def connection(*args, **kwargs):
            yield db

        with patch("modules.chats.repos.message_repo.async_db_connection", connection):
            result = await MessageRepository("unused").list_for_conversation(
                conversation_id, limit=25, offset=50
            )
        self.assertEqual(len(result), 1)
        self.assertEqual(
            db.execute.call_args_list[0].args[1], (conversation_id, 25, 50)
        )
        self.assertEqual(db.execute.call_args_list[1].args[1], ([row["id"]],))
