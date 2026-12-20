# AI-Use Log - Androne Vlad (Member A)

## Entry 1
- **Tool & version:** Gemini (web)
- **Full prompt:** "I have the current project structure regarding the `T03-VA` project. I am supposed to extract the ports and paramteres from the simple system verilog modules written in `test_mod1.sv` and `test_mod2.sv`. I tried using the `pyslang` and `pathlib` for parsing the files inside the folder and create a minimal extractor, but I keep getting errors about "Unknown attributes". Can you help me refactor the first part of the function, so that I can test if it extracts succesfully."
- **What was used and where:** Used the syntax suggestions for debugging and solving the logic for `extract_module` in `extract_ports.py`.
- **How it was checked:** Ran `python3 extract_ports.py` and `pytest test_ports.py` locally. Checked that `out/*.ports.json` was generated and that `out/uart_tx.ports.json` matched `data/seed/uart_tx_ports.json`.
- **What was changed or rejected and why:** The first version of `src/extract_ports.py` failed with `pyslang 12.2.0` because `ArgumentDirection`, `PreprocessorOptions`, and top-level `Compilation()` do not exist in that version. Rejected those calls and switched to `pyslang.ast.Compilation()`, `pyslang.syntax.SyntaxTree.fromFile()`, and an explicit `pyslang.SourceManager()`.

## Entry 2
- **Tool & version:** Gemini (web)
- **Full prompt:** "I currently have this project structure. Based on the document "Milestone Guidelines" presented here can you offer me a better project structure by suggesting what folders should i include and where should I move the existing files."
- **What was used and where:** Used the new project suggestion based on the submission requirements. The majority of the project has been copy-pasted from the original `T03` zip file.
- **What was changed or rejected and why:**
The whole project structure was modified so it's easier to navigate all the modules and scripts.

## Entry 3
- **Tool & version:** Gemini (web)
- **Full prompt:** Pasted the `pytest` errors (`ModuleNotFoundError: No module named 'src'` and the `AssertionError` in `test_module1` where `WIDTH` was on line 1 instead of line 2) to fix the test suite.
- **What was used and where:** Added `sys.path.insert(0, ...)` at the top of `tests/test_ports.py` so `pytest tests/` can import `src`, and updated the expected line number for `WIDTH` in `test_module1`.
- **How it was checked:** Re-ran `pytest tests/test_ports.py` and confirmed all 3 tests passed (`3 passed`).
- **What was changed or rejected and why:** Adjusted the expected line number from `2` to `1` to match how `data/hand/test_mod1.sv` was actually written.

## Entry 4
- **Tool & version:** Gemini (web)
- **Full prompt:** "help me structure all the `.md` files that need to be completed by offering me the same template presented in the "Milestone guidelines" file. Also for now leave the placeholders for Member B empty so that he can complete whenever changes anything to the project."
- **What was used and where:** Used the drafted template text for `docs/M1.md`, rows `D01` and `D02` in `DECISIONS.md`, and this `ai-log/<YourName>.md` file.
- **How it was checked:** Opened `data/rtl/gpio/gpio_lite.f`, `data/rtl/tmr/tmr_lite.sv`, `data/rtl/tmr/tmr_pkg.sv`, and `data/notes/review_2026-06-12.md` to verify every line number and fact cited in `DECISIONS.md` and `docs/M1.md`.
- **What was changed or rejected and why:** Let Member B's placeholders empty and structured the answer and data spots for Member A.

grep -n "VERSION\|VER_" data/rtl/tmr/tmr_lite.sv data/rtl/tmr/tmr_pkg.sv