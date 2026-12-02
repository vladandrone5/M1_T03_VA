#!/usr/bin/env bash

set -e

python3 src/extract_ports.py
python3 src/extract_regs.py
python3 common/validate.py data/hand/three_registers.reg.jsonl --inputs data/rtl
pytest tests/ > results/test_summary.txt