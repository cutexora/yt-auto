#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

NICHE="${NICHE:-${1:-auto}}"
if [ "$NICHE" = "auto" ] || [ -z "$NICHE" ]; then
  NICHE=$(python -c "import random;print(random.choice(['vlog','educational','horror_story','tech']))")
fi
echo "[*] niche: $NICHE"

SCRIPT=$(python app/script_gen.py "$NICHE")
echo "[*] script: $SCRIPT"

META=$(python app/make_video.py "$SCRIPT" | tail -1)
echo "[*] meta: $META"

python app/upload.py "$META"
mkdir -p app/scripts/done
mv "$SCRIPT" app/scripts/done/
echo "[*] done"
