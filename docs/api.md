# API Model Maze (llama-server)

> API yang dipakai backend Rust untuk meminta satu keputusan gerak gladiator.
> Semua contoh respons di dokumen ini diambil dari server sungguhan: llama.cpp `v1.1.0`, model `laskar-ks/maze-qwen3.5-0.8b@ab1bc2e` (Q8_0), dijalankan dengan `scripts/start.sh`. Diuji 2 Desember 2026.

| | |
|---|---|
| Base URL | `http://127.0.0.1:4010` (hanya dari VPS itu sendiri) |
| Base URL untuk backend | `LLM_BASE_URL=http://127.0.0.1:4010/v1` |
| Format | JSON, `Content-Type: application/json` |
| Nama model | `maze-qwen3.5-0.8b` (`LLAMA_ALIAS`) |
| Slot paralel | 2 (`LLAMA_PARALLEL`), 4096 token konteks per slot |
| State | **Stateless.** Server tidak menyimpan percakapan; setiap request membawa seluruh riwayat ronde |
| Streaming | Tidak dipakai (`stream: false`) |

## Daftar endpoint

| Method | Path | Dipakai untuk | Butuh API key* |
|---|---|---|---|
| `GET` | [`/health`](#get-health) | Cek model siap | Tidak |
| `GET` | [`/v1/models`](#get-v1models) | Nama model yang dilayani | Ya |
| `GET` | [`/props`](#get-props) | Konfigurasi server: slot, konteks, template, versi | Ya |
| `GET` | [`/slots`](#get-slots) | Status tiap slot | Ya |
| `POST` | [`/v1/chat/completions`](#post-v1chatcompletions) | **Satu keputusan gerak** | Ya |
| `POST` | [`/apply-template`](#post-apply-template) | Melihat prompt hasil render (cek format) | Ya |
| `GET` | [`/metrics`](#get-metrics) | Metrik Prometheus (hanya dengan `--metrics`) | Ya |

\* Hanya berlaku kalau `LLAMA_API_KEY` diisi (lihat [Autentikasi](#autentikasi)). Default-nya kosong, jadi tidak ada endpoint yang butuh key.

---

## Autentikasi

Default: **tanpa autentikasi.** Server hanya listen di `127.0.0.1`, jadi tidak bisa diakses dari luar VPS.

Kalau `LLAMA_API_KEY` diisi di `.env`, setiap endpoint kecuali `/health` wajib mengirim:

```
Authorization: Bearer <LLAMA_API_KEY>
```

Tanpa key atau dengan key yang salah, server menjawab:

```json
HTTP 401
{"error": {"message": "Invalid API Key", "type": "authentication_error", "code": 401}}
```

> **Penting:** backend Rust saat ini **tidak** mengirim header `Authorization` ke model (tidak ada variabel `LLM_API_KEY`). Biarkan `LLAMA_API_KEY` kosong sampai backend mendukungnya.

---

## `GET /health`

Cek apakah model sudah termuat. Backend memanggilnya setiap 10 detik, dan URL-nya diturunkan dari `LLM_BASE_URL` (`…/v1` → `…/health`). Endpoint ini tidak pernah butuh API key.

| Status | Body | Arti |
|---|---|---|
| `200` | `{"status":"ok"}` | Siap menerima request |
| `503` | `{"error":{"message":"Loading model","type":"unavailable_error","code":503}}` | Model sedang dimuat (±2–5 detik setelah start) |
| koneksi ditolak | – | Service mati atau sedang restart |

```bash
curl -s http://127.0.0.1:4010/health
```

## `GET /v1/models`

Daftar model, format OpenAI. Yang penting hanya `data[0].id`, yang harus sama dengan `LLM_MODEL` di backend. Field `models` (format Ollama) dan `meta` adalah tambahan llama.cpp.

```json
{
  "object": "list",
  "data": [
    {
      "id": "maze-qwen3.5-0.8b",
      "aliases": ["maze-qwen3.5-0.8b"],
      "object": "model",
      "owned_by": "llamacpp",
      "created": 1796145681,
      "meta": {
        "n_vocab": 248320, "n_ctx": 4096, "n_ctx_train": 262144,
        "n_embd": 1024, "n_params": 752393024, "size": 800881920, "ftype": "Q8_0"
      }
    }
  ],
  "models": [ { "name": "maze-qwen3.5-0.8b", "model": "maze-qwen3.5-0.8b", "…": "…" } ]
}
```

## `GET /props`

Konfigurasi server. Field yang berguna:

| Field | Contoh | Arti |
|---|---|---|
| `model_alias` | `"maze-qwen3.5-0.8b"` | Nama model (`--alias`) |
| `total_slots` | `2` | Jumlah slot paralel (`-np`). Harus sama dengan `LLM_MAX_CONCURRENCY` |
| `default_generation_settings.n_ctx` | `4096` | Konteks **per slot** (`LLAMA_CTX / LLAMA_PARALLEL`) |
| `build_info` | `"b1-1715275"` | Commit llama.cpp |
| `chat_template` | `"{%- set image_count …"` | Template Jinja yang tertanam di GGUF (±7,7 KB) |
| `is_sleeping` | `false` | Server sedang tidur (tidak dipakai di setup ini) |

Field lain (`ui`, `endpoint_*`, `modalities`, `bos_token`, `eos_token`, …) tidak dipakai backend.

## `GET /slots`

Status tiap slot. Di `v1.1.0` isinya ringkas:

```json
[
  {"id": 0, "is_processing": false, "n_ctx": 4096, "speculative": false},
  {"id": 1, "is_processing": false, "n_ctx": 4096, "speculative": false}
]
```

`is_processing: true` berarti slot sedang mengerjakan request.

---

## `POST /v1/chat/completions`

Satu panggilan = satu keputusan gerak. Format OpenAI Chat Completions dengan tool calling.

### Request

```json
{
  "model": "maze-qwen3.5-0.8b",
  "messages": [ … ],
  "tools": [ … 4 tool move_* … ],
  "tool_choice": "auto",
  "temperature": 0,
  "max_tokens": 128,
  "stream": false
}
```

| Field | Nilai | Wajib | Catatan |
|---|---|---|---|
| `model` | `"maze-qwen3.5-0.8b"` | disarankan | **Tidak divalidasi.** Nama lain pun tetap dijawab oleh model yang sama. Kirim nilai yang benar supaya log konsisten |
| `messages` | lihat [Pesan](#pesan) | **ya** | Tanpa field ini: `400 'messages' is required` |
| `tools` | 4 definisi `move_*`, lihat [Tools](#tools) | **ya** | Harus sama persis dengan saat training (`prompts/tools.json` di backend) |
| `tool_choice` | `"auto"` | ya | Sama dengan evaluasi |
| `temperature` | `0` | ya | Greedy, jadi hasilnya deterministik |
| `max_tokens` | `128` | ya | Jawaban normal ±20–25 token. Kalau terlalu kecil, tool call terpotong (lihat [`finish_reason`](#finish_reason)) |
| `stream` | `false` | ya | |
| `chat_template_kwargs` | **jangan dikirim** | – | Sudah diatur di server (`enable_thinking: false`). Nilai di request **menimpa** setelan server: `{"enable_thinking": true}` membuat model masuk mode thinking dan tool call-nya rusak |

Contoh request lengkap untuk giliran pertama: [`examples/chat-request.json`](examples/chat-request.json).

```bash
curl -s http://127.0.0.1:4010/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d @docs/examples/chat-request.json
```

### Pesan

Satu **ronde** dimulai dengan dua pesan baru (`system` + `user`). Dalam satu ronde, setiap gerak menambah dua pesan (`assistant` + `tool`). Ronde berikutnya dimulai lagi dari `system` + `user` dengan ringkasan peta. Server tidak tahu apa-apa soal ronde; backend yang menyusun riwayatnya.

| `role` | Isi | Sumber |
|---|---|---|
| `system` | System prompt training, persis | `prompts/system.txt` di backend = `SYSTEM_PROMPT` di `tools/maze_data.py` |
| `user` | Prompt awal ronde | `MazeGame.first_prompt()` (ronde 1) atau `round_prompt()` (ronde berikutnya) |
| `assistant` | Jawaban model sebelumnya, **disalin apa adanya**: `content` + `tool_calls` | Respons giliran sebelumnya |
| `tool` | Hasil gerak: `tool_call_id`, `name`, `content` (string JSON) | `walk()` di backend |

System prompt:

```
You are a gladiator trapped in a dark maze. You cannot see the map; you only feel the 4 cells around you.
Rules:
- Call exactly ONE move tool per turn. You may write one short sentence with your plan before the call.
- If a direction says EXIT, move there.
- Prefer "open (new)" paths. Never go into "explored (nothing left)".
- If you are told "Next: call move_...", call exactly that tool.
- Do not walk into walls. Never give up. Always make a real tool call, never write the call as text.
```

Prompt `user` ronde 1:

```
The maze is 21x15. You start at (1,13). Around you: up wall, down wall, left wall, right open (new). Find the exit. Go!
```

Prompt `user` ronde berikutnya (berisi peta yang sudah diketahui):

```
You have not escaped yet. You are at (7,9). Around you: up wall, down wall, left open (visited), right wall.
Your map (@ you, # wall, . path, E exit, ? unknown):
?#######?????????????
#........????????????
…
?#???????????????????
Nothing new here. Next: call move_left (toward the nearest unexplored way).
Keep moving.
```

Label arah yang mungkin muncul: `wall`, `open (new)`, `open (visited)`, `explored (nothing left)`, `EXIT`.

Pesan `tool`, dengan `content` berupa **string** JSON:

```json
{
  "role": "tool",
  "tool_call_id": "fP8oeN6jSsUzZNbYXy9B1dRpA52Zvau2",
  "name": "move_right",
  "content": "{\"result\": \"moved\", \"message\": \"Followed the corridor 14 cell(s) to (7,13). Around you: up explored (nothing left), down wall, left open (new), right open (new).\"}"
}
```

| `result` | Arti |
|---|---|
| `moved` | Berhasil jalan; `message` berisi posisi baru, sekitar, dan kadang petunjuk `Next: call move_…` |
| `wall` | Menabrak dinding (`BUMP! …`), posisi tidak berubah |
| `exit` | Keluar dari maze. Game selesai, tidak ada panggilan model lagi |
| `stopped` | Game sudah dihentikan |

Format `content` (`json.dumps` dengan spasi setelah `:` dan `,`) harus sama dengan saat training. Acuannya `tool_result_content()` di `tools/maze_data.py`.

### Tools

Empat tool tanpa parameter. Definisinya harus sama persis dengan saat training:

```json
[
  {"type": "function", "function": {"name": "move_up",    "description": "Move up (y - 1) and follow the corridor until the next junction, dead end or the exit.",    "parameters": {"type": "object", "properties": {}, "required": []}}},
  {"type": "function", "function": {"name": "move_down",  "description": "Move down (y + 1) and follow the corridor until the next junction, dead end or the exit.",  "parameters": {"type": "object", "properties": {}, "required": []}}},
  {"type": "function", "function": {"name": "move_left",  "description": "Move left (x - 1) and follow the corridor until the next junction, dead end or the exit.",  "parameters": {"type": "object", "properties": {}, "required": []}}},
  {"type": "function", "function": {"name": "move_right", "description": "Move right (x + 1) and follow the corridor until the next junction, dead end or the exit.", "parameters": {"type": "object", "properties": {}, "required": []}}}
]
```

### Respons

Giliran pertama (request [`examples/chat-request.json`](examples/chat-request.json)), dengan sebagian field `timings` tidak ditampilkan:

```json
{
  "id": "chatcmpl-c75CUVXMQfcNQEVYU1QIZmcenKsjWX1D",
  "object": "chat.completion",
  "created": 1796145682,
  "model": "maze-qwen3.5-0.8b",
  "system_fingerprint": "b1-1715275",
  "choices": [
    {
      "index": 0,
      "finish_reason": "tool_calls",
      "message": {
        "role": "assistant",
        "content": "Exploring the new way right.",
        "tool_calls": [
          {
            "id": "fP8oeN6jSsUzZNbYXy9B1dRpA52Zvau2",
            "type": "function",
            "function": {"name": "move_right", "arguments": "{}"}
          }
        ]
      }
    }
  ],
  "usage": {
    "prompt_tokens": 632,
    "completion_tokens": 23,
    "total_tokens": 655,
    "prompt_tokens_details": {"cached_tokens": 0}
  },
  "timings": {
    "cache_n": 0,
    "prompt_n": 632,
    "prompt_ms": 747.981,
    "predicted_n": 23,
    "predicted_ms": 257.834,
    "prompt_per_second": 844.94,
    "predicted_per_second": 85.33
  }
}
```

| Field | Arti |
|---|---|
| `choices[0].message.content` | Satu kalimat rencana dari model (boleh string kosong). Simpan apa adanya ke riwayat |
| `choices[0].message.tool_calls[0].function.name` | **Keputusan:** `move_up` / `move_down` / `move_left` / `move_right` |
| `choices[0].message.tool_calls[0].function.arguments` | Selalu string `"{}"` |
| `choices[0].message.tool_calls[0].id` | ID acak per respons. Salin ke pesan `assistant` dan ke `tool_call_id` pesan `tool` berikutnya |
| `choices[0].finish_reason` | Lihat tabel di bawah |
| `usage.prompt_tokens_details.cached_tokens` | Token prompt yang dipakai ulang dari cache slot |
| `timings` | Tambahan llama.cpp: jumlah dan waktu token prompt (`prompt_*`) dan token jawaban (`predicted_*`). Berguna untuk monitoring |

#### `finish_reason`

| Nilai | Kapan | Yang harus dilakukan backend |
|---|---|---|
| `tool_calls` | Normal. Ada tepat satu `tool_calls` | Jalankan gerak `tool_calls[0]` |
| `stop` | Model menjawab teks tanpa tool call | Tidak ada gerak yang valid. `eval_server.py` mencoba mencari `move_(up\|down\|left\|right)` di `content` (dihitung sebagai *fallback teks*). Di evaluasi 50 game: 0 kali |
| `length` | `max_tokens` habis sebelum tool call selesai. Hasil `max_tokens: 4`: `content: "Trying the new path"` tanpa `tool_calls` | Tidak ada gerak. Dengan `max_tokens: 128` tidak pernah terjadi |

Aturan baca yang dipakai `eval_server.py` (dan disarankan untuk backend):

1. Ambil `choices[0].message`.
2. Kalau `tool_calls` ada dan `tool_calls[0].function.name` cocok `^move_(up|down|left|right)$`, itulah keputusannya. Kalau ada lebih dari satu tool call, pakai yang pertama (di evaluasi: 0 kali).
3. Kalau tidak, tidak ada keputusan yang valid; fallback mengikuti aturan backend.
4. Field `reasoning_content` atau teks `<think>` hanya muncul kalau mode thinking aktif. Itu tanda konfigurasi salah: cek `chat_template_kwargs`.

### Giliran berikutnya dalam satu ronde

Tambahkan jawaban model dan hasil gerak ke `messages`, lalu kirim ulang seluruhnya:

```json
"messages": [
  {"role": "system", "content": "You are a gladiator trapped in a dark maze. …"},
  {"role": "user", "content": "The maze is 21x15. You start at (1,13). Around you: up wall, down wall, left wall, right open (new). Find the exit. Go!"},
  {"role": "assistant", "content": "Exploring the new way right.",
   "tool_calls": [{"id": "fP8oeN6jSsUzZNbYXy9B1dRpA52Zvau2", "type": "function",
                   "function": {"name": "move_right", "arguments": "{}"}}]},
  {"role": "tool", "tool_call_id": "fP8oeN6jSsUzZNbYXy9B1dRpA52Zvau2", "name": "move_right",
   "content": "{\"result\": \"moved\", \"message\": \"Followed the corridor 14 cell(s) to (7,13). Around you: up explored (nothing left), down wall, left open (new), right open (new).\"}"}
]
```

Respons: `"content": "Trying the new path right."`, `move_right`, `finish_reason: "tool_calls"`, dengan:

```json
"usage":   {"prompt_tokens": 722, "completion_tokens": 22, "prompt_tokens_details": {"cached_tokens": 654}},
"timings": {"cache_n": 654, "prompt_n": 68, "prompt_ms": 96.8, "predicted_ms": 243.9}
```

Hanya 68 token baru yang diproses, karena 654 token awal (system + tools + riwayat) dipakai ulang dari cache slot. Waktunya 342 ms, dibanding 1012 ms di giliran pertama. Cache ini hanya bekerja kalau riwayat dikirim **persis sama** seperti sebelumnya, jadi pesan lama jangan diubah, diformat ulang, atau diurutkan ulang.

---

## `POST /apply-template`

Mengembalikan prompt teks hasil render chat template, tanpa menjalankan model. Hanya untuk pengecekan format (`eval_server.py template`). Body sama dengan chat completions (`messages`, `tools`).

```json
{
  "prompt": "<|im_start|>system\n# Tools\n\nYou have access to the following functions:\n\n<tools>\n{\"type\": \"function\", … right open (new). Find the exit. Go!<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
}
```

Prompt yang benar selalu diakhiri `<|im_start|>assistant\n<think>\n\n</think>\n\n` (blok thinking kosong). Kalau diakhiri `<think>\n` saja, mode thinking aktif dan konfigurasi server salah.

## `GET /metrics`

Hanya tersedia kalau server dijalankan dengan `--metrics` (`LLAMA_EXTRA_ARGS=--metrics`). Tanpa flag itu:

```json
HTTP 501
{"error": {"code": 501, "message": "This server does not support metrics endpoint. Start it with `--metrics`", "type": "not_supported_error"}}
```

---

## Error

Semua error memakai bentuk yang sama:

```json
{"error": {"code": <http status>, "message": "<penjelasan>", "type": "<jenis>"}}
```

| HTTP | `type` | Contoh `message` | Penyebab | Saran untuk backend |
|---|---|---|---|---|
| 400 | `invalid_request_error` | `'messages' is required` | Field wajib hilang | Bug di backend, jangan diulang |
| 400 | `invalid_request_error` | `[json.exception.parse_error.101] parse error …` | Body bukan JSON valid | Bug di backend, jangan diulang |
| 400 | `exceed_context_size_error` | `request (9012 tokens) exceeds the available context size (4096 tokens), try increasing it` | Prompt lebih dari 4096 token per slot. Ada field tambahan `n_prompt_tokens` dan `n_ctx` | Jangan diulang. Prompt terpanjang di data latih ±2.500 token, jadi ini tanda riwayat ronde tidak normal |
| 401 | `authentication_error` | `Invalid API Key` | `LLAMA_API_KEY` terisi, tapi header salah atau tidak ada | Samakan konfigurasi |
| 501 | `not_supported_error` | `This server does not support metrics endpoint…` | Endpoint opsional tidak aktif | – |
| 503 | `unavailable_error` | `Loading model` | Model sedang dimuat | Tunggu `/health` = 200, lalu ulangi |
| – | – | koneksi ditolak / timeout | Service mati, restart, atau terlalu sibuk | Ulangi sesuai kebijakan backend (1× setelah 500 ms) |

---

## Konkurensi, cache, dan konteks

- **Slot:** server mengerjakan paling banyak 2 request sekaligus. Request ke-3 dan seterusnya **tidak ditolak**, tapi diantrekan di server. Uji 4 request bersamaan: semuanya `200`. Dua yang pertama selesai dalam ±1,75 detik, dua lainnya ±2,33 detik. Backend sebaiknya membatasi sendiri dengan semaphore `LLM_MAX_CONCURRENCY` = jumlah slot, supaya antrean terlihat di backend dan tidak tersembunyi di server.
- **Cache prefix:** setiap slot menyimpan prompt terakhirnya. Request yang diawali prefix yang sama (giliran berikutnya di ronde yang sama) hanya memproses bagian barunya. Server memilih slot yang prefix-nya paling mirip. Kalau game aktif lebih banyak dari jumlah slot, slot berpindah antar-game, dan prompt game yang tidak ada di slot diproses ulang dari awal (prompt cache di RAM sengaja dimatikan dengan `--cache-ram 0` untuk menghemat memori).
- **Konteks:** 4096 token per slot (`LLAMA_CTX=8192` dibagi 2 slot). Prompt + jawaban harus muat.

## Performa acuan

Diukur di Mac M5, CPU saja, 4 thread. **Bukan angka VPS**; ukur ulang dengan `eval_server.py eval` di VPS.

| Kondisi | Latensi |
|---|---|
| Giliran pertama ronde 1 (632 token prompt, tanpa cache) | ±1.000 ms |
| Giliran berikutnya (±70 token baru, sisanya dari cache) | ±250–350 ms |
| Evaluasi 50 game, 2 game paralel | p50 751 ms, p95 1554 ms, 2,3 panggilan/detik |
| Generate jawaban | ±85 token/detik (±11,7 ms per token, jawaban ±22 token) |

`LLM_TIMEOUT_MS` di backend (default 30000) harus jauh di atas p95 yang diukur di VPS.

## Lihat juga

- [`deployment.md`](deployment.md): cara menjalankan server di VPS.
- [`requirement.md`](requirement.md) bagian 7: kontrak API asli.
- `tools/eval_server.py`: klien referensi (Python, tanpa dependensi) yang memakai API ini persis seperti backend.
