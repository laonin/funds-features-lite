"""One-command launcher. Install dependencies only in an isolated local environment."""
from pathlib import Path
import os
import re
import subprocess
import sys
import venv


def parse_version(raw):
    """Parse (major, minor, patch, final_flag) so PEP 440 prereleases sort before final."""
    match = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?(.*)$", str(raw).strip())
    if not match:
        return (0, 0, 0, 0)
    major, minor, patch, tail = match.groups()
    tail = tail.split("+", 1)[0]
    is_pre = bool(re.match(r"^\.?(?:a|b|c|rc|alpha|beta|pre|preview|dev)\d*", tail, re.I))
    return (int(major), int(minor), int(patch or 0), 0 if is_pre else 1)


def deps_ready(pd_version, np_version, py_version=None):
    py = tuple(py_version or sys.version_info[:2])[:2]
    pd_min = (2, 2, 3, 1) if py >= (3, 13) else (2, 2, 0, 1)
    np_min = (2, 1, 0, 1) if py >= (3, 13) else (1, 26, 0, 1)
    return (pd_min <= parse_version(pd_version) < (4, 0, 0, 0)
            and np_min <= parse_version(np_version) < (3, 0, 0, 0))


def venv_dir(root, py_version=None):
    major, minor = tuple(py_version or sys.version_info[:2])[:2]
    return Path(root) / ".venv" / f"py{major}{minor}"


def venv_python(env):
    return Path(env) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _probe_venv(exe):
    """Return (same_minor, has_compatible_deps) for an existing virtualenv python."""
    if not exe.is_file():
        return False, False
    code = (
        "import sys\n"
        "print(f'{sys.version_info[0]}.{sys.version_info[1]}')\n"
        "try:\n"
        "    import pandas as pd, numpy as np\n"
        "    print(pd.__version__)\n"
        "    print(np.__version__)\n"
        "except ImportError:\n"
        "    pass\n"
    )
    probe = subprocess.run([str(exe), "-c", code], capture_output=True, text=True)
    lines = probe.stdout.strip().splitlines() if probe.returncode == 0 else []
    expected = f"{sys.version_info[0]}.{sys.version_info[1]}"
    if not lines or lines[0] != expected:
        return False, False
    if len(lines) >= 3 and deps_ready(lines[1], lines[2]):
        return True, True
    return True, False


def launch():
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10+ required")
    root = Path(__file__).resolve().parent
    try:
        import pandas as pd
        import numpy as np
        ready = deps_ready(pd.__version__, np.__version__)
    except ImportError:
        ready = False
    if not ready:
        env = venv_dir(root)
        exe = venv_python(env)
        guard = str(env.resolve())
        if os.environ.get("FUNDS_BOOTSTRAPPED") == guard:
            raise SystemExit("Dependency check failed; inspect .venv and requirements.txt")
        same_minor, venv_ready = _probe_venv(exe)
        if not same_minor:
            venv.create(env, with_pip=True, clear=exe.exists())
        if not venv_ready:
            subprocess.run([str(exe), "-m", "pip", "install", "-r", str(root / "requirements.txt")],
                           stdout=sys.stderr, check=True)
        return subprocess.call([str(exe), str(root / "run.py"), *sys.argv[1:]],
                               env=dict(os.environ, FUNDS_BOOTSTRAPPED=guard))
    from platform_lite.cli import main
    return main()


if __name__ == "__main__":
    sys.exit(launch())
