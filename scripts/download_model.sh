#!/usr/bin/env bash
# Unduh GGUF + sample_prompt.txt dari Hugging Face pada commit yang dikunci, lalu verifikasi checksum
# (requirement bagian 3 dan 6.4). File di MODEL_DIR baru diganti setelah file baru lolos verifikasi.
# Kalau file sudah ada dan checksum-nya cocok, unduhan dilewati.
set -euo pipefail
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"
load_env
apply_defaults

base="https://huggingface.co"
# Token dikirim lewat file deskriptor (-H @file), jadi tidak muncul di argumen proses (`ps`).
auth() { if [ -n "${HF_TOKEN:-}" ]; then printf 'Authorization: Bearer %s\n' "$HF_TOKEN"; fi; }
hf_get() { curl -fsS --retry 3 -H @<(auth) "$@"; }

# 1. Revisi harus commit SHA, bukan nama branch.
if ! [[ $MODEL_REVISION =~ ^[0-9a-f]{40}$ ]]; then
  sha=$(hf_get "$base/api/models/$MODEL_REPO/revision/$MODEL_REVISION" |
    python3 -I -c 'import json,sys; print(json.load(sys.stdin)["sha"])') ||
    die "Tidak bisa membaca revisi $MODEL_REVISION dari $MODEL_REPO"
  die "MODEL_REVISION=$MODEL_REVISION belum dikunci. Commit '$MODEL_REVISION' saat ini adalah:
  MODEL_REVISION=$sha
Isi nilai itu di .env lalu jalankan lagi."
fi

# 2. Daftar file + checksum dari API HF.
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
hf_get -o "$tmp/tree.json" "$base/api/models/$MODEL_REPO/tree/$MODEL_REVISION" ||
  die "Gagal membaca daftar file $MODEL_REPO@$MODEL_REVISION (cek MODEL_REPO, MODEL_REVISION, HF_TOKEN)"

# Cetak "sha256 <hex>" untuk file LFS (lfs.oid) atau "gitsha1 <hex>" untuk file git biasa (oid blob).
expected() {
  python3 -I - "$tmp/tree.json" "$1" <<'PY'
import json, sys
tree, name = json.load(open(sys.argv[1])), sys.argv[2]
e = next((x for x in tree if x.get("type") == "file" and x.get("path") == name), None)
if e is None:
    sys.exit(f"ERROR: {name} tidak ada di revisi ini")
print("sha256", e["lfs"]["oid"]) if e.get("lfs") else print("gitsha1", e["oid"])
PY
}

checksum() {
  python3 -I - "$1" "$2" <<'PY'
import hashlib, os, sys
kind, path = sys.argv[1:]
h = hashlib.sha256() if kind == "sha256" else hashlib.sha1(b"blob %d\0" % os.path.getsize(path))
with open(path, "rb") as f:
    while chunk := f.read(1 << 20):
        h.update(chunk)
print(h.hexdigest())
PY
}

# 3. Unduh ke .part, verifikasi, baru pindahkan.
mkdir -p "$MODEL_DIR"
for f in "$MODEL_FILE" sample_prompt.txt; do
  info=$(expected "$f") || exit 1
  read -r kind want <<<"$info"
  dest="$MODEL_DIR/$f"
  if [ -f "$dest" ] && [ "$(checksum "$kind" "$dest")" = "$want" ]; then
    echo "Sudah ada, checksum cocok: $dest"
    continue
  fi
  echo "Mengunduh $f dari $MODEL_REPO@${MODEL_REVISION:0:7} ..."
  curl -fL --retry 3 --progress-bar -H @<(auth) -o "$dest.part" "$base/$MODEL_REPO/resolve/$MODEL_REVISION/$f"
  got=$(checksum "$kind" "$dest.part")
  if [ "$got" != "$want" ]; then
    rm -f "$dest.part"
    die "Checksum tidak cocok untuk $f: $got != $want"
  fi
  mv -f "$dest.part" "$dest"
  echo "OK: $dest ($kind $got)"
done
