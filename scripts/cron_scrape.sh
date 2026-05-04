#!/usr/bin/env bash
# Hit the API on a schedule. Wire this up via system cron, GitHub Actions,
# or any cloud scheduler. Example crontab (every hour):
#
#   0 * * * * /full/path/to/scripts/cron_scrape.sh "iphone 15" 5 >> /var/log/ebay_cron.log 2>&1
#
set -euo pipefail

QUERY="${1:-laptop}"
MAX_PAGES="${2:-5}"
API_BASE="${API_BASE:-http://localhost:8000/api/v1}"
OUTPUT_DIR="${OUTPUT_DIR:-./data/snapshots}"

mkdir -p "$OUTPUT_DIR"
TS=$(date +%Y%m%dT%H%M%S)
SAFE_QUERY=$(echo "$QUERY" | tr -c '[:alnum:]' '_' | tr -s '_')
OUT="$OUTPUT_DIR/${SAFE_QUERY}_${TS}.json"

curl --fail --silent --show-error \
     --get "$API_BASE/products/search" \
     --data-urlencode "q=$QUERY" \
     --data-urlencode "max_pages=$MAX_PAGES" \
     --data-urlencode "use_cache=false" \
     -o "$OUT"

echo "wrote $OUT"
