from typing import Protocol
from uuid import UUID

from modules.chats.models.message_model import Message


class MessageRepository(Protocol):
    async def add(self, message: Message) -> None: ...
    async def recent_history(
        self, conversation_id: UUID, limit: int = 10
    ) -> list[Message]: ...
    async def list_for_conversation(
        self, conversation_id: UUID, limit: int = 50, offset: int = 0
    ) -> list[Message]: ...
