"""Snapshot-driven graph navigation controller."""
from collections import deque
from math import lcm

from src.api import WorldAction, WorldActionType, Position


_DELTAS = (
    (WorldActionType.MOVE_NORTH, -1, 0),
    (WorldActionType.MOVE_SOUTH, 1, 0),
    (WorldActionType.MOVE_WEST, 0, -1),
    (WorldActionType.MOVE_EAST, 0, 1),
)


class AgentController:
    """Navigate from the current observation; never assume an action succeeded."""

    def __init__(self) -> None:
        self._last_level = None
        self._last_position = None
        self._visits = {}

    def _path(self, state, goal, blocked):
        start = (state.agent_position.row, state.agent_position.column)
        target = (goal.row, goal.column)
        queue = deque([start])
        previous = {start: None}
        while queue:
            current = queue.popleft()
            if current == target:
                break
            r, c = current
            for _, dr, dc in _DELTAS:
                nxt = (r + dr, c + dc)
                if nxt in previous or nxt in blocked:
                    continue
                pos = Position(*nxt)
                if state.terrain.is_traversable(pos):
                    previous[nxt] = current
                    queue.append(nxt)
        if target not in previous:
            return None
        path = []
        node = target
        while previous[node] is not None:
            path.append(node)
            node = previous[node]
        path.reverse()
        return path

    def _timed_route(self, state, blocked, patrol_data):
        """Return the first safe move/wait on a time-expanded patrol route."""
        start = (state.agent_position.row, state.agent_position.column)
        goal = (state.exit_position.row, state.exit_position.column)
        if start == goal:
            return []
        periods = [len(patrol.positions) for patrol, _ in patrol_data]
        cycle = 1
        for period in periods:
            cycle = lcm(cycle, period)
        limit = max(0, state.max_turns - state.turn)
        queue = deque([(start, 0)])
        previous = {(start, 0): None}
        first_action = {}
        finish = None

        def occupied(offset):
            cells = set()
            for patrol, phase in patrol_data:
                cells.add((patrol.positions[(phase + offset) % len(patrol.positions)].row,
                           patrol.positions[(phase + offset) % len(patrol.positions)].column))
            return cells

        while queue:
            cell, elapsed = queue.popleft()
            key = (cell, elapsed)
            if cell == goal:
                finish = key
                break
            if elapsed >= limit:
                continue
            now_occupied = occupied(elapsed)
            next_occupied = occupied(elapsed + 1)
            r, c = cell
            candidates = []
            for action_type, dr, dc in _DELTAS:
                nxt = (r + dr, c + dc)
                pos = Position(*nxt)
                if nxt in blocked or not state.terrain.is_traversable(pos):
                    continue
                if nxt in now_occupied or nxt in next_occupied:
                    continue
                candidates.append((nxt, action_type))
            # Waiting is useful when a patrol is about to pass a junction.
            if cell not in next_occupied:
                candidates.append((cell, WorldActionType.WAIT))
            for nxt, action in candidates:
                next_key = (nxt, (elapsed + 1) % cycle)
                if next_key in previous:
                    continue
                previous[next_key] = key
                first_action[next_key] = first_action.get(key, action)
                queue.append(next_key)
        if finish is None:
            return None
        if finish == (start, 0):
            return []
        return first_action[finish]

    def choose_action(self, state, agent_id: str) -> WorldAction:
        allowed = set(state.allowed_actions)
        here = state.agent_position
        current = (here.row, here.column)
        self._visits[current] = self._visits.get(current, 0) + 1

        # Collection is an explicit action and does not move the explorer.
        collected = set(state.collected_artifact_ids)
        for artifact in state.level.artifacts:
            if (artifact.artifact_id not in collected
                    and artifact.position == here
                    and WorldActionType.COLLECT in allowed):
                return WorldAction(WorldActionType.COLLECT, target_id=artifact.artifact_id)

        exit_pos = state.exit_position
        # Current observations are authoritative for moving patrols and defeated enemies.
        defeated = set(state.defeated_enemy_ids)
        static_blockers = {}
        patrol_ids = {patrol.enemy_id for patrol in state.level.patrols}
        for enemy in state.level.enemies:
            if enemy.enemy_id not in defeated and enemy.enemy_id not in patrol_ids:
                static_blockers[(enemy.position.row, enemy.position.column)] = enemy

        observations = {item.enemy_id: item for item in state.enemy_observations}
        patrol_data = []
        for patrol in state.level.patrols:
            observation = observations.get(patrol.enemy_id)
            phase = (observation.phase if observation is not None and observation.phase is not None
                     else (patrol.initial_phase + state.turn) % len(patrol.positions))
            patrol_data.append((patrol, phase))

        patrol_cells = set()
        next_patrol_cells = set()
        for patrol, phase in patrol_data:
            now = patrol.positions[phase]
            after = patrol.positions[(phase + 1) % len(patrol.positions)]
            patrol_cells.add((now.row, now.column))
            next_patrol_cells.add((after.row, after.column))

        # First find a route that respects the repeating patrol clock and avoids
        # static blockers. If a blocker is unavoidable, the fallback route lets
        # the controller approach and explicitly engage it.
        blocked = set(static_blockers)
        blocked.discard(current)
        if patrol_data:
            timed_action = self._timed_route(state, blocked, patrol_data)
            if timed_action is not None:
                if timed_action is WorldActionType.WAIT:
                    return WorldAction.wait()
                if isinstance(timed_action, WorldActionType) and timed_action in allowed:
                    return WorldAction(timed_action)
            # No clear timed route: plan through static enemies and handle the
            # first blocker with ENGAGE, then replan from the new snapshot.
            route = self._path(state, exit_pos, set())
        else:
            route = self._path(state, exit_pos, blocked)
            if route is None:
                route = self._path(state, exit_pos, set())

        if route:
            nxt = route[0]
            blocker = static_blockers.get(nxt)
            if blocker is not None:
                if here.manhattan_distance(blocker.position) == 1 and WorldActionType.ENGAGE in allowed:
                    unsafe_after_engage = False
                    for patrol, phase in patrol_data:
                        next_position = patrol.positions[(phase + 1) % len(patrol.positions)]
                        if next_position == here:
                            unsafe_after_engage = True
                            break
                    if not unsafe_after_engage:
                        return WorldAction(WorldActionType.ENGAGE, target_id=blocker.enemy_id)
                # Find a route to a neighboring tile of the blocker.
                options = []
                for action_type, dr, dc in _DELTAS:
                    pos = Position(here.row + dr, here.column + dc)
                    cell = (pos.row, pos.column)
                    if (pos != blocker.position and state.terrain.is_traversable(pos)
                            and cell not in patrol_cells and cell not in next_patrol_cells):
                        options.append((action_type, pos))
                if options:
                    return WorldAction(options[0][0])
            for action_type, dr, dc in _DELTAS:
                if (here.row + dr, here.column + dc) == nxt:
                    if nxt not in patrol_cells and nxt not in next_patrol_cells and action_type in allowed:
                        return WorldAction(action_type)

        if current == (exit_pos.row, exit_pos.column) and WorldActionType.EXIT in allowed:
            return WorldAction(WorldActionType.EXIT)

        # If no route step is currently safe, WAIT only when the rules permit it.
        if WorldActionType.WAIT in allowed:
            return WorldAction.wait()
        return WorldAction(WorldActionType.EXIT) if WorldActionType.EXIT in allowed and current == (exit_pos.row, exit_pos.column) else WorldAction.wait()
