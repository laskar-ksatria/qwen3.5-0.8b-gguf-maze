"""Port Python dari backend maze (generator, World, MapMemory, walk(), guide()).

Format pesan disalin dari maze-map-tools.md. Jalankan `python maze_env.py` untuk
memverifikasi 8 langkah contoh di dokumen (harus PASS semua).
"""
import random
from collections import deque

DIRS = {  # urutan label selalu up, down, left, right
    "up": (0, -1),
    "down": (0, 1),
    "left": (-1, 0),
    "right": (1, 0),
}
DIR_NAMES = list(DIRS)
LEVELS = {
    "forest": dict(width=21, height=15, path_range=(45, 90)),
    "cave": dict(width=31, height=21, path_range=(130, 260)),
}
CORRIDOR_MAX_CELLS = 40
STEPS_PER_ROUND = 16
MAX_IDLE_ROUNDS = 3
MAX_MODEL_CALLS = 200
MOVE_MS, BUMP_MS = 300, 380


# ---------------------------------------------------------------- generator
def _bfs_dist(grid, src):
    h, w = len(grid), len(grid[0])
    dist = {src: 0}
    q = deque([src])
    while q:
        x, y = q.popleft()
        for dx, dy in DIRS.values():
            n = (x + dx, y + dy)
            if 0 <= n[0] < w and 0 <= n[1] < h and grid[n[1]][n[0]] == 0 and n not in dist:
                dist[n] = dist[(x, y)] + 1
                q.append(n)
    return dist


def generate_maze_map(level="forest", rng=None):
    """Perfect maze (recursive backtracker). Start di pojok acak, exit = jalan buntu
    yang rute terpendeknya masuk rentang level."""
    rng = rng or random.Random()
    cfg = LEVELS[level]
    w, h = cfg["width"], cfg["height"]
    lo, hi = cfg["path_range"]
    while True:
        grid = [[1] * w for _ in range(h)]
        sx, sy = rng.choice([(1, 1), (w - 2, 1), (1, h - 2), (w - 2, h - 2)])
        grid[sy][sx] = 0
        stack = [(sx, sy)]
        while stack:
            x, y = stack[-1]
            nbrs = []
            for dx, dy in DIRS.values():
                nx, ny = x + 2 * dx, y + 2 * dy
                if 0 < nx < w - 1 and 0 < ny < h - 1 and grid[ny][nx] == 1:
                    nbrs.append((nx, ny, dx, dy))
            if not nbrs:
                stack.pop()
                continue
            nx, ny, dx, dy = rng.choice(nbrs)
            grid[y + dy][x + dx] = 0
            grid[ny][nx] = 0
            stack.append((nx, ny))
        dist = _bfs_dist(grid, (sx, sy))
        dead_ends = []
        for (x, y), d in dist.items():
            if (x, y) == (sx, sy):
                continue
            opens = sum(grid[y + dy][x + dx] == 0 for dx, dy in DIRS.values())
            if opens == 1:
                dead_ends.append(((x, y), d))
        cands = [c for c in dead_ends if lo <= c[1] <= hi]
        if not cands:
            continue
        (ex, ey), d = rng.choice(cands)
        return dict(level=level, width=w, height=h, start=dict(x=sx, y=sy),
                    exit=dict(x=ex, y=ey), shortest_path=d,
                    dead_ends=len(dead_ends), grid=grid)


# ---------------------------------------------------------------- game
class MazeGame:
    """World (wasit) + MapMemory (catatan gladiator) + walk() + guide()."""

    def __init__(self, m):
        self.m = m
        self.grid = m["grid"]
        self.w, self.h = m["width"], m["height"]
        self.pos = (m["start"]["x"], m["start"]["y"])
        self.exit = (m["exit"]["x"], m["exit"]["y"])
        self.memory = [[-1] * self.w for _ in range(self.h)]
        self.visited = set()
        self.exit_known = False
        self.steps = 0
        self.wall_hits = 0
        self.cells_moved = 0
        self.done = False
        self._step_on(self.pos)

    # -- MapMemory
    def _cell(self, p):
        return self.grid[p[1]][p[0]]

    def _sense(self, p):
        for dx, dy in DIRS.values():
            n = (p[0] + dx, p[1] + dy)
            self.memory[n[1]][n[0]] = self._cell(n)
            if n == self.exit:
                self.exit_known = True

    def _step_on(self, p):
        self.visited.add(p)
        self.memory[p[1]][p[0]] = 0
        self._sense(p)

    def _known_open(self, p):
        return 0 <= p[0] < self.w and 0 <= p[1] < self.h and self.memory[p[1]][p[0]] == 0

    def _has_frontier_beyond(self, start, blocked):
        """BFS lewat jalan yang dikenal, tanpa masuk `blocked`. True kalau ketemu
        sel jalan yang belum diinjak atau exit."""
        seen = {start, blocked}
        q = deque([start])
        while q:
            c = q.popleft()
            if c not in self.visited or c == self.exit:
                return True
            for dx, dy in DIRS.values():
                n = (c[0] + dx, c[1] + dy)
                if n not in seen and self._known_open(n):
                    seen.add(n)
                    q.append(n)
        return False

    def labels(self, p=None):
        p = p or self.pos
        out = {}
        for name, (dx, dy) in DIRS.items():
            n = (p[0] + dx, p[1] + dy)
            if n == self.exit and self.exit_known:
                out[name] = "EXIT"
            elif self.memory[n[1]][n[0]] == 1:
                out[name] = "wall"
            elif n not in self.visited:
                out[name] = "open (new)"
            elif self._has_frontier_beyond(n, p):
                out[name] = "open (visited)"
            else:
                out[name] = "explored (nothing left)"
        return out

    def around_text(self):
        return ", ".join(f"{k} {v}" for k, v in self.labels().items())

    def _first_step_to(self, goal_fn):
        """BFS dari posisi sekarang; arah langkah pertama ke sel pertama yang memenuhi goal_fn."""
        start = self.pos
        q = deque()
        seen = {start}
        for name, (dx, dy) in DIRS.items():
            n = (start[0] + dx, start[1] + dy)
            if self._known_open(n):
                seen.add(n)
                q.append((n, name))
        while q:
            c, first = q.popleft()
            if goal_fn(c):
                return first
            for dx, dy in DIRS.values():
                n = (c[0] + dx, c[1] + dy)
                if n not in seen and self._known_open(n):
                    seen.add(n)
                    q.append((n, first))
        return None

    def guide(self):
        """(teks petunjuk, arah) atau (None, None)."""
        if self.exit_known:
            d = self._first_step_to(lambda c: c == self.exit)
            if d:
                return f"The exit is at ({self.exit[0]},{self.exit[1]}). Next: call move_{d}.", d
        if "open (new)" not in self.labels().values():
            d = self._first_step_to(lambda c: c not in self.visited)
            if d:
                return (f"Nothing new here. Next: call move_{d} (toward the nearest unexplored way).", d)
        return None, None

    def _with_guide(self, text):
        g, _ = self.guide()
        return f"{text} {g}" if g else text

    # -- walk()
    def walk(self, direction):
        if self.done:
            return dict(result="stopped", message="The game was stopped.")
        dx, dy = DIRS[direction]
        nxt = (self.pos[0] + dx, self.pos[1] + dy)
        if self._cell(nxt) == 1:
            self.steps += 1
            self.wall_hits += 1
            msg = (f"BUMP! That is a wall. You are still at ({self.pos[0]},{self.pos[1]}). "
                   f"Around you: {self.around_text()}.")
            return dict(result="wall", message=self._with_guide(msg))
        prev, cur, n = self.pos, nxt, 0
        while True:
            n += 1
            self.steps += 1
            self.cells_moved += 1
            self.pos = cur
            if cur == self.exit:
                self.done = True
                return dict(result="exit", message=f"You ESCAPED at ({cur[0]},{cur[1]})!")
            self._step_on(cur)
            if n >= CORRIDOR_MAX_CELLS:
                break
            exits = []
            for ddx, ddy in DIRS.values():
                c = (cur[0] + ddx, cur[1] + ddy)
                if c != prev and self._cell(c) == 0:
                    exits.append(c)
            if len(exits) != 1 or self.exit in exits:
                break  # persimpangan, jalan buntu, atau exit di sebelah
            prev, cur = cur, exits[0]
        msg = (f"Followed the corridor {n} cell(s) to ({self.pos[0]},{self.pos[1]}). "
               f"Around you: {self.around_text()}.")
        return dict(result="moved", message=self._with_guide(msg))

    # -- tampilan
    def ascii_map(self):
        rows = []
        for y in range(self.h):
            r = []
            for x in range(self.w):
                if (x, y) == self.pos:
                    r.append("@")
                elif (x, y) == self.exit and self.exit_known:
                    r.append("E")
                else:
                    r.append({-1: "?", 0: ".", 1: "#"}[self.memory[y][x]])
            rows.append("".join(r))
        return "\n".join(rows)

    def first_prompt(self):
        return (f"The maze is {self.w}x{self.h}. You start at ({self.pos[0]},{self.pos[1]}). "
                f"Around you: {self.around_text()}. Find the exit. Go!")

    def round_prompt(self):
        g, _ = self.guide()
        lines = [
            f"You have not escaped yet. You are at ({self.pos[0]},{self.pos[1]}). Around you: {self.around_text()}.",
            "Your map (@ you, # wall, . path, E exit, ? unknown):",
            self.ascii_map(),
        ]
        if g:
            lines.append(g)
        lines.append("Keep moving.")
        return "\n".join(lines)

    def stats(self):
        total_open = sum(c == 0 for row in self.grid for c in row)
        known_open = sum(self.memory[y][x] == 0 for y in range(self.h) for x in range(self.w)
                         if self.grid[y][x] == 0)
        return dict(steps=self.steps, wall_hits=self.wall_hits,
                    mapped_pct=round(100 * known_open / total_open),
                    game_ms=self.cells_moved * MOVE_MS + self.wall_hits * BUMP_MS,
                    shortest_path=self.m["shortest_path"])


# ---------------------------------------------------------------- verifikasi dokumen
DOC_MAP = dict(level="forest", width=21, height=15, start=dict(x=1, y=13),
               exit=dict(x=19, y=13), shortest_path=54, dead_ends=11, grid=[
    [1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1],
    [1,0,0,0,0,0,0,0,0,0,0,0,0,0,1,0,0,0,0,0,1],
    [1,1,1,0,1,1,1,0,1,1,1,1,1,1,1,0,1,0,1,1,1],
    [1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0,1],
    [1,0,1,1,1,0,1,1,1,0,1,0,1,0,1,1,1,1,1,0,1],
    [1,0,1,0,0,0,1,0,0,0,1,0,0,0,0,0,1,0,0,0,1],
    [1,0,1,1,1,0,1,0,1,1,1,1,1,1,1,0,1,0,1,0,1],
    [1,0,0,0,1,0,1,0,0,0,1,0,0,0,1,0,1,0,1,0,1],
    [1,1,1,0,1,0,1,1,1,0,1,1,1,0,1,1,1,0,1,1,1],
    [1,0,0,0,1,0,0,0,1,0,1,0,1,0,0,0,1,0,0,0,1],
    [1,0,1,0,1,1,1,1,1,0,1,0,1,1,1,0,1,1,1,0,1],
    [1,0,1,0,1,0,0,0,0,0,1,0,0,0,1,0,1,0,0,0,1],
    [1,0,1,1,1,0,1,1,1,1,1,0,1,0,1,0,1,0,1,0,1],
    [1,0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,1],
    [1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1]])

DOC_STEPS = [
    ("up", "Followed the corridor 6 cell(s) to (3,9). Around you: up open (new), down open (new), left open (visited), right wall."),
    ("up", "Followed the corridor 12 cell(s) to (3,1). Around you: up wall, down open (visited), left open (new), right open (new)."),
    ("left", "Followed the corridor 2 cell(s) to (1,1). Around you: up wall, down wall, left wall, right open (visited). Nothing new here. Next: call move_right (toward the nearest unexplored way)."),
    ("right", "Followed the corridor 2 cell(s) to (3,1). Around you: up wall, down open (visited), left explored (nothing left), right open (new)."),
    ("right", "Followed the corridor 4 cell(s) to (7,1). Around you: up wall, down open (new), left open (visited), right open (new)."),
    ("down", "Followed the corridor 6 cell(s) to (5,5). Around you: up open (visited), down open (new), left open (new), right wall."),
    ("down", "Followed the corridor 6 cell(s) to (7,9). Around you: up wall, down wall, left open (visited), right wall. Nothing new here. Next: call move_left (toward the nearest unexplored way)."),
    ("up", "BUMP! That is a wall. You are still at (7,9). Around you: up wall, down wall, left open (visited), right wall. Nothing new here. Next: call move_left (toward the nearest unexplored way)."),
]

DOC_FIRST = "The maze is 21x15. You start at (1,13). Around you: up open (new), down wall, left wall, right open (new). Find the exit. Go!"
DOC_ROUND2 = """You have not escaped yet. You are at (7,9). Around you: up wall, down wall, left open (visited), right wall.
Your map (@ you, # wall, . path, E exit, ? unknown):
?#######?????????????
#........????????????
?##.###.#????????????
#...#...#????????????
#.###.##?????????????
#.#?..#??????????????
#.###.#??????????????
#...#.#??????????????
?##.#.##?????????????
#...#..@#????????????
#.#.?###?????????????
#.#??????????????????
#.#??????????????????
#..??????????????????
?#???????????????????
Nothing new here. Next: call move_left (toward the nearest unexplored way).
Keep moving."""

DOC_MAP_AFTER6 = """?#######?????????????
#........????????????
?##.###.#????????????
#...#...#????????????
#.###.##?????????????
#.#?.@#??????????????
#.##?.???????????????
#...#????????????????
?##.#????????????????
#...#????????????????
#.#.?????????????????
#.#??????????????????
#.#??????????????????
#..??????????????????
?#???????????????????"""


def verify_against_doc(verbose=True):
    g = MazeGame(DOC_MAP)
    ok = g.first_prompt() == DOC_FIRST
    if verbose:
        print("prompt ronde 1:", "PASS" if ok else "FAIL")
    for i, (d, expected) in enumerate(DOC_STEPS, 1):
        got = g.walk(d)["message"]
        good = got == expected
        ok &= good
        if verbose:
            print(f"langkah {i} move_{d}:", "PASS" if good else f"FAIL\n  got: {got}\n  exp: {expected}")
        if i == 6:
            good = g.ascii_map() == DOC_MAP_AFTER6
            ok &= good
            if verbose:
                print("peta ASCII setelah 6 langkah:", "PASS" if good else "FAIL\n" + g.ascii_map())
    good = g.round_prompt() == DOC_ROUND2
    ok &= good
    if verbose:
        print("prompt ronde berikutnya:", "PASS" if good else "FAIL\n" + g.round_prompt())
    s = g.stats()
    good = (s["steps"], s["wall_hits"], s["game_ms"], s["mapped_pct"]) == (39, 1, 11780, 29)
    ok &= good
    if verbose:
        print("stats", s, "PASS" if good else "FAIL (harusnya steps 39, wall_hits 1, game_ms 11780, mapped_pct 29)")
    return ok


if __name__ == "__main__":
    print("SEMUA PASS" if verify_against_doc() else "ADA YANG FAIL")
