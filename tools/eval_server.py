"""Uji llama-server Maze lewat API, memakai simulator yang sama dengan training.

Letakkan di folder yang sama dengan maze_env.py dan maze_data.py (dari notebook training).
Hanya memakai library standar Python, tidak butuh pip install.
Membaca .env di root repo (kalau bisa dibaca) untuk default --base, --model, --api-key, --sample.

  python3 tools/eval_server.py health
  python3 tools/eval_server.py template --sample /opt/maze-model/models/sample_prompt.txt
  python3 tools/eval_server.py eval --games 50
  python3 tools/eval_server.py eval --games 1 --verbose
  python3 tools/eval_server.py --base http://127.0.0.1:4011 template   # instance uji saat update

Exit code: 0 lulus, 1 tidak lulus, 2 server tidak bisa dihubungi atau error HTTP.
"""
import argparse
import concurrent.futures as cf
import json
import os
import random
import re
import statistics as st
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from maze_env import MAX_IDLE_ROUNDS, MAX_MODEL_CALLS, STEPS_PER_ROUND, MazeGame, generate_maze_map
from maze_data import SYSTEM_PROMPT, TOOLS, assistant_msg, play_expert_game, tool_msg

ROOT = Path(__file__).resolve().parent.parent

# Sengaja TIDAK mengirim chat_template_kwargs: backend Rust juga tidak mengirimnya, jadi yang diuji
# adalah flag --chat-template-kwargs di server. Kalau flag itu lupa dipasang, `template` harus gagal.


def load_env(path=ROOT / ".env"):
    """Muat .env tanpa menimpa variabel yang sudah ada. Aturan sama dengan scripts/lib.sh."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return
    except OSError as err:
        print(f"catatan: {path} tidak bisa dibaca ({err.strerror}), memakai default/argumen", file=sys.stderr)
        return
    for line in lines:
        m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line.rstrip("\r"))
        if not m:
            continue
        k, v = m.group(1), m.group(2).rstrip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        os.environ.setdefault(k, v)


def http(url, body=None, api_key=None, timeout=60):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST")
    req.add_header("Content-Type", "application/json")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def to_api(msgs):
    """Pesan format training -> format OpenAI API (id tool call + arguments string)."""
    out, n = [], 0
    for m in msgs:
        if m["role"] == "assistant":
            n += 1
            tc = m["tool_calls"][0]["function"]["name"]
            out.append({"role": "assistant", "content": m.get("content") or "",
                        "tool_calls": [{"id": f"call_{n}", "type": "function",
                                        "function": {"name": tc, "arguments": "{}"}}]})
        elif m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": f"call_{n}", "name": m["name"], "content": m["content"]})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def chat(args, msgs):
    body = {"model": args.model, "messages": to_api(msgs), "tools": TOOLS, "tool_choice": "auto",
            "temperature": 0, "max_tokens": 128, "stream": False}
    t = time.time()
    r = http(f"{args.base}/v1/chat/completions", body, args.api_key, args.timeout)
    ms = (time.time() - t) * 1000
    msg = r["choices"][0]["message"]
    content = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
    calls = msg.get("tool_calls") or []
    d, fallback = None, False
    if calls:
        m = re.fullmatch(r"move_(up|down|left|right)", calls[0]["function"]["name"])
        d = m.group(1) if m else None
    if d is None:
        m = re.search(r"move_(up|down|left|right)", content)
        if m:
            d, fallback = m.group(1), True
    return d, content, fallback, ms, len(calls)


def play(args, maze, tag=None):
    g = MazeGame(maze)
    calls = idle = rnd = fallbacks = multi = 0
    lat = []
    while not g.done and calls < MAX_MODEL_CALLS and idle < MAX_IDLE_ROUNDS:
        msgs = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": g.first_prompt() if rnd == 0 else g.round_prompt()}]
        moved = False
        for _ in range(STEPS_PER_ROUND):
            calls += 1
            d, thought, fb, ms, n = chat(args, msgs)
            lat.append(ms)
            fallbacks += fb
            multi += n > 1
            if tag:
                print(f"  [{tag}] call {calls:3d} {ms:6.0f} ms  {('move_' + d) if d else '(tanpa tool)':12s} {thought!r}",
                      flush=True)
            if d is None:
                break
            res = g.walk(d)
            moved |= res["result"] != "wall"
            msgs += [assistant_msg(d, thought), tool_msg(d, res)]
            if g.done or calls >= MAX_MODEL_CALLS:
                break
        idle = 0 if moved else idle + 1
        rnd += 1
    return dict(g.stats(), reason="exit" if g.done else "limit", calls=calls,
                fallbacks=fallbacks, multi=multi, lat=lat)


def peak_rss_mb(base):
    """Puncak RSS (VmHWM) llama-server yang listen di port `base`.
    None kalau tidak bisa dicek (bukan Linux, atau server di mesin lain)."""
    port = str(urllib.parse.urlsplit(base).port or 80)
    for d in Path("/proc").glob("[0-9]*"):
        try:
            if (d / "comm").read_text().strip() != "llama-server":
                continue
            argv = [a.decode() for a in (d / "cmdline").read_bytes().split(b"\0")]
            p = next((argv[k + 1] for k in range(len(argv) - 1) if argv[k] == "--port"), "8080")
            if p != port:
                continue
            for line in (d / "status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) / 1024
        except (OSError, ValueError):
            continue
    return None


def report(checks):
    for name, ok in checks:
        print(f"  [{'OK' if ok else 'X '}] {name}")
    fails = sum(not ok for _, ok in checks)
    print("LULUS" if not fails else f"GAGAL ({fails} syarat tidak terpenuhi)")
    sys.exit(1 if fails else 0)


def cmd_health(args):
    h = http(f"{args.base}/health", api_key=args.api_key)
    p = http(f"{args.base}/props", api_key=args.api_key)
    models = http(f"{args.base}/v1/models", api_key=args.api_key)
    alias = (models.get("data") or [{}])[0].get("id")
    slots = p.get("total_slots")
    want_slots = int(os.environ.get("LLAMA_PARALLEL") or 2)
    print("health:", h)
    print("model :", alias)
    print("n_ctx :", p.get("default_generation_settings", {}).get("n_ctx", p.get("n_ctx")), "| slots:", slots)
    print("build :", p.get("build_info"))
    report([(f"status {h.get('status')!r} == 'ok'", h.get("status") == "ok"),
            (f"alias {alias!r} == {args.model!r} (LLAMA_ALIAS)", alias == args.model),
            (f"slots {slots} == {want_slots} (LLAMA_PARALLEL)", slots == want_slots)])


def cmd_template(args):
    # Bangun ulang contoh raw[5] dari notebook (SEED 42, game Forest pertama).
    random.seed(42)
    m = generate_maze_map("forest", random.Random(42 * 100000))
    samples, _ = play_expert_game(m, "away", 0.05, True)
    prompt_msgs, target, kind = samples[5]
    body = {"messages": to_api(prompt_msgs), "tools": TOOLS}
    got = http(f"{args.base}/apply-template", body, args.api_key, args.timeout)["prompt"]
    want = open(args.sample, encoding="utf-8").read()
    # Prompt server harus berhenti TEPAT sebelum jawaban yang dilatih. Cek awalan saja tidak cukup:
    # tanpa enable_thinking=false server membuka "<think>\n", yang juga awalan dari "<think>\n\n</think>\n\n".
    answer = target.get("content") or "<tool_call>"
    if want.startswith(got) and want[len(got):].startswith(answer):
        print(f"COCOK: prompt server ({len(got)} karakter) sama persis dengan awal {args.sample}.")
        print("Sisa sample_prompt.txt (jawaban yang dilatih):", repr(want[len(got):][:200]))
        return
    if want.startswith(got):
        print(f"BERBEDA: prompt server berhenti di karakter ke-{len(got)}, sebelum jawaban yang dilatih.")
        print("akhir prompt server :", repr(got[-80:]))
        end = want.find(answer, len(got))
        print("sisa sebelum jawaban:", repr(want[len(got):end if end >= 0 else len(got) + 80]))
        sys.exit(1)
    i = next((k for k in range(min(len(got), len(want))) if got[k] != want[k]), min(len(got), len(want)))
    print(f"BERBEDA mulai karakter ke-{i}.")
    print("server :", repr(got[max(0, i - 80):i + 120]))
    print("latih  :", repr(want[max(0, i - 80):i + 120]))
    sys.exit(1)


def cmd_eval(args):
    def run(i):
        maze = generate_maze_map(args.level, random.Random(999_000 + i))  # seed sama dengan evaluasi notebook
        if args.verbose:
            print(f"game {i}: start {maze['start']} exit {maze['exit']} terpendek {maze['shortest_path']}", flush=True)
        return play(args, maze, f"g{i}" if args.verbose else None)

    t0 = time.time()
    rs = []
    ex = cf.ThreadPoolExecutor(max(1, args.parallel))
    try:
        for i, r in enumerate(ex.map(run, range(args.games))):  # urutan hasil tetap
            rs.append(r)
            print(f"game {i:3d}: {r['reason']:5s} steps/terpendek {r['steps'] / r['shortest_path']:.2f} "
                  f"wall {r['wall_hits']} calls {r['calls']} fallback {r['fallbacks']}", flush=True)
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    elapsed = time.time() - t0
    rss = peak_rss_mb(args.base)

    guru = [play_expert_game(generate_maze_map(args.level, random.Random(999_000 + i)), "away", 0)[1]
            for i in range(args.games)]
    guru_ratio = st.mean(g["steps"] / g["shortest_path"] for g in guru)
    ratio = st.mean(r["steps"] / r["shortest_path"] for r in rs)
    wall = st.mean(r["wall_hits"] for r in rs)
    fb, multi = sum(r["fallbacks"] for r in rs), sum(r["multi"] for r in rs)
    esc = sum(r["reason"] == "exit" for r in rs)
    lat = sorted(x for r in rs for x in r["lat"])
    print("-" * 70)
    print(f"GURU   : steps/terpendek {guru_ratio:.2f}")
    print(f"MODEL  : keluar {esc}/{len(rs)} | steps/terpendek {ratio:.2f} | wall_hits rata2 {wall:.2f}"
          f" | panggilan rata2 {st.mean(r['calls'] for r in rs):.1f}")
    print(f"FORMAT : fallback teks {fb} | tool call ganda {multi}")
    if lat:
        print(f"LATENSI: rata2 {st.mean(lat):.0f} ms | p50 {lat[len(lat) // 2]:.0f} ms"
              f" | p95 {lat[int(len(lat) * .95)]:.0f} ms | {args.parallel} game paralel"
              f" | total {elapsed / 60:.1f} menit, {len(lat) / elapsed:.2f} panggilan/detik")
    print(f"RAM    : puncak {rss:.0f} MB" if rss is not None else
          "RAM    : tidak bisa dicek otomatis, cek manual: ps -o rss= -C llama-server")
    print("-" * 70)
    checks = [(f"keluar {esc}/{len(rs)}", esc == len(rs)),
              (f"wall_hits rata2 {wall:.2f} <= 0.1", wall <= 0.1),
              (f"fallback teks {fb} == 0", fb == 0),
              (f"tool call ganda {multi} == 0", multi == 0),
              (f"steps/terpendek {ratio:.2f} <= GURU {guru_ratio:.2f} + 0.2", ratio <= guru_ratio + 0.2)]
    if rss is not None:
        checks.append((f"RAM puncak {rss:.0f} MB < {args.max_rss_mb:.0f} MB", rss < args.max_rss_mb))
    report(checks)


if __name__ == "__main__":
    load_env()
    env = os.environ.get
    host = env("LLAMA_HOST") or "127.0.0.1"
    host = f"[{host}]" if ":" in host else host
    ap = argparse.ArgumentParser(description="Cek health, format prompt, dan evaluasi llama-server Maze.")
    ap.add_argument("--base", default=f"http://{host}:{env('LLAMA_PORT') or 4010}")
    ap.add_argument("--model", default=env("LLAMA_ALIAS") or "maze-qwen3.5-0.8b")
    ap.add_argument("--api-key", default=env("LLAMA_API_KEY") or None,
                    help="default: LLAMA_API_KEY dari env/.env (lebih aman, argumen terlihat di ps)")
    ap.add_argument("--timeout", type=float, default=120, help="detik per request")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health")
    t = sub.add_parser("template")
    t.add_argument("--sample", default=os.path.join(env("MODEL_DIR") or ".", "sample_prompt.txt"))
    e = sub.add_parser("eval")
    e.add_argument("--games", type=int, default=50)
    e.add_argument("--level", default="forest")
    e.add_argument("--parallel", type=int, default=1, help="jumlah game bersamaan (maks. LLAMA_PARALLEL)")
    e.add_argument("--max-rss-mb", type=float, default=1300, help="batas RAM llama-server (Q8_0: 1300)")
    e.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    try:
        {"health": cmd_health, "template": cmd_template, "eval": cmd_eval}[a.cmd](a)
    except urllib.error.HTTPError as err:
        hint = {401: " (butuh API key: isi LLAMA_API_KEY)",
                503: " (model masih dimuat, coba lagi sebentar)"}.get(err.code, "")
        print(f"{a.base} menjawab HTTP {err.code}{hint}: {err.read()[:300].decode(errors='replace')}")
        sys.exit(2)
    except urllib.error.URLError as err:
        print(f"Tidak bisa menghubungi {a.base}: {err.reason}")
        sys.exit(2)
    except TimeoutError:
        print(f"Timeout setelah {a.timeout:.0f} detik menunggu {a.base} (naikkan --timeout)")
        sys.exit(2)
