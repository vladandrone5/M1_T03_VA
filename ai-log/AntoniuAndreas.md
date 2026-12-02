# AI-Use Log — Andreas Antoniu (Member B, Topic 3)

## Entry 1 — 2026-12-02
- **Tool & Version:** Google Gemini (Web)
- **Full Prompt:**
  > I got this project i gotta make and i need to edit some files, from which the main part is parser that creates files with information based on a module by running logic on ASTs from RTL SytemVerilog code. All the files representthe parser "extract_regs.py", "test_regs.py" and a file named "...three_registers....jsonl". I am the second student, so i do the tasks for B, the ones starting with extracting the addresses from the module. I have also provided all the files up to date from the main branch on my drive under the folder name: "vpsdm_project"
  *(Attachments: `ProjectTopicsAutomation.pdf`, Google Drive folder `vpsdm_project`)*
- **What Was Used & Where:**
  - Initial draft of `src/extract_regs.py` (pyslang AST-based register extractor for `tmr_lite.sv` and `gpio_lite.sv`).
  - Initial draft of `tests/test_regs.py` (unit tests for TMR, GPIO, and schema validation).
  - Initial draft of `docs/M1.md` (Milestone 1 innovation plan and metrics).
- **How It Was Checked:**
  - Inspected `tmr_lite.sv`, `tmr_pkg.sv`, `tmr_defines.svh`, `gpio_lite.sv`, and `data/seed/tmr_lite_two_registers.reg.jsonl` directly to verify extracted offsets, reset values, access types, and schema conventions.
- **What Was Changed or Rejected & Why:**
  - Rejected the first draft of `data/hand/three_registers.reg.jsonl` and the initial `id`/`ip`/`source.file` naming in `src/extract_regs.py` because the AI could not read the raw `data/seed/tmr_lite_two_registers.reg.jsonl` file from Drive and guessed `TMR-REG-04` / `tmr_lite` / `tmr/tmr_lite.sv` instead of the instructor seed convention (`TMR-CTRL` / `TMR` / `rtl/tmr/tmr_pkg.sv`).

---

## Entry 2 — 2026-12-02
- **Tool & Version:** Google Gemini (Web)
- **Full Prompt:**
  > provide the three_regs.jsonl file based on the following regs: PRESCALE, STATUS and VERSION for TMR
- **What Was Used & Where:**
  - Final 3 hand-labelled register records (`TMR-PRESCALE`, `TMR-STATUS`, `TMR-VERSION`) saved to `data/hand/three_registers.reg.jsonl`.
- **How It Was Checked:**
  - Validated with `python common/validate.py data/hand/three_registers.reg.jsonl --inputs data` (0 invalid records).
  - Cross-checked bit math and RTL truth by hand: `PRESCALE` reset `7` (`TMR_PRESCALE_RST = 8'd7` in `tmr_defines.svh`), `STATUS` reset `1` (`2'b01`), and `VERSION` reset `65538` (`VER_MAJOR=1, VER_MINOR=2` -> `0x00010002`).
- **What Was Changed or Rejected & Why:**
  - Kept the `.reg.jsonl` filename (`data/hand/three_registers.reg.jsonl`) instead of `three_regs.jsonl` because `common/validate.py` selects schemas by the `.reg.jsonl` suffix and `run_all.sh` references that path.
  - Updated `--inputs` from `data/rtl` to `data` so `rtl/tmr/tmr_pkg.sv` resolves consistently with the instructor seed file.

---

## Entry 3 — 2026-12-02
- **Tool & Version:** Google Gemini (Web)
- **Full Prompt:**
  > Create a 1 to 1 .bat script so this can be tested on Windows as well as Linux with or without a python virtual env
- **What Was Used & Where:**
  - Windows batch runner saved as `run_all.bat` mirroring the 4 steps of `run_all.sh` (`extract_ports.py`, `extract_regs.py`, `validate.py`, and `pytest`).
- **How It Was Checked:**
  - Executed `run_all.bat` locally on Windows (Python 3.13.2, `pytest 9.2.0`) and checked exit codes and `results/test_summary.txt`.
- **What Was Changed or Rejected & Why:**
  - Ran with the system Python installation (fallback `PY=python` branch worked without creating `.venv`).

---

## Entry 4 — 2026-12-02
- **Tool & Version:** Google Gemini (Web)
- **Full Prompt:**
  > There is a problem with parsing multiple statements with the pyslang objects .body attribute
  *(Attachment: `test_summary.txt` showing 3 failed, 4 passed in `tests/test_regs.py`)*
- **What Was Used & Where:**
  - Updated `src/extract_regs.py` to fix 3 bugs uncovered by local `pytest` execution:
    1. Traversed `pyslang` `StatementList` children via `.list` instead of `.body` (which had caused 0 registers to be extracted).
    2. Split read/write address matching (`_is_read_addr` / `_is_write_addr`) so `s_awaddr` was no longer mistakenly scanned by `_collect_reads`.
    3. Added `_format_diag()` using `pyslang.DiagnosticEngine.reportAll()` to log readable compiler diagnostics instead of raw object reprs.
- **How It Was Checked:**
  - Re-ran `run_all.bat` and inspected `results/test_summary.txt` and `results/unsupported.txt`; passing tests increased from 4/7 to 5/7, and the remaining `tmr_pkg.sv` diagnostic became readable.
- **What Was Changed or Rejected & Why:**
  - Accepted all 3 fixes after confirming via `pytest` that `test_tmr_matches_seed_registers` and the default `gpio_lite.sv` assertions immediately started passing.

---

## Entry 5 — 2026-12-02
- **Tool & Version:** Google Gemini (Web)
- **Full Prompt:**
  > *(Uploaded updated `test_summary_2.txt` and `unsupported.txt` showing the remaining 2 failures: missing timescale on `tmr_pkg.sv` and `AttributeError: module 'pyslang' has no attribute 'PreprocessorOptions'`)*
- **What Was Used & Where:**
  - Replaced manual `SourceManager` / `Bag` / `PreprocessorOptions` compilation setup in `extract_registers()` inside `src/extract_regs.py` with `pyslang.driver.Driver`, passing `--timescale 1ns/1ps`, `-I`, and `-D` with `.as_posix()` paths.
- **How It Was Checked:**
  - Re-ran `run_all.bat` after merging with Member A's `main` branch and verified all 7 tests in `tests/test_ports.py` and `tests/test_regs.py` pass, `validate.py` reports 0 invalid records, and `results/unsupported.txt` has no `[regs]` errors.
- **What Was Changed or Rejected & Why:**
  - Rejected the earlier `pyslang.PreprocessorOptions` approach because it is incompatible with `pyslang==12.2.0`; replaced with `pyslang.driver.Driver` which resolved both the `GPIO_DBG` macro test and the `tmr_pkg.sv` timescale error.