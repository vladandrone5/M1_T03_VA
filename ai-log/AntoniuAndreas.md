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

---

  ## Entry 6 — 2026-12-22
- **Tool & Version:** Google Gemini (Web)
- **Full Prompt:**
  > Considering the aforementioned future task of reading already used sverilog syntax from big opensource projects and adding logic in our scripts so that there is as higher of a chance of finding all ports and important signals, do this task(study at least 5 cores Ibex, Isolde, CVA6, BOOM, Served/RI32, at least a couple of peripherics and their interfaces APB, AHB, AXI, SPI, I2C,USB and any other things you would find important(memory, RAM, SRAM, DRAM, ROM, .etc)). After doing all this, please format and write the ones you studied and the logic added to the scripts to cover all of this. Then scan the files that test stuff created by my colleague and see where there would be mismatches or where something could be added.
  *(Attachments: `git pull` diff screenshot, `src/eval_confidence.py`, `src/extract_ports.py`, `src/extract_regs.py`, `tests/test_faults.py`, `tests/test_ports.py`, `tests/test_regs.py`, `DECISIONS.md`, `run_all.sh`)*
- **What Was Used & Where:**
  - Open-source RTL syntax study covering 6 RISC-V cores (Ibex, ISOLDE/Cheshire, CVA6, BOOM, SERV, CV32E40P/PicoRV32), 6 peripheral/bus interfaces (APB, AHB, AXI, SPI, I2C, USB), and memories (SRAM, DRAM, ROM).
  - Upgraded `src/extract_ports.py` (`pyslang.driver.Driver`, `InterfacePort`, `TypeParameter`, unpacked array bit-width calculation, `signal_roles` classification, tightened `DIR_COMMENT_RE` + block-comment conflict check).
  - Upgraded `src/extract_regs.py` (multi-protocol address/data matching, active-low/active-high/ternary resets, `initial`-block filtering, two-process `*_d`/`*_q` tracking, OpenTitan `prim_subreg` parsing, `WO`/`W1C`/`W0C`/`RC` access inference, per-fact `confidence` dict, `--baseline` flag, and `UnsupportedLogger`-compatible `results/unsupported.txt` formatting).
  - Added register fault-injection and open-source idiom unit tests to `tests/test_faults.py`.
- **How It Was Checked:**
  - Audited every upgraded key against `tests/test_ports.py`, `tests/test_faults.py`, `src/eval_confidence.py`, and `common/schema/register_row.schema.json`.
  - Ran `run_all.bat` and `pytest tests/` locally to verify zero regressions on existing tests and clean pass on all new open-source/fault tests.
- **What Was Changed or Rejected & Why:**
  - Kept `m["ports"]` and `m["params"]` dict shapes untouched in `extract_ports.py` and placed new metadata (`interface_ports`, `type_params`, `signal_roles`) at top level so Member A's exact dict equality assertions in `tests/test_ports.py` remained valid.
  - Mapped `W1S` bitwise writes to schema-valid `"RW"` with `"medium"` confidence rather than emitting `"W1S"`, because `register_row.schema.json` only allows `RW`, `RO`, `WO`, `W1C`, `W0C`, `RC`.

  ---
  
  ## Entry 8 — 2026-12-22
- **Tool & Version:** Google Gemini (Web)
- **Full Prompt:**
  > create the gold sets for the register checking as it is for the ports, but change the naming format to include regs_*_gold.jsonl
- **What Was Used & Where:**
  - Created full M2 register gold sets: `data/hand/regs_tmr_gold.jsonl` (10 TMR registers, 40 facts) and `data/hand/regs_gpio_gold.jsonl` (8 default GPIO registers, 32 facts) — AI-assisted and verified against RTL.
  - Patched `src/eval_confidence.py` (`_iter_reg_files()` to load `regs_*_gold.jsonl` alongside `*.reg.jsonl`, and fixed the `"ALL"` recall aggregation bug to divide by `total_gold_all`).
  - Added `test_gold_register_files_pass_schema()` in `tests/test_regs.py`.
- **How It Was Checked:**
  - Checked every register offset, bit field, reset value, access type, and source quote against `tmr_pkg.sv`, `tmr_lite.sv`, `tmr_defines.svh`, and `gpio_lite.sv`.
  - Ran `run_all.bat`, verified `pytest tests/test_regs.py` passed on both gold files, and inspected `results/eval_m2.csv` (`gold_facts = 40` for TMR, `32` for GPIO, `72` for ALL).
- **What Was Changed or Rejected & Why:**
  - Changed the suggested `tmr_gold.reg.jsonl` / `gpio_gold.reg.jsonl` filenames to `regs_tmr_gold.jsonl` / `regs_gpio_gold.jsonl` for naming consistency with `ports_gold.json`, and used temporary `.reg.jsonl` copies in `pytest` so `common/validate.py` could validate them without modifying the validator script.

---