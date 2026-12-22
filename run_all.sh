#!/usr/bin/env bash
set -e

# Always run from the repo root (the folder where run_all.sh sits)
cd "$(dirname "$0")"

trap 'ERR=$?; echo ""; echo "[ERROR] Step failed with exit code ${ERR}."; exit ${ERR}' ERR

# Use the local .venv Python if present, otherwise fall back to PATH python3
if [ -x ".venv/bin/python" ]; then
    PY=".venv/bin/python"
else
    PY="python3"
fi

echo "[1/6] Extracting ports and parameters..."
"$PY" src/extract_ports.py

echo "[2/6] Extracting registers..."
"$PY" src/extract_regs.py

echo "[3/6] Extracting baseline registers..."
"$PY" src/extract_regs.py --baseline

echo "[4/6] Validating schema and evidence..."
"$PY" common/validate.py data/hand/three_registers.reg.jsonl out/tmr.reg.jsonl out/gpio.reg.jsonl --inputs data

echo "[5/6] Evaluating confidence scores..."
"$PY" src/eval_confidence.py --gold-dir data/hand --pred-dir out --baseline-dir out/baseline --out results/eval_m2.csv

echo "[6/6] Running pytest suite..."
mkdir -p results
"$PY" -m pytest tests/ > results/test_summary.txt

echo "Done. Test summary written to results/test_summary.txt"