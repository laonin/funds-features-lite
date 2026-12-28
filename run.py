"""One-command launcher. Install dependencies only in an isolated local environment."""
from pathlib import Path
import os
import subprocess
import sys
import venv


def launch():
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10+ required")
    root = Path(__file__).resolve().parent
    try:
        import pandas as pd
        import numpy as np
        ready = ((2, 2) <= tuple(map(int, pd.__version__.split(".")[:2])) < (4, 0)
                 and (1, 26) <= tuple(map(int, np.__version__.split(".")[:2])) < (3, 0))
    except ImportError:
        ready = False
    if not ready:
        env = root / ".venv"
        exe = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if os.environ.get("FUNDS_BOOTSTRAPPED"):
            raise SystemExit("Dependency check failed; inspect .venv and requirements.txt")
        if not exe.is_file():
            venv.create(env, with_pip=True)
        subprocess.run([str(exe), "-m", "pip", "install", "-r", str(root / "requirements.txt")],
                       stdout=sys.stderr, check=True)
        return subprocess.call([str(exe), str(root / "run.py"), *sys.argv[1:]],
                               env=dict(os.environ, FUNDS_BOOTSTRAPPED="1"))
    from platform_lite.cli import main
    return main()


if __name__ == "__main__":
    sys.exit(launch())
