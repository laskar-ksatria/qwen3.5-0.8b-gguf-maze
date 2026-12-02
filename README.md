# maze-model

Menjalankan model Maze ([`laskar-ks/maze-qwen3.5-0.8b`](https://huggingface.co/laskar-ks/maze-qwen3.5-0.8b)) sebagai API `llama-server` di `127.0.0.1:4010`, untuk backend Rust di VPS yang sama. Spesifikasi lengkap ada di [`docs/requirement.md`](docs/requirement.md). Cara deploy ada di [`docs/deployment.md`](docs/deployment.md), dan dokumentasi endpoint ada di [`docs/api.md`](docs/api.md).

```
scripts/install_llama.sh    build llama-server pada LLAMA_CPP_REF
scripts/download_model.sh   unduh GGUF + sample_prompt.txt pada commit terkunci, verifikasi checksum
scripts/start.sh            jalankan llama-server dengan flag training (dipanggil systemd)
scripts/lib.sh              fungsi bersama (baca .env, default)
systemd/maze-model.service  service, restart otomatis
tools/eval_server.py        cek health, format prompt, evaluasi bermain
tools/maze_env.py           simulator, salinan notebook training (cell 6)
tools/maze_data.py          guru + format pesan, salinan notebook training (cell 7)
```

## Instalasi pertama (Ubuntu 22.04/24.04)

Panduan langkah demi langkah, lengkap dengan output yang diharapkan, firewall, koneksi ke backend, dan troubleshooting, ada di **[`docs/deployment.md`](docs/deployment.md)**. Ringkasannya:

```bash
# 1. Paket dan user service
sudo apt-get update && sudo apt-get install -y git cmake build-essential curl python3
sudo useradd --system --home-dir /opt/maze-model --shell /usr/sbin/nologin maze

# 2. Repo di /opt/maze-model, milik user maze
sudo git clone <url-repo-ini> /opt/maze-model      # atau salin foldernya
sudo chown -R maze:maze /opt/maze-model
cd /opt/maze-model

# 3. Konfigurasi: isi HF_TOKEN, cek MODEL_REVISION dan LLAMA_CPP_REF
sudo -u maze cp .env.example .env && sudo chmod 600 .env
sudo -u maze nano .env

# 4. Build llama.cpp (beberapa menit) dan unduh model (812 MB)
sudo -u maze scripts/install_llama.sh
sudo -u maze scripts/download_model.sh

# 5. Service, port tertutup dari luar
sudo cp systemd/maze-model.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now maze-model
sudo ufw deny 4010

# 6. Kriteria diterima (requirement bagian 8 dan 9)
sudo -u maze python3 tools/eval_server.py health
sudo -u maze python3 tools/eval_server.py template
sudo -u maze python3 tools/eval_server.py eval --games 50
```

Semua skrip membaca `.env` sendiri, jadi tidak perlu `set -a; . ./.env`. Variabel yang sudah diset di environment tidak ditimpa, sehingga `env LLAMA_PORT=4011 scripts/start.sh` bisa dipakai untuk instance uji. Jalankan skrip sebagai `maze`, karena `.env` hanya bisa dibaca pemiliknya.

`.env` mengikuti format `EnvironmentFile` systemd: `KEY=VALUE` per baris, tanpa `$VAR`, tanpa komentar di akhir baris.

## Pengecekan

| Perintah | Lulus kalau |
|---|---|
| `eval_server.py health` | `status ok`, alias = `LLAMA_ALIAS`, slot = `LLAMA_PARALLEL` |
| `eval_server.py template` | `COCOK` (default `--sample` = `$MODEL_DIR/sample_prompt.txt`) |
| `eval_server.py eval --games 50` | Semua syarat bagian 9 dicek otomatis dan dicetak `[OK]`/`[X]`: 50/50 keluar, `wall_hits` ≤ 0,1, fallback 0, tool call ganda 0, `steps/terpendek` ≤ GURU + 0,2, RAM puncak < 1.300 MB |

- Exit code: `0` lulus, `1` gagal, `2` server tidak bisa dihubungi.
- RAM dibaca dari `VmHWM` proses `llama-server` di port yang diuji (hanya Linux, mesin yang sama).
- `eval --parallel 2` memainkan 2 game sekaligus untuk melihat latensi saat kedua slot terpakai. Hasilnya menunjukkan berapa game paralel yang realistis.
- Evaluasi 50 game di CPU 2 core bisa lama. Jalankan di `tmux`.
- Kalau `LLAMA_API_KEY` diisi, `eval_server.py` mengambilnya dari `.env`. Jangan kirim lewat `--api-key`, karena argumen terlihat di `ps`.

## Operasional

Log: `journalctl -u maze-model -f`. Status: `systemctl status maze-model`.

### Update model

Unduh tiap revisi ke folder sendiri, supaya file lama tetap utuh untuk rollback (ini juga menyimpan `sample_prompt.txt` per revisi):

```bash
NEW=<commit-sha-baru>
DIR=/opt/maze-model/models/${NEW:0:7}
sudo -u maze env MODEL_REVISION=$NEW MODEL_DIR=$DIR scripts/download_model.sh

# terminal kedua: instance uji di 4011 (butuh ±2× RAM)
sudo -u maze env MODEL_DIR=$DIR LLAMA_PORT=4011 scripts/start.sh

sudo -u maze python3 tools/eval_server.py --base http://127.0.0.1:4011 health
sudo -u maze python3 tools/eval_server.py --base http://127.0.0.1:4011 template --sample $DIR/sample_prompt.txt
sudo -u maze python3 tools/eval_server.py --base http://127.0.0.1:4011 eval --games 50
```

Kalau lulus: ubah `MODEL_REVISION` dan `MODEL_DIR` di `.env`, jalankan `sudo systemctl restart maze-model`, lalu hentikan instance 4011 (Ctrl+C). Untuk rollback, kembalikan kedua nilai itu dan restart lagi.

Kalau RAM tidak cukup untuk dua instance, lakukan di luar jam ramai: `systemctl stop maze-model`, uji di port 4010, lalu ubah `.env` dan nyalakan lagi.

### Update llama.cpp

Build di folder baru. `install_llama.sh` menolak menimpa binary yang sedang dipakai.

```bash
REF=<tag-baru>
BIN=/opt/maze-model/llama.cpp-$REF/build/bin/llama-server
sudo -u maze env LLAMA_CPP_REF=$REF LLAMA_BIN=$BIN scripts/install_llama.sh
sudo -u maze env LLAMA_BIN=$BIN LLAMA_PORT=4011 scripts/start.sh     # terminal kedua
# uji 4011 seperti di atas, lalu ubah LLAMA_CPP_REF dan LLAMA_BIN di .env, restart service
```

`install_llama.sh` juga mengecek bahwa versi itu mengenal semua flag yang dipakai `start.sh`. Kalau `LLAMA_CPP_REF` kosong, skrip mencetak rilis stabil terbaru.

### Q4_K_M

Set `MODEL_FILE=maze-q4_k_m.gguf`, unduh, lalu jalankan tabel pengecekan yang sama. Batas RAM 1.300 MB di requirement ditujukan untuk Q8_0, dan bisa diatur dengan `eval --max-rss-mb`.

## Hasil uji (1 Des 2026)

Diuji di Mac M5 (ARM), **CPU saja** (`--device none`), 4 thread, 2 slot, llama.cpp `v1.1.0`, model `ab1bc2e` Q8_0, memakai `scripts/start.sh` versi repo ini.

| Cek | Hasil | Status |
|---|---|---|
| `install_llama.sh` | build OK, semua flag `start.sh` dikenali | OK |
| `download_model.sh` | SHA-256 GGUF = `lfs.oid` HF | OK |
| `health` | `ok`, alias `maze-qwen3.5-0.8b`, 2 slot | OK |
| `template` | `COCOK` (5015 karakter, termasuk blok tools) | OK |
| `eval --games 50 --parallel 2` | keluar 50/50, `wall_hits` 0,00, fallback 0, tool call ganda 0 | OK |
| Efisiensi | `steps/terpendek` 1,86 vs GURU 1,82 (batas +0,2) | OK |
| Latensi | p50 751 ms, p95 1554 ms, 2,3 panggilan/detik | catatan |
| RAM puncak | 1302 MB (batas 1300 MB) | lihat "Memori" |

Latensi dan RAM di Mac **bukan patokan VPS**. Ulangi `eval` di VPS: angka itu yang menentukan jumlah game paralel. Di Linux, RAM puncak dicek otomatis.

## Memori

Dengan flag di requirement bagian 6.1 saja, llama.cpp `v1.1.0` tidak muat di `MemoryMax=1700M`. Hasil ukur puncak memori di Mac selama 10 game:

| Flag tambahan | RSS puncak | Footprint puncak | Latensi rata2 |
|---|---|---|---|
| (tidak ada, sesuai requirement) | 2232 MB | 5599 MB | 794 ms |
| `--cache-ram 0` | 2961 MB | 2207 MB | 831 ms |
| `--cache-ram 0 --ctx-checkpoints 4` | 2042 MB | 1221 MB | 828 ms |
| `--cache-ram 0 --ctx-checkpoints 4 --load-mode none` (**dipakai**) | 1435 MB | 1482 MB | 829 ms |
| `… --no-repack` (tanpa `--load-mode none`) | 1149 MB | 504 MB | 16110 ms |

Penyebabnya:

- **`--cache-ram`** (default 8 GiB): llama-server menyimpan state prompt lama di RAM. RAM naik terus sampai batas itu, sehingga service akan dimatikan oleh `MemoryMax` berulang-ulang.
- **`--ctx-checkpoints`** (default 32 per slot): Qwen3.5 adalah model hybrid (18 layer DeltaNet + 6 layer attention). Untuk memakai ulang prefix, llama.cpp menyimpan checkpoint state, ±18 MB per checkpoint. 4 checkpoint sudah cukup, dan latensi tidak berubah.
- **mmap + repack**: llama.cpp menyusun ulang (repack) weight Q8_0 untuk CPU. Dengan mmap, file asli tetap ikut terhitung di RSS, jadi model tersimpan dua kali. `--load-mode none` membaca model ke RAM sekali saja.

Rincian memori statis (`-lv 4`): model 1020 MiB (termasuk matriks embedding 248k token yang ikut di-repack untuk output), KV 96 MiB (hanya 6 layer attention), state recurrent 38 MiB, compute 60 MiB.

Di VPS x86 hasilnya bisa lebih kecil, karena repack Q8_0 tidak selalu aktif di x86 dan tidak ada Accelerate/BLAS. Kalau RAM puncak di VPS masih di atas 1.300 MB, opsi berikutnya adalah `--ctx-checkpoints 2`, `LLAMA_CTX=6144`, atau Q4_K_M.

`--cache-ram 0` punya konsekuensi. Kalau jumlah game aktif lebih banyak dari jumlah slot, slot berpindah antar-game, dan prompt game yang tidak ada di slot harus diproses ulang dari awal. Ukur dengan `eval --parallel` di VPS sebelum menaikkan jumlah game paralel.

## Catatan terhadap requirement

Hal yang sengaja berbeda dari atau melengkapi `docs/requirement.md`:

1. **Cek `template` diperbaiki (dua bug di versi lama).** Keduanya sudah dibuktikan dengan server sungguhan.
   - Versi lama mengirim `chat_template_kwargs` di setiap request, sehingga flag server tidak ikut teruji. Backend Rust tidak mengirimnya.
   - Versi lama hanya mengecek bahwa prompt server adalah awalan `sample_prompt.txt`. Server tanpa `enable_thinking=false` membuka `<think>\n`, yang juga awalan dari `<think>\n\n</think>\n\n`, sehingga hasilnya tetap `COCOK`. Sekarang sisa sample harus dimulai tepat dengan jawaban yang dilatih.
2. **`start.sh` menambah `--cache-ram 0 --ctx-checkpoints 4 --load-mode none`.** Tanpa ketiganya, syarat RAM (bagian 9) dan `MemoryMax` tidak terpenuhi (lihat "Memori").
3. **Flag di requirement yang berubah di llama.cpp `v1.1.0`:**
   - `--mlock` (opsional, bagian 6.2) sudah tidak ada, dan server gagal start kalau dipakai. Penggantinya `--load-mode mlock`.
   - `--chat-template-kwargs '{"enable_thinking":false}'` masih berfungsi, tapi log mencetak peringatan *deprecated*. `--reasoning off` menghasilkan prompt yang sama persis (sudah diuji `COCOK`). Pindah ke flag itu kalau versi berikutnya menghapus cara lama.
4. **Skrip membaca `.env` sendiri.** Cara `set -a; . ./.env` lalu `sudo -u maze …` tidak jalan, karena `sudo` membuang environment.
5. **Update model memakai folder per revisi (`MODEL_DIR`), bukan nama file baru.** `MODEL_FILE` adalah nama file di HF sekaligus nama lokal, sehingga mengganti nama file akan membuat unduhan berikutnya gagal.
6. **`download_model.sh`** menolak nama branch dan mencetak commit SHA yang harus dipakai. File diverifikasi sebelum menggantikan yang lama. `sample_prompt.txt` juga diverifikasi (SHA-1 blob git dari API HF). Unduhan dilewati kalau file sudah ada dan cocok.
7. **`start.sh`** menolak `LLAMA_HOST` selain localhost, membuang `HF_TOKEN` sebelum menjalankan server, dan membuang `LLAMA_API_KEY` yang kosong.
8. **Rilis llama.cpp:** per 1 Des 2026 rilis stabil memakai versi `v1.x` (terbaru `v1.1.0`, dipakai di `.env.example`). Build harian `bNNNN` ditandai prerelease. Binary resminya sekarang `llama-<tag>-bin-ubuntu-x64.tar.gz`, bukan `.zip`. Build dari source dengan clone dangkal melaporkan versi sebagai `b1-<commit>` di `/props`.
