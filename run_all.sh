#!/usr/bin/env bash

set -e

python3 src/extract_ports.py
python3 src/extract_regs.py
python3 common/validate.py data/hand/three_registers.reg.jsonl --inputs data
# changed data/rtl to data as data/rtl combines to a full path of data/rtl/rtl/*module_name* which doesnt exist and throws false errors

python3 src/eval_confidence.py --gold-dir data/hand --pred-dir out --out results/eval_m2.csv

pytest tests/ > results/test_summary.txt