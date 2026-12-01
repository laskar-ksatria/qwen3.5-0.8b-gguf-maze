# Panduan Deployment di VPS

> Untuk llama.cpp `v1.1.0` + model `laskar-ks/maze-qwen3.5-0.8b@ab1bc2e` (Q8_0). Diperbarui 1 Desember 2026.
> Spesifikasi ada di [`requirement.md`](requirement.md). Alasan teknis tiap pilihan ada di [`../README.md`](../README.md).

Hasil akhirnya: `llama-server` berjalan sebagai service systemd `maze-model`, hanya bisa diakses dari VPS itu sendiri di `127.0.0.1:4010`, dan dipakai backend Rust (`maze-api`) lewat `LLM_BASE_URL=http://127.0.0.1:4010/v1`.

| Langkah | Perkiraan waktu |
|---|---|
| 1–4. Cek VPS, paket, repo, `.env` | 10 menit |
| 5. Build llama.cpp (2 core) | 10–20 menit |
| 6. Unduh model 812 MB | tergantung jaringan |
| 7–9. Uji manual, service, firewall | 10 menit |
| 10. Kriteria diterima (`eval` 50 game) | puluhan menit di 2 core |
| 11. Sambungkan backend | 5 menit |

Semua perintah dijalankan sebagai user admin yang punya `sudo`. Proses model berjalan sebagai user `maze` tanpa hak root.

---

## 1. Cek VPS

```bash
lsb_release -ds                 # Ubuntu 22.04 / 24.04
uname -m                        # x86_64
nproc                           # >= 2
grep -c avx2 /proc/cpuinfo      # harus > 0
free -h                         # RAM >= 2 GB
df -h /opt                      # >= 2 GB kosong
```

Kalau `avx2` = 0, model tetap jalan tapi sangat lambat. Pilih VPS lain.

**RAM 2 GB atau kurang:** compile llama.cpp bisa kehabisan RAM. Pasang swap sementara:

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
```

Matikan lagi setelah build kalau VPS tidak butuh swap: `sudo swapoff /swapfile && sudo rm /swapfile`. Selama swap aktif, service yang melewati `MemoryMax` akan melambat (di-swap) dan tidak langsung di-restart.

## 2. Paket dan user service

```bash
sudo apt-get update
sudo apt-get install -y git cmake build-essential curl python3 tmux
sudo useradd --system --home-dir /opt/maze-model --shell /usr/sbin/nologin maze
```

## 3. Ambil repo

Lokasinya **harus** `/opt/maze-model`, karena path ini tertulis di `systemd/maze-model.service`.

```bash
sudo git clone https://github.com/laskar-ksatria/qwen3.5-0.8b-gguf-maze.git /opt/maze-model
sudo chown -R maze:maze /opt/maze-model
cd /opt/maze-model
```

Kalau repo GitHub-nya privat, pakai deploy key (read-only) atau token HTTPS untuk clone.

Mulai dari sini, perintah `git` di folder ini dijalankan sebagai `maze` (`sudo -u maze git …`). Kalau dijalankan sebagai admin, git menolak dengan pesan *dubious ownership*.

## 4. Konfigurasi `.env`

```bash
sudo -u maze cp .env.example .env
sudo chmod 600 .env
sudo -u maze nano .env
```

| Variabel | Isi | Catatan |
|---|---|---|
| `HF_TOKEN` | token read Hugging Face | Opsional (repo model publik), tapi disarankan |
| `MODEL_REVISION` | biarkan `ab1bc2e4…` | Versi model yang sudah diuji |
| `LLAMA_CPP_REF` | biarkan `v1.1.0` | Versi llama.cpp yang sudah diuji |
| `LLAMA_THREADS` | kosong | Otomatis = jumlah core fisik |
| `LLAMA_PARALLEL` | `2` | Harus sama dengan `LLM_MAX_CONCURRENCY` di backend |
| `LLAMA_ALIAS` | `maze-qwen3.5-0.8b` | Harus sama dengan `LLM_MODEL` di backend |
| `LLAMA_API_KEY` | **kosong** | Backend saat ini tidak mengirim header `Authorization` ke model. Kalau diisi, semua panggilan backend gagal 401 |
| `LLAMA_HOST` | `127.0.0.1` | `start.sh` menolak nilai lain |

Format `.env`: `KEY=VALUE` per baris, tanpa `$VAR`, tanpa komentar di akhir baris.

## 5. Build llama.cpp

Jalankan di `tmux`, supaya build tidak terputus kalau SSH putus:

```bash
tmux new -s maze
cd /opt/maze-model
sudo -u maze env BUILD_JOBS=2 scripts/install_llama.sh
```

Akhir output yang benar:

```
version: 1.1.0-dev (build 1, commit 1715275)
OK: /opt/maze-model/llama.cpp/build/bin/llama-server
```

Skrip juga mengecek bahwa binary mengenal semua flag yang dipakai `start.sh`. Kalau build mati dengan `Killed` atau `signal 9`, berarti RAM habis: pasang swap (langkah 1), lalu ulangi dengan `BUILD_JOBS=1`.

<details>
<summary>Alternatif: binary resmi tanpa compile (cara B, belum diuji di VPS)</summary>

Rilis `v1.1.0` tidak punya binary; binary-nya ada di build harian `b12774` (commit yang sama).

```bash
cd /opt/maze-model
sudo -u maze curl -fLO https://github.com/ggml-org/llama.cpp/releases/download/b12774/llama-b12774-bin-ubuntu-x64.tar.gz
echo "ab5837cca2317cfb7ecb5f85b550934e7355cd9df74cdde6e106581457034dbb  llama-b12774-bin-ubuntu-x64.tar.gz" | sha256sum -c
sudo -u maze tar -xzf llama-b12774-bin-ubuntu-x64.tar.gz && sudo -u maze rm llama-b12774-bin-ubuntu-x64.tar.gz
sudo -u maze llama-b12774/llama-server --help | grep -cE -- '--chat-template-kwargs|--cache-ram|--ctx-checkpoints|--load-mode'   # harus 4
```

Lalu di `.env` isi `LLAMA_BIN=/opt/maze-model/llama-b12774/llama-server` dan lewati `install_llama.sh`. Binary ini memilih varian CPU (AVX2 dan seterusnya) saat berjalan, jadi biasanya sedikit lebih lambat dari build sendiri.
</details>

## 6. Unduh model

```bash
sudo -u maze scripts/download_model.sh
```

Akhir output yang benar:

```
OK: /opt/maze-model/models/maze-q8_0.gguf (sha256 29458f1588743da6b92e496132b76f6c5797900bf65ef8bb772be01bae577a0d)
OK: /opt/maze-model/models/sample_prompt.txt (gitsha1 22f11438c0fce516d90ff4a0871064198ab26de7)
```

Kalau dijalankan ulang, file yang sudah ada dan cocok dilewati.

## 7. Uji jalan manual (disarankan)

Sebelum memasang service, pastikan server bisa start. Di pane `tmux` pertama:

```bash
sudo -u maze scripts/start.sh
```

Tunggu baris `listening on http://127.0.0.1:4010`. Di pane kedua (`Ctrl+B` lalu `"`):

```bash
curl -s http://127.0.0.1:4010/health        # {"status":"ok"}
```

Satu peringatan di awal log memang normal: `Setting 'enable_thinking' via --chat-template-kwargs is deprecated`. Hentikan server dengan `Ctrl+C` di pane pertama.

## 8. Pasang service

```bash
sudo cp /opt/maze-model/systemd/maze-model.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now maze-model
systemctl status maze-model --no-pager
journalctl -u maze-model -n 30 --no-pager
```

Status harus `active (running)`. Karena memakai `--load-mode none`, model dibaca penuh ke RAM saat start, jadi `/health` baru `ok` beberapa detik kemudian (sebelumnya `503`).

## 9. Firewall dan cek port

Server sudah hanya listen di localhost. Firewall adalah lapisan kedua.

```bash
sudo ss -ltnp | grep 4010        # harus 127.0.0.1:4010, bukan 0.0.0.0:4010
sudo ufw status
```

Kalau `ufw` belum aktif dan ingin diaktifkan, **izinkan SSH dulu** supaya tidak terkunci di luar:

```bash
sudo ufw allow OpenSSH
sudo ufw enable
```

Lalu:

```bash
sudo ufw deny 4010
```

## 10. Kriteria diterima

Wajib dijalankan sebelum backend dipakai, dan setiap kali model, llama.cpp, atau flag server berubah. `eval` lama, jadi jalankan di `tmux`.

```bash
cd /opt/maze-model
sudo -u maze python3 tools/eval_server.py health
sudo -u maze python3 tools/eval_server.py template
sudo -u maze python3 tools/eval_server.py eval --games 50 --parallel 2 | tee /tmp/eval-$(date +%F).txt
```

| Perintah | Lulus kalau |
|---|---|
| `health` | `LULUS` (status ok, alias dan jumlah slot sesuai `.env`) |
| `template` | `COCOK: …` |
| `eval` | baris terakhir `LULUS`: 50/50 keluar, `wall_hits` ≤ 0,1, fallback 0, tool call ganda 0, `steps/terpendek` ≤ GURU + 0,2, RAM puncak < 1.300 MB |

Exit code: `0` lulus, `1` gagal, `2` server tidak bisa dihubungi.

Hasil di Mac (CPU saja) sebagai pembanding: 50/50 keluar, `steps/terpendek` 1,86 vs GURU 1,82, p50 751 ms, p95 1554 ms, RAM puncak 1302 MB. Di VPS 2 core latensinya akan lebih tinggi.

**Catat dari baris `LATENSI`:** p50, p95, dan panggilan/detik. Angka ini dipakai di langkah 11.

**Kalau RAM puncak ≥ 1.300 MB:** coba satu per satu, lalu ulangi `eval`:

1. Tambahkan `LLAMA_EXTRA_ARGS=--ctx-checkpoints 2` di `.env` (flag yang sama di `LLAMA_EXTRA_ARGS` menimpa nilai di `start.sh`).
2. `LLAMA_CTX=6144`.
3. Pakai Q4_K_M: `MODEL_FILE=maze-q4_k_m.gguf`, lalu `scripts/download_model.sh` dan ulangi seluruh langkah 10.

Setiap kali `.env` diubah, jalankan `sudo systemctl restart maze-model`.

## 11. Sambungkan backend Rust

Di `.env` backend (`maze-api`):

```
LLM_MODE=http
LLM_BASE_URL=http://127.0.0.1:4010/v1
LLM_MODEL=maze-qwen3.5-0.8b        # = LLAMA_ALIAS
LLM_MAX_CONCURRENCY=2              # = LLAMA_PARALLEL
LLM_MAX_TOKENS=128
LLM_TIMEOUT_MS=30000
```

- `LLM_TIMEOUT_MS` harus jauh di atas p95 dari langkah 10. Panggilan pertama di setiap ronde memproses prompt penuh (±2.500 token), jadi paling lambat.
- Urutan start `maze-model` dan `maze-api` bebas. Backend mengecek `/health` model setiap 10 detik dan menolak game baru selama model mati.
- Jangan isi `LLAMA_API_KEY` sebelum backend punya pengaturan untuk mengirim `Authorization: Bearer …`.

Cek dari VPS:

```bash
curl -s http://127.0.0.1:4010/health
curl -s http://127.0.0.1:4010/v1/models | python3 -m json.tool | grep '"id"'    # "maze-qwen3.5-0.8b"
```

---

## Operasional harian

```bash
systemctl status maze-model --no-pager            # di Ubuntu 24.04 juga menampilkan memori puncak
journalctl -u maze-model -f                       # log live
journalctl -u maze-model --since "1 hour ago"
sudo systemctl restart maze-model
systemctl show maze-model -p NRestarts            # jumlah restart otomatis
journalctl -u maze-model | grep -i oom           # apakah pernah dimatikan karena MemoryMax
```

Kalau `NRestarts` terus naik, lihat bagian Masalah umum.

## Update

Setiap update wajib lulus langkah 10 sebelum dipakai produksi.

### Kode repo ini

```bash
cd /opt/maze-model
sudo -u maze git pull
sudo cp systemd/maze-model.service /etc/systemd/system/ && sudo systemctl daemon-reload   # kalau file unit berubah
sudo systemctl restart maze-model
```

Kalau `.env.example` berubah, bandingkan dengan `.env`: `sudo -u maze diff .env.example .env`.

### Model baru

Tiap revisi diunduh ke folder sendiri, supaya versi lama tetap ada untuk rollback.

```bash
cd /opt/maze-model
NEW=<commit-sha-baru>
DIR=/opt/maze-model/models/${NEW:0:7}
sudo -u maze env MODEL_REVISION=$NEW MODEL_DIR=$DIR scripts/download_model.sh

# pane tmux lain: instance uji di port 4011 (butuh ±2x RAM)
sudo -u maze env MODEL_DIR=$DIR LLAMA_PORT=4011 scripts/start.sh

sudo -u maze python3 tools/eval_server.py --base http://127.0.0.1:4011 health
sudo -u maze python3 tools/eval_server.py --base http://127.0.0.1:4011 template --sample $DIR/sample_prompt.txt
sudo -u maze python3 tools/eval_server.py --base http://127.0.0.1:4011 eval --games 50 --parallel 2
```

Kalau lulus: ubah `MODEL_REVISION` dan `MODEL_DIR` di `.env`, jalankan `sudo systemctl restart maze-model`, lalu hentikan instance 4011 (`Ctrl+C`).

Kalau RAM tidak cukup untuk dua instance: lakukan di luar jam ramai. Jalankan `sudo systemctl stop maze-model`, uji dengan `LLAMA_PORT=4010`, ubah `.env`, lalu `sudo systemctl start maze-model`.

### llama.cpp baru

```bash
REF=<tag-baru>
BIN=/opt/maze-model/llama.cpp-$REF/build/bin/llama-server
sudo -u maze env LLAMA_CPP_REF=$REF LLAMA_BIN=$BIN BUILD_JOBS=2 scripts/install_llama.sh
sudo -u maze env LLAMA_BIN=$BIN LLAMA_PORT=4011 scripts/start.sh     # pane lain
# uji 4011 seperti di atas; kalau lulus ubah LLAMA_CPP_REF dan LLAMA_BIN di .env, lalu restart
```

Kalau versi baru menghapus cara lama mengatur `enable_thinking`, ganti `--chat-template-kwargs '{"enable_thinking":false}'` di `start.sh` dengan `--reasoning off`. Flag itu sudah diuji menghasilkan prompt yang sama persis di `v1.1.0`.

### Rollback

Kembalikan nilai lama `MODEL_REVISION` + `MODEL_DIR` (model) atau `LLAMA_CPP_REF` + `LLAMA_BIN` (llama.cpp) di `.env`, lalu `sudo systemctl restart maze-model`. File lama tidak dihapus oleh skrip mana pun.

---

## Masalah umum

| Gejala | Penyebab dan solusi |
|---|---|
| `ERROR: Tidak bisa membaca /opt/maze-model/.env` | Skrip dijalankan sebagai admin. Pakai `sudo -u maze …` |
| `ERROR: MODEL_REVISION=main belum dikunci` | Isi `.env` dengan SHA yang dicetak skrip |
| Build `Killed` / `signal 9` | RAM habis. Pasang swap, lalu `BUILD_JOBS=1` |
| Service restart terus, log berisi `error: invalid argument: --…` | Flag tidak dikenal versi llama.cpp itu, sering dari `LLAMA_EXTRA_ARGS`. Contoh: `--mlock` sudah tidak ada di `v1.x`, gantinya `--load-mode mlock` (lalu aktifkan `LimitMEMLOCK=infinity` di file unit) |
| Service restart terus, `journalctl -u maze-model` menunjukkan `oom-kill` | Melewati `MemoryMax=1700M`. Cek bahwa `start.sh` masih memakai `--cache-ram 0 --ctx-checkpoints 4 --load-mode none`, lalu lihat langkah 10 "Kalau RAM puncak ≥ 1.300 MB" |
| `health` mendapat HTTP 503 | Model masih dimuat. Tunggu beberapa detik |
| Backend atau `eval_server.py` mendapat HTTP 401 | `LLAMA_API_KEY` terisi. Kosongkan, lalu restart |
| `template` → `BERBEDA … sebelum jawaban yang dilatih` | Server membuka blok `<think>`. Flag `--chat-template-kwargs` / `--reasoning off` hilang atau tidak berlaku di versi itu |
| `template` → `BERBEDA mulai karakter ke-N` | Template versi llama.cpp ini berbeda, atau `SYSTEM_PROMPT` di `tools/maze_data.py` tidak sama dengan saat training. Jangan dipakai produksi |
| `eval` gagal di efisiensi atau `wall_hits` | Model atau versi llama.cpp ini tidak layak. Rollback |
| Latensi p95 mendekati `LLM_TIMEOUT_MS` | Naikkan `LLM_TIMEOUT_MS`, turunkan jumlah game paralel, atau pakai VPS dengan core lebih banyak |
| `ss` menunjukkan `0.0.0.0:4010` | Ada proses lain atau konfigurasi lain. `start.sh` repo ini menolak host selain localhost |

## Checklist selesai

- [ ] `grep -c avx2 /proc/cpuinfo` > 0
- [ ] `.env` milik `maze`, izin `600`, `LLAMA_API_KEY` kosong
- [ ] `install_llama.sh` → `OK`
- [ ] `download_model.sh` → `OK` untuk GGUF dan `sample_prompt.txt`
- [ ] `systemctl is-enabled maze-model` → `enabled`, `systemctl is-active maze-model` → `active`
- [ ] `ss -ltnp` hanya menampilkan `127.0.0.1:4010`
- [ ] `health` → `LULUS`, `template` → `COCOK`, `eval --games 50` → `LULUS`
- [ ] p50/p95 dicatat, `LLM_TIMEOUT_MS` jauh di atas p95
- [ ] Backend: `LLM_MODEL` = `LLAMA_ALIAS`, `LLM_MAX_CONCURRENCY` = `LLAMA_PARALLEL`
- [ ] Swap sementara untuk build sudah dimatikan (kalau tidak dibutuhkan)
