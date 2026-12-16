r"""Cross-platform FreeCAD Python launcher (Windows, macOS, Linux).

Automatically locates FreeCAD 1.1 / 1.0+ bundled Python (or system Python with
the FreeCAD module) and executes any target Python script with UTF-8 output and
a writable temporary matplotlib config directory.

Usage:
    python scripts/run_freecad.py <target_script.py> [script_args...]
    python scripts/run_freecad.py --print-python
"""

import glob
import os
import platform
import shutil
import subprocess
import sys
import tempfile


def _can_import_freecad_in_current_python():
    try:
        import FreeCAD  # noqa: F401
        return True
    except Exception:
        return False


def find_freecad_python():
    """Return (executable_path, extra_env_dict) for FreeCAD's Python 3 interpreter."""
    env_override = os.environ.get("FREECAD_PYTHON", "").strip()
    if env_override and os.path.isfile(env_override):
        return env_override, {}

    if _can_import_freecad_in_current_python():
        return sys.executable, {}

    sys_name = platform.system().lower()

    if sys_name == "windows":
        patterns = [
            r"C:\Program Files\FreeCAD *\bin\python.exe",
            r"C:\Program Files\FreeCAD\bin\python.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\FreeCAD *\bin\python.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\FreeCAD\bin\python.exe"),
            os.path.expanduser(r"~\scoop\apps\freecad\current\bin\python.exe"),
            r"C:\ProgramData\chocolatey\lib\freecad\tools\*\bin\python.exe",
        ]
        matches = []
        for pat in patterns:
            matches.extend(glob.glob(pat))
        # Sort descending so FreeCAD 1.1 beats 1.0 / 0.21
        for candidate in sorted(set(matches), reverse=True):
            if os.path.isfile(candidate):
                return candidate, {}

    elif sys_name == "darwin":
        mac_candidates = [
            "/Applications/FreeCAD.app/Contents/Resources/bin/python",
            os.path.expanduser("~/Applications/FreeCAD.app/Contents/Resources/bin/python"),
        ]
        mac_candidates.extend(
            sorted(glob.glob("/opt/homebrew/Caskroom/freecad/*/FreeCAD.app/Contents/Resources/bin/python"), reverse=True)
        )
        for candidate in mac_candidates:
            if os.path.isfile(candidate):
                return candidate, {}

    else:
        # Linux: check conda/venv first, then system python3 with freecad lib paths
        conda_py = os.path.join(os.environ.get("CONDA_PREFIX", ""), "bin", "python")
        if conda_py and os.path.isfile(conda_py):
            res = subprocess.run([conda_py, "-c", "import FreeCAD"], capture_output=True)
            if res.returncode == 0:
                return conda_py, {}

        py3 = shutil.which("python3") or sys.executable
        linux_lib_dirs = [
            "/usr/lib/freecad-python3/lib",
            "/usr/lib/freecad/lib",
            "/usr/lib64/freecad/lib",
            "/app/lib/freecad/lib",
        ]
        existing_libs = [d for d in linux_lib_dirs if os.path.isdir(d)]
        extra_env = {}
        if existing_libs:
            prev = os.environ.get("PYTHONPATH", "")
            extra_env["PYTHONPATH"] = os.pathsep.join(existing_libs + ([prev] if prev else []))
        merged_env = {**os.environ, **extra_env}
        if py3 and os.path.isfile(py3):
            res = subprocess.run([py3, "-c", "import FreeCAD"], env=merged_env, capture_output=True)
            if res.returncode == 0:
                return py3, extra_env

    # Last-resort check for freecadcmd on PATH (all platforms)
    fccmd = shutil.which("freecadcmd") or shutil.which("FreeCADCmd")
    if fccmd:
        bin_dir = os.path.dirname(os.path.realpath(fccmd))
        for py_name in ("python.exe", "python3", "python"):
            sibling_py = os.path.join(bin_dir, py_name)
            if os.path.isfile(sibling_py):
                return sibling_py, {}

    raise FileNotFoundError(
        "Could not locate FreeCAD Python runtime. Install FreeCAD 1.0+ (https://www.freecad.org) "
        "or set the FREECAD_PYTHON environment variable to FreeCAD's python executable."
    )


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print("Usage: python run_freecad.py [--print-python] <script.py> [args...]")
        sys.exit(0)

    try:
        fc_py, extra_env = find_freecad_python()
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    if sys.argv[1] == "--print-python":
        print(fc_py)
        sys.exit(0)

    env = os.environ.copy()
    env.update(extra_env)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "mplconfig_freecad"))

    cmd = [fc_py] + sys.argv[1:]
    res = subprocess.run(cmd, env=env)
    sys.exit(res.returncode)


if __name__ == "__main__":
    main()
