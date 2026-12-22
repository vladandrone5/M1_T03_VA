# M1_T03_VA

## Setup and How-to-run 
   
`python3 -m venv .venv` 
`source .venv/bin/activate` 
`pip install -r requirements.txt` 

### For running everything: 
 
* `./run_all.sh` for Linux/macOS
* `run_all.bat` for Windows
 
<details>

<summary>Latest updates [20 Dec]</summary>
- Implemented the `eval_confidence.py` for calculating the confidence score (low, medium, high)
- Currently the results of confidence and comparison are converted from `.json` to `.csv` for a more readable version (first step, then improve if necessary)
- Modified the `run_all.sh` and `run_all.bat` files to be able to call `eval_confidence.py`

</details>