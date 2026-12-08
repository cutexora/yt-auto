#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p audio video scripts/done

NICHE="${NICHE:-${1:-auto}}"
if [ "$NICHE" = "auto" ] || [ -z "$NICHE" ]; then
  NICHE=$(python -c "import random;print(random.choice(['vlog','educational','horror_story','tech']))")
fi
echo "[*] niche: $NICHE"

SCRIPT=$(python script_gen.py "$NICHE")
echo "[*] script: $SCRIPT"

META=$(python make_video.py "$SCRIPT" | tail -1)
echo "[*] meta: $META"

python upload.py "$META"
mv "$SCRIPT" scripts/done/
echo "[*] done"
