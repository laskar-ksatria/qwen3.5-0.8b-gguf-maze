"""Expert policy (guru) + pembuat data latih dalam format chat tool-calling."""
import json
import random

from maze_env import (DIRS, DIR_NAMES, MAX_IDLE_ROUNDS, MAX_MODEL_CALLS, STEPS_PER_ROUND,
                      MazeGame, generate_maze_map)

TOOL_DESC = "Move {d} ({axis}) and follow the corridor until the next junction, dead end or the exit."
TOOLS = [
    {"type": "function", "function": {
        "name": f"move_{d}",
        "description": TOOL_DESC.format(d=d, axis=ax),
        "parameters": {"type": "object", "properties": {}, "required": []}}}
    for d, ax in [("up", "y - 1"), ("down", "y + 1"), ("left", "x - 1"), ("right", "x + 1")]
]

# GANTI dengan isi persis src/maze/instructions.ts supaya latihan = produksi.
SYSTEM_PROMPT = """You are a gladiator trapped in a dark maze. You cannot see the map; you only feel the 4 cells around you.
Rules:
- Call exactly ONE move tool per turn. You may write one short sentence with your plan before the call.
- If a direction says EXIT, move there.
- Prefer "open (new)" paths. Never go into "explored (nothing left)".
- If you are told "Next: call move_...", call exactly that tool.
- Do not walk into walls. Never give up. Always make a real tool call, never write the call as text."""


# ---------------------------------------------------------------- guru
def _away_score(game, d):
    """Exit selalu jauh dari start, jadi utamakan arah yang menjauhi pojok start."""
    sx, sy = game.m["start"]["x"], game.m["start"]["y"]
    tx = 1 if sx < game.w // 2 else -1  # arah menuju sisi seberang
    ty = 1 if sy < game.h // 2 else -1
    dx, dy = DIRS[d]
    return dx * tx + dy * ty


def expert_action(game, strategy="away"):
    """Kembalikan (arah, jenis_keputusan)."""
    lab = game.labels()
    for d, v in lab.items():
        if v == "EXIT":
            return d, "exit"
    _, gd = game.guide()
    if gd:
        return gd, "guide"
    new = [d for d, v in lab.items() if v == "open (new)"]
    if len(new) == 1:
        return new[0], "single_new"
    if strategy == "random":
        return random.choice(new), "choice"
    if strategy == "order":
        return new[0], "choice"
    # 'away': skor tertinggi, seri -> urutan up/down/left/right (deterministik)
    best = max(new, key=lambda d: (_away_score(game, d), -DIR_NAMES.index(d)))
    return best, "choice"


def noisy_action(game):
    """Kesalahan yang sering dibuat model kecil, untuk melatih pemulihan."""
    lab = game.labels()
    bad = [d for d, v in lab.items() if v in ("wall", "explored (nothing left)")]
    if not bad:
        bad = [d for d, v in lab.items() if v == "open (visited)"]
    return random.choice(bad) if bad else None


THOUGHTS = {
    "exit": ["The exit is right there, going {d}!", "I see the light! Moving {d}."],
    "guide_exit": ["I know where the exit is, heading {d}.", "Following my map to the exit, {d}."],
    "guide_back": ["Nothing new here, heading back {d}.", "Dead end. Going {d} toward unexplored paths."],
    "single_new": ["There is a new path {d}, let's go.", "Exploring the new way {d}."],
    "choice": ["Several new paths; I pick {d}.", "Trying the new path {d}."],
}


def thought_for(game, d, kind):
    if kind == "guide":
        kind = "guide_exit" if game.exit_known else "guide_back"
    return random.choice(THOUGHTS[kind]).format(d=d)


# ---------------------------------------------------------------- pesan chat
def tool_result_content(res):
    # Samakan dengan yang benar-benar diterima model di backend (biasanya JSON {result, message}).
    return json.dumps({"result": res["result"], "message": res["message"]}, ensure_ascii=False)


def assistant_msg(d, thought):
    return {"role": "assistant", "content": thought or "",
            "tool_calls": [{"type": "function", "function": {"name": f"move_{d}", "arguments": {}}}]}


def tool_msg(d, res):
    return {"role": "tool", "name": f"move_{d}", "content": tool_result_content(res)}


# ---------------------------------------------------------------- satu game penuh
def play_expert_game(maze, strategy="away", noise=0.05, use_thought=True, system_prompt=SYSTEM_PROMPT):
    """Mainkan satu game dengan guru, dibagi ronde seperti backend.
    Return (samples, stats). Setiap sample = (messages_prompt, assistant_target, kind)."""
    game = MazeGame(maze)
    samples = []
    calls = 0
    round_idx = 0
    while not game.done and calls < MAX_MODEL_CALLS:
        user = game.first_prompt() if round_idx == 0 else game.round_prompt()
        msgs = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user}]
        after_noise = False
        for _ in range(STEPS_PER_ROUND):
            calls += 1
            d, kind = expert_action(game, strategy)
            target = assistant_msg(d, thought_for(game, d, kind) if use_thought else "")
            # noise hanya masuk riwayat (bukan target), supaya model belajar memulihkan diri
            if noise and kind != "exit" and random.random() < noise:
                bd = noisy_action(game)
                if bd:
                    res = game.walk(bd)
                    msgs += [assistant_msg(bd, ""), tool_msg(bd, res)]
                    after_noise = True
                    continue
            samples.append((list(msgs), target, kind + ("+recover" if after_noise else "")))
            after_noise = False
            res = game.walk(d)
            msgs += [target, tool_msg(d, res)]
            if game.done:
                break
        round_idx += 1
    return samples, dict(game.stats(), escaped=game.done, calls=calls)


if __name__ == "__main__":
    import statistics as st
    random.seed(0)
    for level in ("forest", "cave"):
        for strat in ("random", "order", "away"):
            ratios, calls, esc = [], [], 0
            for i in range(300):
                m = generate_maze_map(level, random.Random(i))
                _, s = play_expert_game(m, strat, noise=0)
                esc += s["escaped"]
                ratios.append(s["steps"] / s["shortest_path"])
                calls.append(s["calls"])
            print(f"{level:6s} {strat:6s} keluar {esc}/300  steps/terpendek {st.mean(ratios):.2f}  "
                  f"panggilan model rata2 {st.mean(calls):.1f} (maks {max(calls)})")
