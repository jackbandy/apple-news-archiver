#!/bin/bash
# ci/collect_loop.sh SCRAPES INTERVAL_MIN BUDGET_MIN
#
# Runs get_stories.py (via ci/run_scrape.py) SCRAPES times, one every INTERVAL_MIN minutes, and
# commits + pushes data_output/ after every scrape so a killed job loses
# at most one run. Stops starting new scrapes once BUDGET_MIN minutes have
# passed. Expects SIM_UDID in the environment (set by ci/make_config.py).
set -u
SCRAPES=${1:-1}
INTERVAL=${2:-20}
BUDGET=${3:-320}
PY=${PYTHON:-.venv/bin/python}
LAT=${SIM_LAT:-41.8781}
LON=${SIM_LON:--87.6298}

cd "$(dirname "$0")/.." || exit 1
mkdir -p logs data_output/json
start=$(date +%s)
ok=0

push_data() {
  git add data_output
  git diff --cached --quiet && return 0
  git commit -q -m "Auto commit with data, $(date '+%Y-%m-%d %H:%M')"
  for attempt in 1 2 3 4; do
    if git pull -q --rebase --autostash origin "$(git rev-parse --abbrev-ref HEAD)" && git push -q origin HEAD; then
      echo "pushed $(git rev-parse --short HEAD)"
      return 0
    fi
    git rebase --abort 2>/dev/null
    sleep $((attempt * 10))
  done
  echo "push failed; data stays committed locally and goes out with the next push"
}

for ((i = 1; i <= SCRAPES; i++)); do
  t0=$(date +%s)
  echo "=== scrape $i/$SCRAPES at $(date '+%Y-%m-%d %H:%M:%S %Z') ==="

  # get_stories.py shuts the simulator down after each run; boot it again
  # and re-apply the simulated location (Chicago) before the next one.
  xcrun simctl boot "$SIM_UDID" 2>/dev/null
  xcrun simctl bootstatus "$SIM_UDID" -b >/dev/null
  xcrun simctl location "$SIM_UDID" set "$LAT,$LON" || true

  before=$(ls data_output/json | wc -l)
  for try in 1 2; do
    PYTHONUNBUFFERED=1 "$PY" ci/run_scrape.py 2>&1 | tee -a logs/scrape.log
    after=$(ls data_output/json | wc -l)
    ((after > before)) && break
    # Most failures are the simulator not finishing boot in time; retry once.
    ((try == 1)) && echo "no data on try 1; retrying" && sleep 15
  done
  if ((after > before)); then
    ok=$((ok + 1))
    echo "scrape $i OK: $(ls -t data_output/json | head -1)"
  else
    echo "scrape $i produced no JSON"
  fi
  push_data

  ((i == SCRAPES)) && break
  next=$((t0 + INTERVAL * 60))
  if ((next - start > BUDGET * 60)); then
    echo "time budget of $BUDGET min reached"
    break
  fi
  now=$(date +%s)
  ((next > now)) && sleep $((next - now))
done

echo "$ok successful scrape(s)"
((ok > 0))
