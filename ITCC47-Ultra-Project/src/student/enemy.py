"""Student enemy data."""
from src.api import EnemyDefinition, Position


class Enemy:
    __slots__ = ("_enemy_id", "_position", "_encounter_penalty")

    def __init__(self, enemy_id: str, position: Position, encounter_penalty: int) -> None:
        item = EnemyDefinition(enemy_id, position, encounter_penalty)
        self._enemy_id = item.enemy_id
        self._position = Position(position.row, position.column)
        self._encounter_penalty = item.encounter_penalty

    @property
    def enemy_id(self) -> str:
        return self._enemy_id

    @property
    def position(self) -> Position:
        return self._position

    @property
    def encounter_penalty(self) -> int:
        return self._encounter_penalty
