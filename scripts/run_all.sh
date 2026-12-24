#!/usr/bin/env bash
# Every version, same ten conversations. About two and a half hours on two CPU cores.
set -euo pipefail
export FP_THREADS="${FP_THREADS:-2}"
for v in v1 v2 v3 v4 v5 v6; do python -m forgetproof.run --release "$v" --out evidence "$@"; done
