# AI-Use Log - Androne Vlad (Member A)

# M1

### Entry 1
- **Tool & version:** Gemini (web)
- **Full prompt:** "I have the current project structure regarding the `T03-VA` project. I am supposed to extract the ports and paramteres from the simple system verilog modules written in `test_mod1.sv` and `test_mod2.sv`. I tried using the `pyslang` and `pathlib` for parsing the files inside the folder and create a minimal extractor, but I keep getting errors about "Unknown attributes". Can you help me refactor the first part of the function, so that I can test if it extracts succesfully."
- **What was used and where:** Used the syntax suggestions for debugging and solving the logic for `extract_module` in `extract_ports.py`.
- **How it was checked:** Ran `python3 extract_ports.py` and `pytest test_ports.py` locally. Checked that `out/*.ports.json` was generated and that `out/uart_tx.ports.json` matched `data/seed/uart_tx_ports.json`.
- **What was changed or rejected and why:** The first version of `src/extract_ports.py` failed with `pyslang 12.2.0` because `ArgumentDirection`, `PreprocessorOptions`, and top-level `Compilation()` do not exist in that version. Rejected those calls and switched to `pyslang.ast.Compilation()`, `pyslang.syntax.SyntaxTree.fromFile()`, and an explicit `pyslang.SourceManager()`.

### Entry 2
- **Tool & version:** Gemini (web)
- **Full prompt:** "I currently have this project structure. Based on the document "Milestone Guidelines" presented here can you offer me a better project structure by suggesting what folders should i include and where should I move the existing files."
- **What was used and where:** Used the new project suggestion based on the submission requirements. The majority of the project has been copy-pasted from the original `T03` zip file.
- **What was changed or rejected and why:**
The whole project structure was modified so it's easier to navigate all the modules and scripts.

### Entry 3
- **Tool & version:** Gemini (web)
- **Full prompt:** Pasted the `pytest` errors (`ModuleNotFoundError: No module named 'src'` and the `AssertionError` in `test_module1` where `WIDTH` was on line 1 instead of line 2) to fix the test suite.
- **What was used and where:** Added `sys.path.insert(0, ...)` at the top of `tests/test_ports.py` so `pytest tests/` can import `src`, and updated the expected line number for `WIDTH` in `test_module1`.
- **How it was checked:** Re-ran `pytest tests/test_ports.py` and confirmed all 3 tests passed (`3 passed`).
- **What was changed or rejected and why:** Adjusted the expected line number from `2` to `1` to match how `data/hand/test_mod1.sv` was actually written.

### Entry 4
- **Tool & version:** Gemini (web)
- **Full prompt:** "help me structure all the `.md` files that need to be completed by offering me the same template presented in the "Milestone guidelines" file. Also for now leave the placeholders for Member B empty so that he can complete whenever changes anything to the project."
- **What was used and where:** Used the drafted template text for `docs/M1.md`, rows `D01` and `D02` in `DECISIONS.md`, and this `ai-log/<YourName>.md` file.
- **How it was checked:** Opened `data/rtl/gpio/gpio_lite.f`, `data/rtl/tmr/tmr_lite.sv`, `data/rtl/tmr/tmr_pkg.sv`, and `data/notes/review_2026-06-12.md` to verify every line number and fact cited in `DECISIONS.md` and `docs/M1.md`.
- **What was changed or rejected and why:** Let Member B's placeholders empty and structured the answer and data spots for Member A.

grep -n "VERSION\|VER_" data/rtl/tmr/tmr_lite.sv data/rtl/tmr/tmr_pkg.sv


# M2

## List of AI-assisted files (either generated or refactored)

* `data/hand/ports_gold.json` -> partially generated, because it contains a lot of copy-paste material from the `rtl/` modules
* `tests/test_faults/py` -> refactored, by generating samples of modules with wrong syntax for each test
* `src/eval_confidence.py` -> refactored, when initially there were some output problems regarding a regex implementation (for parsing the whole directory content). Also kept most of "json-related" function helpers, because they are in essence just some simple file-parsing mechanisms.
* The majority of `.md` files -> generated (a template matching the initial formatting)

### Entry 1
- **Tool & version:** Gemini (web)
- **Full prompt:** "I currently have this implementation of eval_confidence.py. It uses a regex-based method for finding and parsing the target directory. It seems to have a problem when I run the script. I was also wondering if there is a simpler way to load and write to json files using the json package."
- **What was used and where:** The code snippet suggestions regarding the json parsing functions in `src/eval_confidence.py`. 
- **How it was checked:** By running `python3 src/eval_confidence.py` in the terminal and debugging the output.
- **What was changed or rejected and why:** Other suggestions of implementing additional helper classes inside `src/extract_ports` (it wasn't needed). 

### Entry 2
- **Tool & version:** Gemini (web)
- **Full prompt:** "I am working on the fault injection test file. Here is the current document of the function names and body. Because I don't want to create additional files, I am using the "tmp_path" functionality and need a sample of verilog / systemverilog module for each of these tests."
- **What was used and where:** The generated samples were used for each test as the example that was being tested in `/tests/test_faults.py`.
- **How it was checked:** Via terminal debugging when running `pytest tests/test_faults.py`.
- **What was changed or rejected and why:** There were initially some very big modules from which I needed too few lines, so I reduced them to simpler versions.

### Entry 3
- **Tool & version:** Gemini (web)
- **Full prompt:** "In order to test the "gold ports" data from the `ports_gold.json` I need to write all the ports and params from all of the `data/rtl` folders. Here are all the 11 modules. Give me a list of the ports and params for each module, so that I can write them into the .json file."
- **What was used and where:** There was generated a list of ports and params for each module attached into the prompt. Then I completed my `ports_gold.json` file by copying values from the list.
- **How it was checked:** The updated `extract_ports.py` already generated the specific `.json` files for all the 11 modules, so then I ran the confidence script and, where were possible missing items or syntax-wrong elements, it show the logged errors in `results/unsupported.txt`.
- **What was changed or rejected and why:** Nothing was rejected since it was just a list with all the instances from the 11 modules.

### Entry 4
- **Tool & version:** Gemini (web)
- **Full prompt:** "When I try to use the "./run_all.sh" script the interpreter tells me that there are some version mismatches in `extract_ports.py` specifically at the UnsupportedLogger class functions. Here is the output of the terminal. How can I upgrade my package version so that it becomes alligned with the rest of the project?"
- **What was used and where:** In `extract_ports.py` there were some minor errors regarding a "version difference" mismatch in the UnsupportedLogger class. 
- **How it was checked:** Terminal output debugging
- **What was changed or rejected and why:** Nothing rejected since there were only bash commands for upgrading the current version of packages.

### Entry 5
- **Tool & version:** Gemini (web)
- **Full prompt:** "Now the final phase is to document the steps and files I implemented. Based on what is currently on `DECISIONS.md`, `M1.md`, give me the same template that I could then complete with the features I implemented in this milestone. For the `DECISIONS.md`, make me a brief description for the decision, or at least formulate the questions, so that I know to complete them." 
- **What was used and where:** The template suggestion was used in both `DECISIONS.md` and `M2.md` to complete the decisions that I took for this milestone and my "solving steps" for each part.
- **How it was checked:** There was no need for check. They are just copy-paste templates.
- **What was changed or rejected and why:** After the generated templates, `docs/M2.md` was created, `DECISIONS.md` was completed with my solving steps.