@echo off
setlocal EnableExtensions

REM Always run from the repo root (the folder where run_all.bat sits)
pushd "%~dp0"

REM Use the local .venv Python if present, otherwise fall back to PATH python
if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else (
    set "PY=python"
)

echo [1/6] Extracting ports and parameters...
"%PY%" src\extract_ports.py
if errorlevel 1 goto :fail

echo [2/6] Extracting registers...
"%PY%" src\extract_regs.py
if errorlevel 1 goto :fail

echo [3/6] Extracting baseline registers...
"%PY%" src\extract_regs.py --baseline
if errorlevel 1 goto :fail

echo [4/6] Validating schema and evidence...
"%PY%" common\validate.py data\hand\three_registers.reg.jsonl out\tmr.reg.jsonl out\gpio.reg.jsonl --inputs data
if errorlevel 1 goto :fail

echo [5/6] Evaluating confidence scores...
"%PY%" src\eval_confidence.py --gold-dir data\hand --pred-dir out --baseline-dir out\baseline --out results\eval_m2.csv
if errorlevel 1 goto :fail

echo [6/6] Running pytest suite...
if not exist "results" mkdir "results"
"%PY%" -m pytest tests\ > results\test_summary.txt
if errorlevel 1 goto :fail

echo Done. Test summary written to results/test_summary.txt
popd
exit /b 0

:fail
set "ERR=%errorlevel%"
echo.
echo [ERROR] Step failed with exit code %ERR%.
popd
exit /b %ERR%