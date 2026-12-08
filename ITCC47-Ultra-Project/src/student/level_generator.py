"""Assemble a complete initial level using the injected terrain provider."""
from collections import deque
import random

from src.api import (
    LevelDefinition, CharacterDefinition, ArtifactDefinition, EnemyDefinition,
    Position, GenerationFailure, TerrainTopology,
)


class LevelGenerator:
    def __init__(self, terrain_generator) -> None:
        if terrain_generator is None or not callable(getattr(terrain_generator, "generate_terrain", None)):
            raise TypeError("terrain_generator must provide generate_terrain")
        self._terrain_generator = terrain_generator

    @staticmethod
    def _graph(terrain):
        cells = {(r, c) for r, row in enumerate(terrain.terrain_rows)
                 for c, ch in enumerate(row) if ch == "."}
        graph = {}
        for r, c in cells:
            graph[(r, c)] = tuple((r + dr, c + dc) for dr, dc in
                                  ((-1, 0), (1, 0), (0, -1), (0, 1))
                                  if (r + dr, c + dc) in cells)
        return graph

    @staticmethod
    def _distances(graph, start):
        distances = {start: 0}
        queue = deque([start])
        while queue:
            node = queue.popleft()
            for nxt in graph[node]:
                if nxt not in distances:
                    distances[nxt] = distances[node] + 1
                    queue.append(nxt)
        return distances

    @staticmethod
    def _alternate(graph, start, end):
        # An alternate simple path exists iff some edge on one shortest path
        # can be removed while preserving endpoint connectivity.
        previous = {start: None}
        queue = deque([start])
        while queue and end not in previous:
            node = queue.popleft()
            for nxt in graph[node]:
                if nxt not in previous:
                    previous[nxt] = node
                    queue.append(nxt)
        if end not in previous:
            return False
        path_edges = []
        node = end
        while previous[node] is not None:
            parent = previous[node]
            path_edges.append((parent, node))
            node = parent
        for a, b in path_edges:
            seen = {start}
            queue = deque([start])
            while queue:
                node = queue.popleft()
                for nxt in graph[node]:
                    if (node == a and nxt == b) or (node == b and nxt == a):
                        continue
                    if nxt not in seen:
                        seen.add(nxt)
                        queue.append(nxt)
            if end in seen:
                return True
        return False

    def generate_level(self, specification, seed: int) -> LevelDefinition:
        if type(seed) is not int or seed < 0:
            raise GenerationFailure("LevelGenerator", "seed must be a nonnegative integer")
        rng = random.Random(seed)
        last_reason = "no candidate met the requested constraints"
        for attempt in range(specification.max_attempts):
            terrain_seed = seed if attempt == 0 else seed + attempt
            try:
                terrain = self._terrain_generator.generate_terrain(specification.terrain_spec, terrain_seed)
            except GenerationFailure:
                last_reason = "terrain dependency did not produce a candidate"
                continue
            except Exception as exc:
                raise GenerationFailure("LevelGenerator", "terrain dependency failed") from None

            graph = self._graph(terrain)
            if len(graph) < 2:
                continue
            degrees = {p: len(ns) for p, ns in graph.items()}
            branches = sum(d >= 3 for d in degrees.values())
            dead_ends = sum(d == 1 for d in degrees.values())
            if branches < specification.min_branch_tiles or dead_ends > specification.max_dead_end_tiles:
                continue

            endpoints = list(graph)
            rng.shuffle(endpoints)
            pair = None
            for start in endpoints:
                distances = self._distances(graph, start)
                candidates = [end for end, distance in distances.items()
                              if end != start and specification.min_route_moves <= distance <= specification.max_route_moves]
                rng.shuffle(candidates)
                for end in candidates:
                    if specification.terrain_spec.topology in (
                            TerrainTopology.STRAIGHT_PATH, TerrainTopology.BENT_PATH,
                            TerrainTopology.BRANCHING_TREE,
                        ):
                        if degrees[start] != 1 or degrees[end] != 1:
                            continue
                    if specification.require_alternate_path and not self._alternate(graph, start, end):
                        continue
                    if distances[end] + 1 > specification.max_turns:
                        continue
                    pair = (start, end)
                    break
                if pair:
                    break
            if pair is None:
                continue
            start, end = pair

            all_entities = specification.artifact_count + specification.enemy_count
            if specification.allow_entities_on_endpoints:
                artifact_cells = list(graph)
                enemy_cells = [p for p in graph if p != start]
            else:
                artifact_cells = [p for p in graph if p not in (start, end)]
                enemy_cells = list(artifact_cells)

            if specification.allow_entity_overlap:
                if (specification.artifact_count and not artifact_cells) or (specification.enemy_count and not enemy_cells):
                    continue
                artifact_positions = [rng.choice(artifact_cells) for _ in range(specification.artifact_count)]
                enemy_positions = [rng.choice(enemy_cells) for _ in range(specification.enemy_count)]
            else:
                # Enemies cannot occupy the start even when endpoint placement
                # is enabled; artifacts may use it when the specification allows.
                if len(enemy_cells) < specification.enemy_count:
                    continue
                enemy_positions = rng.sample(enemy_cells, specification.enemy_count) if specification.enemy_count else []
                remaining_for_artifacts = [p for p in artifact_cells if p not in set(enemy_positions)]
                if len(remaining_for_artifacts) < specification.artifact_count:
                    continue
                artifact_positions = (rng.sample(remaining_for_artifacts, specification.artifact_count)
                                      if specification.artifact_count else [])

            artifacts = tuple(
                ArtifactDefinition(f"artifact-{i}", Position(*artifact_positions[i]),
                                   rng.randint(specification.artifact_value_min, specification.artifact_value_max))
                for i in range(specification.artifact_count)
            )
            enemies = tuple(
                EnemyDefinition(f"enemy-{i}", Position(*enemy_positions[i]),
                                rng.randint(specification.enemy_penalty_min, specification.enemy_penalty_max))
                for i in range(specification.enemy_count)
            )
            # LevelDefinition is an initial arrangement; patrol schedules are
            # supplied separately by instructor worlds and are not generated here.
            return LevelDefinition(
                level_id=specification.level_id,
                profile_id=specification.profile_id,
                seed=seed,
                terrain=terrain,
                start=Position(*start),
                exit=Position(*end),
                character=CharacterDefinition(specification.agent_id),
                artifacts=artifacts,
                enemies=enemies,
            )
        raise GenerationFailure("LevelGenerator", last_reason)
