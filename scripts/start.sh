#!/usr/bin/env bash
# Jalankan llama-server dengan pengaturan yang sama dengan saat training (requirement bagian 6).
# Dipanggil oleh systemd, atau manual untuk instance uji:
#   MODEL_DIR=/opt/maze-model/models/<rev> LLAMA_PORT=4011 scripts/start.sh
set -euo pipefail
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"
load_env
apply_defaults

model="$MODEL_DIR/$MODEL_FILE"
[ -x "$LLAMA_BIN" ] || die "llama-server tidak ditemukan: $LLAMA_BIN (jalankan scripts/install_llama.sh)"
[ -r "$model" ] || die "Model tidak ditemukan: $model (jalankan scripts/download_model.sh)"

case "$LLAMA_HOST" in
  127.0.0.1 | localhost | ::1) ;;
  *) die "LLAMA_HOST=$LLAMA_HOST. Server hanya boleh listen di 127.0.0.1 (requirement bagian 4)" ;;
esac

[ -n "${LLAMA_THREADS:-}" ] || LLAMA_THREADS=$(physical_cores)

# llama-server membaca LLAMA_API_KEY langsung dari env (tidak lewat argumen, jadi tidak terlihat di `ps`).
# Kalau kosong, buang supaya tidak terbaca sebagai key kosong.
[ -n "${LLAMA_API_KEY:-}" ] || unset LLAMA_API_KEY
# HF_TOKEN hanya untuk skrip unduh. llama-server tidak butuh.
unset HF_TOKEN

# Batas memori (diukur dengan llama.cpp v1.1.0, lihat README bagian "Memori"):
#   --cache-ram 0        matikan prompt cache di RAM (default 8 GiB). Tanpa ini RAM naik terus sampai MemoryMax.
#   --ctx-checkpoints 4  checkpoint state per slot (default 32, ±18 MB per checkpoint untuk model hybrid ini).
#   --load-mode none     baca model ke RAM sekali, tanpa mmap. Dengan mmap, weight yang di-repack tersimpan dua kali.
# LLAMA_EXTRA_ARGS sengaja tidak dikutip supaya bisa berisi beberapa flag. Flag yang sama di sana menang.
# shellcheck disable=SC2086
exec "$LLAMA_BIN" \
  -m "$model" --alias "$LLAMA_ALIAS" \
  --host "$LLAMA_HOST" --port "$LLAMA_PORT" \
  --jinja --chat-template-kwargs '{"enable_thinking":false}' \
  -c "$LLAMA_CTX" -np "$LLAMA_PARALLEL" -t "$LLAMA_THREADS" \
  --temp 0 \
  --cache-ram 0 --ctx-checkpoints 4 --load-mode none \
  ${LLAMA_EXTRA_ARGS:-}
