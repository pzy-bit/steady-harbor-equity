"""Sandbox entrypoint for predicted-stocks-week-01.

The live bot (python/bot.py) runs on the entrant's own machine
against predicted.gg; inside the make.fun sandbox this file only
hands the bind receipt to the scorer by copying PREDICTED.json
from the repository root to /output/PREDICTED.json.
"""

import os
import shutil


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    source = os.path.join(here, "PREDICTED.json")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    shutil.copyfile(source, os.path.join(out_dir, "PREDICTED.json"))
    print("copied PREDICTED.json to", out_dir)


if __name__ == "__main__":
    main()
