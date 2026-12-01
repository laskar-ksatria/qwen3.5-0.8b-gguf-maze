# Maze AI — Requirement Repo Model (llama-server)

> Versi 1 · 1 Desember 2026
> Cakupan: **repo model** yang menjalankan model Maze sebagai API di `127.0.0.1:4010`, untuk dipakai backend Rust di VPS yang sama.
> Model: [`laskar-ks/maze-qwen3.5-0.8b`](https://huggingface.co/laskar-ks/maze-qwen3.5-0.8b), hasil fine-tune LoRA dari `Qwen/Qwen3.5-0.8B`.

---

## 1. Tujuan

Repo ini **tidak berisi kode aplikasi**. Isinya hanya yang dibutuhkan untuk:

1. Mengunduh file GGUF dari Hugging Face (dengan `HF_TOKEN`), dengan versi yang dikunci dan checksum diverifikasi.
2. Menjalankan `llama-server` (llama.cpp) dengan pengaturan yang **sama persis dengan saat training**.
3. Membuktikan server benar sebelum dipakai: format prompt cocok dengan data latih, dan model benar-benar bisa keluar dari maze.
4. Menjalankannya sebagai service yang otomatis hidup lagi kalau mati.

```
Rust backend (127.0.0.1:8080)
        │  POST /v1/chat/completions
        ▼
llama-server (127.0.0.1:4010)  ← repo ini
        │
        ▼
maze-q8_0.gguf (dari HF, diunduh sekali)
```

---

## 2. Lingkungan VPS

| Kebutuhan | Minimum | Catatan |
|---|---|---|
| OS | Linux x86_64 (Ubuntu 22.04 / 24.04) | |
| CPU | 2 core, mendukung AVX2 | Cek: `grep -c avx2 /proc/cpuinfo` > 0 |
| RAM untuk model | 2 GB | Q8_0 memakai ±1,0–1,2 GB saat berjalan |
| Disk | 2 GB kosong | GGUF 812 MB + llama.cpp + cadangan saat update |
| Jaringan keluar | ke `huggingface.co` dan `github.com` | Hanya saat instalasi dan update |
| Port | `4010` **hanya di 127.0.0.1** | Tidak dibuka ke internet |

---

## 3. Artefak model

Isi repo HF saat ini:

| File | Ukuran | Dipakai? |
|---|---|---|
| `maze-q8_0.gguf` | 812 MB | **Default produksi** |
| `maze-q4_k_m.gguf` | 535 MB | Cadangan kalau RAM kurang. Wajib lulus evaluasi (bagian 9) sebelum dipakai |
| `sample_prompt.txt` | kecil | Wajib diunduh, untuk cek format (bagian 8) |
| `lora/` | – | Tidak dipakai di server |

Aturan:
- **Kunci versi.** `MODEL_REVISION` diisi commit SHA repo HF, bukan `main`, supaya model tidak berubah diam-diam saat ada upload baru.
- **Verifikasi checksum.** SHA-256 file yang diunduh harus sama dengan `lfs.oid` di API HF (`/api/models/{repo}/tree/{revision}`).
- File disimpan di `MODEL_DIR` (misalnya `/opt/maze-model/models`). Server membaca file lokal, **tidak** mengunduh dari HF setiap kali start.

---

## 4. Konfigurasi (`.env`)

| Variabel | Default | Arti |
|---|---|---|
| `HF_TOKEN` | – | Token Hugging Face (read). Hanya dipakai skrip unduh. Wajib kalau repo dibuat privat; kalau publik tetap disarankan (batas unduh lebih longgar) |
| `MODEL_REPO` | `laskar-ks/maze-qwen3.5-0.8b` | Repo HF |
| `MODEL_REVISION` | `main` → **ganti ke commit SHA** | Versi model yang dikunci |
| `MODEL_FILE` | `maze-q8_0.gguf` | File GGUF yang dijalankan |
| `MODEL_DIR` | `/opt/maze-model/models` | Folder file model |
| `LLAMA_BIN` | `/opt/maze-model/llama.cpp/build/bin/llama-server` | Path `llama-server` |
| `LLAMA_CPP_REF` | – | Tag rilis llama.cpp yang dikunci (misalnya `b7xxx`) |
| `LLAMA_HOST` | `127.0.0.1` | **Jangan diganti ke 0.0.0.0** |
| `LLAMA_PORT` | `4010` | |
| `LLAMA_ALIAS` | `maze-qwen3.5-0.8b` | Nama model di API. Harus sama dengan `LLM_MODEL` di backend Rust |
| `LLAMA_CTX` | `8192` | Total konteks, dibagi rata ke semua slot |
| `LLAMA_PARALLEL` | `2` | Jumlah slot (permintaan paralel). Harus sama dengan `LLM_MAX_CONCURRENCY` di backend |
| `LLAMA_THREADS` | jumlah core | Thread CPU |
| `LLAMA_API_KEY` | kosong | Opsional. Kalau diisi, setiap request wajib `Authorization: Bearer …` (backend Rust juga harus mengirimnya). llama-server membacanya langsung dari env |
| `LLAMA_EXTRA_ARGS` | kosong | Flag tambahan, misalnya `--metrics` |

Aturan keamanan: `.env` milik user service dengan izin `600`. `HF_TOKEN` dan `LLAMA_API_KEY` **tidak boleh** muncul di argumen command line (terlihat oleh `ps`) atau di log.

---

## 5. llama.cpp

- Versi dikunci di `LLAMA_CPP_REF`. Model ini memakai arsitektur Qwen3.5 (hybrid Gated DeltaNet), jadi pakai rilis yang cukup baru. Rilis yang dipilih baru dianggap sah setelah lulus bagian 8 dan 9.
- Dua cara instalasi, pilih salah satu:

| Cara | Kelebihan | Kekurangan |
|---|---|---|
| **A. Build dari source** (disarankan) | Dioptimasi untuk CPU VPS itu (`GGML_NATIVE`) | Build butuh beberapa menit dan RAM; pakai `-j 2` di VPS kecil |
| B. Binary rilis resmi (`llama-…-bin-ubuntu-x64.zip`) | Cepat, tanpa compiler | Tidak dioptimasi khusus untuk CPU tersebut |

Build (cara A):

```bash
git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp
git checkout "$LLAMA_CPP_REF"
cmake -B build -DGGML_NATIVE=ON -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF
cmake --build build --target llama-server -j 2
```

`LLAMA_CURL=OFF` karena model diunduh oleh skrip sendiri, bukan oleh llama-server.

---

## 6. Menjalankan server

### 6.1 Perintah

```bash
llama-server \
  -m "$MODEL_DIR/$MODEL_FILE" --alias "$LLAMA_ALIAS" \
  --host 127.0.0.1 --port 4010 \
  --jinja --chat-template-kwargs '{"enable_thinking":false}' \
  -c 8192 -np 2 -t "$LLAMA_THREADS" \
  --temp 0
```

### 6.2 Arti setiap flag (semuanya wajib, kecuali disebut opsional)

| Flag | Alasan |
|---|---|
| `--jinja` | Memakai chat template yang tertanam di GGUF, yaitu template yang sama dengan saat training. Juga menyalakan parser tool call, sehingga respons berisi `tool_calls` terstruktur |
| `--chat-template-kwargs '{"enable_thinking":false}'` | Saat training, template dirender dengan `enable_thinking=False`. Tanpa flag ini, sebagian versi template Qwen membuka blok `<think>`, sehingga prompt berbeda dari data latih |
| `--alias` | Nama model di respons API dan `/props` |
| `--host 127.0.0.1` | Hanya bisa diakses dari VPS itu sendiri |
| `-c 8192 -np 2` | 2 slot × 4.096 token. Prompt Maze terpanjang di data latih ±2.500 token + jawaban ≤128 token |
| `-t` | Thread = jumlah core fisik. Jangan melebihi jumlah core |
| `--temp 0` | Default greedy, sama dengan evaluasi. Backend tetap mengirim `temperature: 0` di setiap request |
| `--metrics` *(opsional)* | Endpoint `/metrics` format Prometheus |
| `--mlock` *(opsional)* | Mengunci model di RAM supaya tidak ter-swap. Hanya kalau RAM cukup dan `ulimit -l` mengizinkan |

Sebelum menambah flag lain, cek `llama-server --help` pada versi yang dikunci. Flag yang tidak dikenal membuat server gagal start.

### 6.3 Skrip `scripts/start.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail
: "${LLAMA_THREADS:=$(nproc)}"
exec "$LLAMA_BIN" \
  -m "$MODEL_DIR/$MODEL_FILE" --alias "$LLAMA_ALIAS" \
  --host "$LLAMA_HOST" --port "$LLAMA_PORT" \
  --jinja --chat-template-kwargs '{"enable_thinking":false}' \
  -c "$LLAMA_CTX" -np "$LLAMA_PARALLEL" -t "$LLAMA_THREADS" \
  --temp 0 ${LLAMA_EXTRA_ARGS:-}
```

### 6.4 Skrip `scripts/download_model.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail
mkdir -p "$MODEL_DIR"
auth() { printf 'Authorization: Bearer %s\n' "$HF_TOKEN"; }   # token tidak masuk argumen proses
base="https://huggingface.co"

for f in "$MODEL_FILE" sample_prompt.txt; do
  curl -fL --retry 3 -H @<(auth) -o "$MODEL_DIR/$f.part" \
       "$base/$MODEL_REPO/resolve/$MODEL_REVISION/$f"
  mv "$MODEL_DIR/$f.part" "$MODEL_DIR/$f"
done

# Verifikasi SHA-256 file GGUF dengan data LFS di HF
want=$(curl -fsS -H @<(auth) "$base/api/models/$MODEL_REPO/tree/$MODEL_REVISION" |
  python3 -c "import json,sys; print(next(x['lfs']['oid'] for x in json.load(sys.stdin) if x['path']=='$MODEL_FILE'))")
got=$(sha256sum "$MODEL_DIR/$MODEL_FILE" | cut -d' ' -f1)
[ "$want" = "$got" ] || { echo "Checksum tidak cocok: $got != $want"; exit 1; }
echo "OK: $MODEL_FILE ($got)"
```

### 6.5 Service `systemd/maze-model.service`

```ini
[Unit]
Description=Maze model (llama-server)
After=network-online.target

[Service]
User=maze
WorkingDirectory=/opt/maze-model
EnvironmentFile=/opt/maze-model/.env
ExecStart=/opt/maze-model/scripts/start.sh
Restart=always
RestartSec=3
MemoryMax=1700M
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
```

`MemoryMax` menjaga supaya model tidak menghabiskan RAM VPS. Kalau batas terlampaui, proses dimatikan lalu dihidupkan ulang oleh `Restart=always`.

---

## 7. Kontrak API untuk backend Rust

| Endpoint | Dipakai untuk |
|---|---|
| `GET /health` | `200 {"status":"ok"}` setelah model termuat. Selama memuat: `503` |
| `GET /props` | Alias model, jumlah slot, `n_ctx`, chat template, versi build |
| `GET /slots` | Status tiap slot (sedang dipakai atau tidak) |
| `POST /v1/chat/completions` | Satu keputusan gladiator |
| `POST /apply-template` | Hanya untuk pengecekan format (bagian 8) |

Request dari backend:

```json
{
  "model": "maze-qwen3.5-0.8b",
  "messages": [
    {"role": "system", "content": "…system prompt training…"},
    {"role": "user", "content": "The maze is 21x15. You start at (1,13). Around you: …"},
    {"role": "assistant", "content": "Trying the new path up.",
     "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "move_up", "arguments": "{}"}}]},
    {"role": "tool", "tool_call_id": "call_1", "name": "move_up",
     "content": "{\"result\": \"moved\", \"message\": \"Followed the corridor 6 cell(s) to (3,9). …\"}"}
  ],
  "tools": [ "…4 tools move_up/down/left/right…" ],
  "tool_choice": "auto",
  "temperature": 0,
  "max_tokens": 128,
  "stream": false
}
```

Respons yang diharapkan:

```json
{ "choices": [ { "finish_reason": "tool_calls", "message": {
    "role": "assistant", "content": "Several new paths; I pick right.",
    "tool_calls": [ { "id": "…", "type": "function",
                      "function": { "name": "move_right", "arguments": "{}" } } ] } } ] }
```

- Server **stateless**: tidak menyimpan percakapan. Backend mengirim seluruh riwayat ronde di setiap request.
- Prefix yang sama (system + tools + riwayat ronde) dipakai ulang lewat cache slot, jadi giliran berikutnya di ronde yang sama lebih cepat diproses.
- Backend tidak perlu mengirim `chat_template_kwargs`, karena sudah diatur di server. Kalau dikirim, nilainya harus `{"enable_thinking": false}`.

---

## 8. Cek format prompt (wajib)

Model hanya bisa diandalkan kalau prompt yang dirender server **sama persis** dengan prompt saat training.

`tools/eval_server.py template` membangun ulang contoh yang dipakai untuk `sample_prompt.txt` (contoh ke-6 dari game Forest pertama, seed 42), mengirimnya ke `/apply-template`, lalu membandingkannya karakter per karakter dengan `sample_prompt.txt` dari HF.

```bash
python3 tools/eval_server.py template --sample /opt/maze-model/models/sample_prompt.txt
```

| Hasil | Artinya |
|---|---|
| `COCOK: …` | Format sama. Lanjut ke bagian 9 |
| `BERBEDA mulai karakter ke-N` + potongan teks | Ada perbedaan. Penyebab umum: `--jinja` atau `--chat-template-kwargs` lupa dipasang, versi llama.cpp merender template berbeda, atau `SYSTEM_PROMPT` di `tools/maze_data.py` tidak sama dengan saat training |

Kalau `/apply-template` di versi yang dipakai tidak menyertakan definisi tools, perbedaannya akan muncul di bagian awal (blok tools). Catat dan laporkan, karena backend tetap memakai `/v1/chat/completions` yang menyertakan tools.

---

## 9. Kriteria diterima

Dijalankan setiap kali **model, llama.cpp, atau flag server** berubah.

| Cek | Perintah | Syarat lulus |
|---|---|---|
| Server hidup | `python3 tools/eval_server.py health` | `status ok`, alias dan jumlah slot sesuai `.env` |
| Format prompt | `python3 tools/eval_server.py template` | `COCOK` |
| Bermain sungguhan | `python3 tools/eval_server.py eval --games 50` | **50/50 keluar**, `wall_hits` rata-rata ≤ 0,1, fallback teks 0, tool call ganda 0 |
| Efisiensi | (bagian dari `eval`) | `steps/terpendek` model tidak lebih dari 0,2 di atas angka GURU |
| RAM | `ps -o rss= -C llama-server` saat `eval` berjalan | Q8_0 < 1,3 GB |
| Latensi | (bagian dari `eval`) | Catat p50 dan p95 sebagai patokan. Ini menentukan berapa game paralel yang realistis |

`eval_server.py eval` memakai seed map yang sama dengan evaluasi di notebook training (`999000 + i`), jadi hasilnya bisa dibandingkan langsung dengan angka di Colab.

Q4_K_M hanya boleh dipakai di produksi kalau lulus tabel yang sama.

---

## 10. Struktur repo

```
maze-model/
├─ README.md
├─ .env.example            # semua variabel bagian 4, tanpa nilai rahasia
├─ scripts/
│  ├─ install_llama.sh     # clone + checkout LLAMA_CPP_REF + build
│  ├─ download_model.sh    # bagian 6.4
│  └─ start.sh             # bagian 6.3
├─ systemd/
│  └─ maze-model.service   # bagian 6.5
└─ tools/
   ├─ eval_server.py       # cek health, format, dan evaluasi
   ├─ maze_env.py          # salinan dari notebook training (cell 6)
   └─ maze_data.py         # salinan dari notebook training (cell 7)
```

`maze_env.py` dan `maze_data.py` harus versi yang sama dengan saat training. File itu juga yang menjadi acuan golden test backend Rust.

Urutan instalasi pertama:

```bash
sudo useradd --system --home /opt/maze-model maze
cp .env.example .env && chmod 600 .env       # isi HF_TOKEN, MODEL_REVISION, LLAMA_CPP_REF
set -a; . ./.env; set +a
scripts/install_llama.sh
scripts/download_model.sh
sudo cp systemd/maze-model.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now maze-model
python3 tools/eval_server.py health
python3 tools/eval_server.py template --sample "$MODEL_DIR/sample_prompt.txt"
python3 tools/eval_server.py eval --games 50
```

---

## 11. Operasional

### 11.1 Log dan pemantauan
- Log lewat journald: `journalctl -u maze-model -f`.
- Backend Rust mengecek `/health` setiap 10 detik. Kalau `--metrics` aktif, `/metrics` bisa dibaca Prometheus.

### 11.2 Update model (tanpa downtime panjang)
1. Isi `MODEL_REVISION` baru, lalu unduh ke file dengan nama baru.
2. Jalankan instance kedua di port `4011` dengan file baru. Jalankan `eval_server.py --base http://127.0.0.1:4011 template` dan `eval`.
3. Kalau lulus: ganti `MODEL_FILE` di `.env`, `systemctl restart maze-model`, matikan instance 4011.
4. Simpan file lama minimal sampai versi baru berjalan stabil, untuk rollback.

Catatan: menjalankan dua instance sekaligus butuh ±2× RAM. Kalau RAM tidak cukup, lakukan update di luar jam ramai: hentikan service, uji file baru di port 4010, lalu nyalakan lagi.

### 11.3 Update llama.cpp
Sama seperti update model: build versi baru di folder terpisah, uji dengan bagian 8 dan 9, baru ganti `LLAMA_BIN`.

### 11.4 Keamanan
- `4010` tidak dibuka di firewall: `sudo ufw deny 4010`.
- Service berjalan sebagai user `maze` tanpa hak root.
- Token hanya di `.env` (izin `600`).

---

## 12. Di luar cakupan

- GPU: VPS hanya CPU.
- Streaming token (`stream: true`): satu keputusan cukup pendek, jadi backend memakai respons utuh.
- Memuat adapter LoRA terpisah (`--lora`): adapter sudah digabung ke GGUF.
- Melayani model lain di server yang sama.