#!/usr/bin/env bash
# Average CPU and memory of the whole cluster container over one minute. usage: overhead.sh <label>
source "$(dirname "$0")/../scripts/env.sh"
out="${OVERHEAD_CSV:-$ROOT/results/baseline/overhead.csv}"
[ -f "$out" ] || echo "state,average_cpu_percent_of_one_cpu,average_memory_mib" > "$out"
for _ in $(seq 20); do
  docker stats --no-stream --format '{{.CPUPerc}} {{.MemUsage}}' "$PROFILE"; sleep 1
done | awk -v state="$1" '
  { gsub("%","",$1); cpu+=$1; m=$2; if (m ~ /GiB/) {sub("GiB","",m); m*=1024} else sub("MiB","",m); mem+=m; n++ }
  END { printf "%s,%.1f,%.0f\n", state, cpu/n, mem/n }' | tee -a "$out"
