#!/bin/sh
# fetch from Walla, then commit and push data.json (used by the workflow)
set -e
mkdir -p /tmp/out
python3 -I update.py /tmp/out data.json
git add data.json
git commit -qm "עדכון נתונים $(TZ=Asia/Jerusalem date +%d.%m.%Y)" || { echo "no changes"; exit 0; }
for i in 1 2 3; do git pull -q --rebase origin main && git push -q origin HEAD:main && exit 0; sleep 5; done
exit 1
