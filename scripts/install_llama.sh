#!/usr/bin/env bash
# Build llama-server dari source pada LLAMA_CPP_REF (requirement bagian 5, cara A).
# Folder source diambil dari LLAMA_BIN: <src>/build/bin/llama-server.
# Untuk update llama.cpp (bagian 11.3) build di folder baru, misalnya:
#   LLAMA_CPP_REF=v1.2.0 LLAMA_BIN=/opt/maze-model/llama.cpp-v1.2.0/build/bin/llama-server scripts/install_llama.sh
# Jumlah job build: BUILD_JOBS (default 2, aman untuk VPS kecil).
set -euo pipefail
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"
load_env
apply_defaults

case "$LLAMA_BIN" in
  /*/build/bin/llama-server) src=${LLAMA_BIN%/build/bin/llama-server} ;;
  *) die "LLAMA_BIN harus path absolut yang berakhiran /build/bin/llama-server (sekarang: $LLAMA_BIN)" ;;
esac

if [ -z "${LLAMA_CPP_REF:-}" ]; then
  latest=$(curl -fsS https://api.github.com/repos/ggml-org/llama.cpp/releases/latest |
    python3 -I -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])' 2>/dev/null) || latest=""
  die "LLAMA_CPP_REF kosong. Isi tag rilis llama.cpp di .env${latest:+ (rilis stabil terbaru: $latest)}"
fi

if [ -r /proc/cpuinfo ] && ! grep -qw avx2 /proc/cpuinfo; then
  echo "PERINGATAN: CPU ini tidak mendukung AVX2 (requirement bagian 2). Inferensi akan sangat lambat." >&2
fi

stamp="$src/.maze-ref"
built_ref=$(cat "$stamp" 2>/dev/null || true)
if [ -x "$LLAMA_BIN" ] && [ "$built_ref" = "$LLAMA_CPP_REF" ]; then
  echo "Sudah ter-build untuk $LLAMA_CPP_REF: $LLAMA_BIN"
elif [ -x "$LLAMA_BIN" ]; then
  # Jangan menimpa binary yang mungkin sedang dipakai service.
  die "$LLAMA_BIN sudah ada untuk ref lain (${built_ref:-tidak diketahui}).
Build versi baru di folder terpisah (bagian 11.3), misalnya:
  LLAMA_CPP_REF=$LLAMA_CPP_REF LLAMA_BIN=$src-$LLAMA_CPP_REF/build/bin/llama-server $0"
else
  for c in git cmake make c++; do
    command -v "$c" >/dev/null || die "Butuh '$c'. Di Ubuntu: sudo apt-get install -y git cmake build-essential"
  done
  if [ ! -d "$src/.git" ]; then
    if [ -e "$src" ] && [ -n "$(ls -A "$src")" ]; then die "$src sudah ada, tidak kosong, dan bukan repo git"; fi
    git init -q "$src"
    git -C "$src" remote add origin https://github.com/ggml-org/llama.cpp
  fi
  echo "Mengambil llama.cpp $LLAMA_CPP_REF ke $src ..."
  git -C "$src" fetch -q --depth 1 origin "$LLAMA_CPP_REF"
  git -C "$src" -c advice.detachedHead=false checkout -q --force FETCH_HEAD
  rm -f "$stamp"
  # LLAMA_CURL=OFF: model diunduh oleh download_model.sh, bukan oleh llama-server.
  cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release \
    -DGGML_NATIVE=ON -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF
  cmake --build "$src/build" --target llama-server -j "${BUILD_JOBS:-2}"
  echo "$LLAMA_CPP_REF" >"$stamp"
fi

# Pastikan versi ini mengenal semua flag yang dipakai start.sh (flag asing = server gagal start).
help=$("$LLAMA_BIN" --help 2>&1 || true)
missing=()
for want in --jinja --chat-template-kwargs --alias --parallel --temp --cache-ram --ctx-checkpoints --load-mode LLAMA_API_KEY; do
  grep -qF -- "$want" <<<"$help" || missing+=("$want")
done
[ ${#missing[@]} -eq 0 ] || die "llama-server $LLAMA_CPP_REF tidak mengenal: ${missing[*]}. Pilih rilis lain."

"$LLAMA_BIN" --version 2>&1 | grep -i version || true
echo "OK: $LLAMA_BIN"
