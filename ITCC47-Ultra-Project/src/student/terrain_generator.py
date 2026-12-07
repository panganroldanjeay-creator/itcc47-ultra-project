"""Deterministic terrain generation for the documented public topology family."""
import random
from src.api import Terrain, TerrainTopology, GenerationFailure


class TerrainGenerator:
    def __init__(self) -> None:
        pass

    @staticmethod
    def _neighbors(cell, rows, columns):
        r, c = cell
        return [(r + dr, c + dc) for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1))
                if 0 <= r + dr < rows and 0 <= c + dc < columns]

    def generate_terrain(self, specification, seed: int) -> Terrain:
        if type(seed) is not int or seed < 0:
            raise GenerationFailure("TerrainGenerator", "seed must be a nonnegative integer")
        rng = random.Random(seed)
        h, w = specification.rows, specification.columns
        low, high = specification.min_open_tiles, specification.max_open_tiles
        topology = specification.topology

        for attempt in range(specification.max_attempts):
            target = rng.randint(low, high)
            if topology is TerrainTopology.STRAIGHT_PATH:
                target = min(target, max(h, w))
                if target < 2:
                    continue
                horizontal = (w >= h and (h == 1 or rng.random() < 0.5)) or h == 1
                if horizontal:
                    row = rng.randrange(h)
                    start = rng.randrange(w - target + 1)
                    cells = {(row, c) for c in range(start, start + target)}
                else:
                    col = rng.randrange(w)
                    start = rng.randrange(h - target + 1)
                    cells = {(r, col) for r in range(start, start + target)}
            elif topology is TerrainTopology.BENT_PATH:
                if h < 2 or w < 2 or target < 3:
                    continue
                # Start with a two-segment L, then extend its free endpoint
                # without revisiting cells or creating side-adjacencies.
                cells = {(0, 0), (0, 1), (1, 1)}
                if target < 3:
                    continue
                endpoint = (1, 1)
                for _ in range(target - 3):
                    candidates = []
                    for nxt in self._neighbors(endpoint, h, w):
                        if nxt in cells:
                            continue
                        adjacent = sum(n in cells for n in self._neighbors(nxt, h, w))
                        if adjacent == 1:
                            candidates.append(nxt)
                    if not candidates:
                        break
                    endpoint = rng.choice(candidates)
                    cells.add(endpoint)
                if len(cells) != target:
                    continue
            elif topology is TerrainTopology.BRANCHING_TREE:
                if h < 2 or w < 2 or target < 4:
                    continue
                # A T-shaped seed guarantees one branch. Grow by attaching
                # one new cell to exactly one existing cell (an induced tree).
                cells = {(1, 1), (0, 1), (2, 1), (1, 0)}
                if h < 3:
                    cells = {(0, 1), (1, 1), (1, 0), (1, 2)}
                if any(not (0 <= r < h and 0 <= c < w) for r, c in cells):
                    continue
                while len(cells) < target:
                    candidates = []
                    for r in range(h):
                        for c in range(w):
                            cell = (r, c)
                            if cell in cells:
                                continue
                            if sum(n in cells for n in self._neighbors(cell, h, w)) == 1:
                                candidates.append(cell)
                    if not candidates:
                        break
                    cells.add(rng.choice(candidates))
                if len(cells) != target:
                    continue
            else:
                if target == 0:
                    return Terrain(tuple("#" * w for _ in range(h)))
                # Connected randomized growth. The fixed first tile and seeded
                # frontier make the same request reproducible.
                start = (rng.randrange(h), rng.randrange(w))
                cells = {start}
                while len(cells) < target:
                    frontier = {n for cell in cells for n in self._neighbors(cell, h, w)} - cells
                    if not frontier:
                        break
                    cells.add(rng.choice(sorted(frontier)))
                if len(cells) != target:
                    continue

            grid = [["#" for _ in range(w)] for _ in range(h)]
            for r, c in cells:
                grid[r][c] = "."
            candidate = Terrain(tuple("".join(row) for row in grid))
            # Validate through the public constraints without depending on host internals.
            if self._valid(candidate, specification):
                return candidate
        raise GenerationFailure("TerrainGenerator", "no valid terrain found within max_attempts")

    def _valid(self, terrain, spec):
        cells = {(r, c) for r, row in enumerate(terrain.terrain_rows)
                 for c, value in enumerate(row) if value == "."}
        if not spec.min_open_tiles <= len(cells) <= spec.max_open_tiles:
            return False
        if not cells:
            return spec.topology is TerrainTopology.GENERAL
        seen = {next(iter(cells))}
        stack = list(seen)
        while stack:
            r, c = stack.pop()
            for nxt in self._neighbors((r, c), terrain.rows, terrain.columns):
                if nxt in cells and nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        if len(seen) != len(cells):
            return False
        degree = {p: sum(n in cells for n in self._neighbors(p, terrain.rows, terrain.columns)) for p in cells}
        if spec.topology in (TerrainTopology.STRAIGHT_PATH, TerrainTopology.BENT_PATH):
            path = len(cells) >= 2 and sum(d == 1 for d in degree.values()) == 2 and all(d in (1, 2) for d in degree.values())
            axis = len({r for r, c in cells}) == 1 or len({c for r, c in cells}) == 1
            return path and (axis if spec.topology is TerrainTopology.STRAIGHT_PATH else not axis)
        if spec.topology is TerrainTopology.BRANCHING_TREE:
            return sum(degree.values()) // 2 == len(cells) - 1 and any(d >= 3 for d in degree.values())
        return True
