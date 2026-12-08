"""Student character identity."""
from src.api import CharacterDefinition


class Character:
    __slots__ = ("_agent_id",)

    def __init__(self, agent_id: str) -> None:
        self._agent_id = CharacterDefinition(agent_id).agent_id

    @property
    def agent_id(self) -> str:
        return self._agent_id
