# shellcheck shell=bash
# Fungsi bersama untuk skrip di folder ini. Di-source, bukan dijalankan.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

die() { echo "ERROR: $*" >&2; exit 1; }

# Muat .env tanpa menimpa variabel yang sudah diset di environment.
# Jadi `LLAMA_PORT=4011 scripts/start.sh` tetap memakai 4011, dan di bawah systemd
# (EnvironmentFile) hasilnya sama persis. Aturannya mengikuti EnvironmentFile systemd:
# KEY=VALUE per baris, kutip pembungkus dibuang, tanpa ekspansi $VAR, tanpa komentar di akhir baris.
# File tidak dieksekusi sebagai kode shell.
load_env() {
  local f="${ENV_FILE:-$ROOT/.env}" line key val n=0
  local re_kv='^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$' re_dq='^"(.*)"$' re_sq="^'(.*)'$"
  [ -e "$f" ] || return 0
  [ -r "$f" ] || die "Tidak bisa membaca $f. Jalankan sebagai pemiliknya, misalnya: sudo -u maze $0"
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    line=${line%$'\r'}
    [[ $line =~ ^[[:space:]]*(#|$) ]] && continue
    if ! [[ $line =~ $re_kv ]]; then
      echo "PERINGATAN: $f baris $n tidak berformat KEY=VALUE, dilewati" >&2
      continue
    fi
    key=${BASH_REMATCH[1]} val=${BASH_REMATCH[2]}
    [ -n "${!key+x}" ] && continue
    val=${val%"${val##*[![:space:]]}"} # buang spasi di akhir, seperti systemd
    if [[ $val =~ $re_dq ]] || [[ $val =~ $re_sq ]]; then val=${BASH_REMATCH[1]}; fi
    export "$key=$val"
  done <"$f"
}

# Default sama dengan tabel bagian 4 requirement.
apply_defaults() {
  : "${MODEL_REPO:=laskar-ks/maze-qwen3.5-0.8b}"
  : "${MODEL_REVISION:=main}"
  : "${MODEL_FILE:=maze-q8_0.gguf}"
  : "${MODEL_DIR:=/opt/maze-model/models}"
  : "${LLAMA_BIN:=/opt/maze-model/llama.cpp/build/bin/llama-server}"
  : "${LLAMA_HOST:=127.0.0.1}"
  : "${LLAMA_PORT:=4010}"
  : "${LLAMA_ALIAS:=maze-qwen3.5-0.8b}"
  : "${LLAMA_CTX:=8192}"
  : "${LLAMA_PARALLEL:=2}"
}

# Jumlah core fisik (bukan hyperthread). Fallback ke jumlah CPU online.
physical_cores() {
  local n
  n=$(lscpu -p=Core,Socket 2>/dev/null | grep -v '^#' | sort -u | wc -l | tr -d ' ') || n=0
  if [ "${n:-0}" -gt 0 ]; then echo "$n"; else getconf _NPROCESSORS_ONLN; fi
}
