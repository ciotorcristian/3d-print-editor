r"""Cross-platform Bambu Studio (& optional OrcaSlicer) desktop launcher and
headless .3mf packager for Windows, macOS, and Linux.

Features:
- Smart `--format auto` selection: native Bambu .3mf -> fresh .step (true G2/G3
  CAD arcs, zero modal warning) -> .stl.
- Sandbox detection (`[SANDBOX_BLOCKED]` exit code 2) when user profile dirs
  (%APPDATA%\BambuStudio or OrcaSlicer, ~/Library/Application Support/...,
  ~/.config/...) are write-blocked by an AI agent sandbox.
- Windows Job-Object & SW_HIDE protection: strips FreeCAD DLLs from PATH, forces
  SW_SHOWNORMAL (1) + foreground focus, and waits cleanly when run as a daemon.
- macOS (`open -a`) & Linux (binary / Flatpak) desktop launch support.

Usage:
    python scripts/send_to_bambu.py "<model.step|.3mf|.stl>" [--slicer auto|bambu|orca]
    python scripts/send_to_bambu.py "<model.stl>" --package-3mf "<out_bambu.3mf>" [--open]
"""

import argparse
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile


def find_slicer_exe(slicer="auto"):
    """Locate Bambu Studio (or OrcaSlicer fallback) across Windows, macOS, and Linux."""
    if slicer in ("auto", "bambu"):
        env_bambu = os.environ.get("BAMBU_STUDIO_EXE", "").strip()
        if env_bambu and os.path.isfile(env_bambu):
            lbl = "OrcaSlicer" if "orca" in os.path.basename(env_bambu).lower() else "Bambu Studio"
            return env_bambu, lbl
    if slicer in ("auto", "orca"):
        env_orca = os.environ.get("ORCA_SLICER_EXE", "").strip()
        if env_orca and os.path.isfile(env_orca):
            return env_orca, "OrcaSlicer"

    sys_name = platform.system().lower()
    bambu_candidates = []
    orca_candidates = []

    if sys_name == "windows":
        bambu_candidates = [
            r"C:\Program Files\Bambu Studio\bambu-studio.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Bambu Studio\bambu-studio.exe"),
            r"C:\Program Files (x86)\Bambu Studio\bambu-studio.exe",
        ]
        orca_candidates = [
            r"C:\Program Files\OrcaSlicer\orca-slicer.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OrcaSlicer\orca-slicer.exe"),
        ]
    elif sys_name == "darwin":
        bambu_candidates = [
            "/Applications/BambuStudio.app/Contents/MacOS/BambuStudio",
            os.path.expanduser("~/Applications/BambuStudio.app/Contents/MacOS/BambuStudio"),
        ]
        orca_candidates = [
            "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer",
            os.path.expanduser("~/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"),
        ]
    else:
        for b in ("bambu-studio", "BambuStudio"):
            w = shutil.which(b)
            if w:
                bambu_candidates.append(w)
        for o in ("orca-slicer", "OrcaSlicer"):
            w = shutil.which(o)
            if w:
                orca_candidates.append(w)

    search_order = []
    if slicer in ("auto", "bambu"):
        search_order.extend((p, "Bambu Studio") for p in bambu_candidates)
    if slicer in ("auto", "orca"):
        search_order.extend((p, "OrcaSlicer") for p in orca_candidates)

    for path, label in search_order:
        if path and os.path.isfile(path):
            return path, label

    # Linux Flatpak check
    if sys_name == "linux" and shutil.which("flatpak"):
        flatpaks = [
            ("com.bambulab.BambuStudio", "Bambu Studio (Flatpak)") if slicer != "orca" else None,
            ("io.github.softfever.OrcaSlicer", "OrcaSlicer (Flatpak)") if slicer != "bambu" else None,
        ]
        for item in flatpaks:
            if item:
                app_id, label = item
                res = subprocess.run(["flatpak", "info", app_id], capture_output=True)
                if res.returncode == 0:
                    return f"flatpak:{app_id}", label

    raise FileNotFoundError(
        "Bambu Studio / OrcaSlicer executable not found. Install Bambu Studio "
        "(https://bambulab.com/en/download/studio) or set BAMBU_STUDIO_EXE / ORCA_SLICER_EXE."
    )


def ensure_profile_writable(label="Bambu Studio"):
    """Fail immediately (1 ms, code 2) if an agent sandbox blocks slicer profile directories."""
    folder_name = "OrcaSlicer" if "orca" in label.lower() else "BambuStudio"
    sys_name = platform.system().lower()
    if sys_name == "windows":
        base = os.environ.get("APPDATA", "")
        slicer_dir = os.path.join(base, folder_name) if base else ""
    elif sys_name == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
        slicer_dir = os.path.join(base, folder_name)
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
        slicer_dir = os.path.join(base, folder_name)

    target_dir = slicer_dir if (slicer_dir and os.path.isdir(slicer_dir)) else base
    if not target_dir or not os.path.isdir(target_dir):
        return

    probe = os.path.join(target_dir, f".skill_slicer_probe_{os.getpid()}.tmp")
    try:
        with open(probe, "w") as fh:
            fh.write("ok")
        os.remove(probe)
    except PermissionError:
        print(
            f"ERROR [SANDBOX_BLOCKED]: Slicer profile directory '{target_dir}' is write-protected by the terminal sandbox. "
            "Re-run this command outside the sandbox (e.g., BypassSandbox=true / unsandboxed approval)!",
            file=sys.stderr,
            flush=True,
        )
        sys.exit(2)


def is_native_bambu_3mf(path):
    """Return True if a .3mf already contains Bambu Studio / OrcaSlicer project metadata."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            if "Metadata/project_settings.config" in names or "Metadata/model_settings.config" in names:
                return True
            if "3D/3dmodel.model" in names:
                head = zf.read("3D/3dmodel.model")[:600].decode("utf-8", errors="ignore")
                if "BambuStudio" in head or "OrcaSlicer" in head or "Slic3r" in head:
                    return True
    except Exception:
        pass
    return False


def resolve_file(path, fmt="auto"):
    """Select the most Bambu-compatible sibling format when fmt='auto':
    1. Native Bambu/Orca .3mf (preserves plates & process settings)
    2. Fresh sibling .step / .stp (true analytical G2/G3 CAD arcs + zero modal popup)
    3. Fresh sibling .stl (loads cleanly onto active user preset without raw-3MF modal warning)
    4. Exact file fallback.
    """
    abs_p = os.path.abspath(path)
    base, ext = os.path.splitext(abs_p)
    ext_low = ext.lower()

    if fmt != "auto":
        if fmt == "exact":
            if os.path.isfile(abs_p):
                return abs_p
            raise FileNotFoundError(f"File not found: {abs_p}")
        candidate = base + "." + fmt.lstrip(".")
        if os.path.isfile(candidate):
            return candidate
        raise FileNotFoundError(f"File not found: {candidate}")

    if not os.path.isfile(abs_p):
        for try_ext in (".step", ".stp", ".stl", ".3mf"):
            if os.path.isfile(base + try_ext):
                abs_p = base + try_ext
                ext_low = try_ext
                break
        else:
            raise FileNotFoundError(f"File not found: {abs_p}")

    src_mtime = os.path.getmtime(abs_p)

    if ext_low == ".3mf" and is_native_bambu_3mf(abs_p):
        return abs_p

    for step_ext in (".step", ".stp"):
        step_p = base + step_ext
        if os.path.isfile(step_p) and os.path.getmtime(step_p) >= src_mtime - 15.0:
            return step_p

    if ext_low == ".3mf":
        stl_p = base + ".stl"
        if os.path.isfile(stl_p) and os.path.getmtime(stl_p) >= src_mtime - 15.0:
            return stl_p

    return abs_p


def _clean_slicer_env():
    """Remove FreeCAD bundle paths/variables so the slicer loads only its own OCCT/Qt/SSL libraries."""
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        env.pop(key, None)
    env["PATH"] = os.pathsep.join(
        p for p in env.get("PATH", "").split(os.pathsep) if "freecad" not in p.lower()
    )
    return env


def _show_and_focus_windows_pid(target_pid):
    import ctypes
    user32 = ctypes.windll.user32
    SW_SHOWNORMAL = 1
    found = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _lparam):
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        if pid.value == target_pid:
            length = user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd))
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, length + 1)
                title = buf.value
                if "MSCTFIME" not in title and "Default IME" not in title:
                    user32.ShowWindow(ctypes.c_void_p(hwnd), SW_SHOWNORMAL)
                    user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
                    found.append((hwnd, title))
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return found


def launch_slicer_gui(exe, label, files, no_wait=False):
    ensure_profile_writable(label)
    sys_name = platform.system().lower()
    names = ", ".join(os.path.basename(f) for f in files)
    env = _clean_slicer_env()

    if sys_name == "darwin":
        # macOS launchd detaches GUI apps cleanly via `open -a`
        app_bundle = exe.split(".app/")[0] + ".app" if ".app/" in exe else exe
        subprocess.run(["open", "-a", app_bundle] + files, env=env, check=True)
        print(f"[BAMBU_OPEN] Opened {label} on macOS with: {names}", flush=True)
        return

    if sys_name == "linux":
        cmd = (["flatpak", "run", exe.split(":", 1)[1]] + files) if exe.startswith("flatpak:") else ([exe] + files)
        proc = subprocess.Popen(
            cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
        )
        time.sleep(1.5)
        if proc.poll() not in (None, 0):
            raise RuntimeError(f"{label} exited unexpectedly with code {proc.returncode}.")
        print(f"[BAMBU_OPEN] Launched {label} (PID {proc.pid}) on Linux with: {names}", flush=True)
        if not no_wait:
            proc.wait()
        return

    # Windows: force SW_SHOWNORMAL (1) to override hidden console STARTUPINFO (SW_HIDE=0)
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 1  # SW_SHOWNORMAL

    proc = subprocess.Popen(
        [exe] + files,
        cwd=os.path.dirname(exe),
        env=env,
        startupinfo=si,
        stdin=subprocess.DEVNULL,
    )
    print(f"[BAMBU_LAUNCHING] Spawned {label} PID {proc.pid} with: {names}", flush=True)

    win_found = []
    for _ in range(16):
        time.sleep(0.5)
        rc = proc.poll()
        if rc is not None:
            if rc == 0:
                print(f"[BAMBU_HANDOFF] {label} handed file(s) to an existing running window and exited (0).", flush=True)
                return
            print(f"ERROR: {label} exited unexpectedly with code {rc}.", file=sys.stderr, flush=True)
            sys.exit(rc)
        win_found = _show_and_focus_windows_pid(proc.pid)
        if win_found:
            break

    titles = [t for _, t in win_found]
    print(f"[BAMBU_OPEN] {label} (PID {proc.pid}) is LIVE on desktop! Windows: {titles or ['initializing splash/UI']}", flush=True)
    for f in files:
        print(f"  -> {f}", flush=True)

    if not no_wait:
        # Stay alive while GUI runs so Windows Job Objects (KILL_ON_JOB_CLOSE) keep the window open under daemon mode
        proc.wait()


def package_bambu_3mf(exe, label, inputs, out_3mf):
    ensure_profile_writable(label)
    abs_out = os.path.abspath(out_3mf)
    out_dir = os.path.dirname(abs_out)
    out_name = os.path.basename(abs_out)
    os.makedirs(out_dir, exist_ok=True)
    if os.path.exists(abs_out):
        os.remove(abs_out)

    env = _clean_slicer_env()
    base_cmd = ["flatpak", "run", exe.split(":", 1)[1]] if exe.startswith("flatpak:") else [exe]
    cmd = base_cmd + ["--arrange", "1", "--outputdir", out_dir, "--export-3mf", out_name] + inputs
    cwd = None if exe.startswith("flatpak:") else os.path.dirname(exe)

    res = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
    if not os.path.isfile(abs_out) or os.path.getsize(abs_out) == 0:
        detail = (res.stderr or res.stdout or "").strip()
        suffix = f" Details: {detail[:300]}" if detail else ""
        print(f"ERROR: {label} CLI did not produce output .3mf.{suffix}", file=sys.stderr, flush=True)
        sys.exit(2)

    print(f"[BAMBU_3MF] Packaged native {label} project: {abs_out} ({os.path.getsize(abs_out) // 1024} KB)", flush=True)
    return abs_out


def main():
    parser = argparse.ArgumentParser(description="Open or package 3D models in Bambu Studio / OrcaSlicer.")
    parser.add_argument("files", nargs="+", help="One or more model paths (.step, .stl, .3mf)")
    parser.add_argument(
        "--format",
        choices=["auto", "exact", "step", "stl", "3mf"],
        default="auto",
        help="auto (default): prefers native Bambu .3mf -> fresh .step (smooth CAD arcs) -> .stl",
    )
    parser.add_argument("--slicer", choices=["auto", "bambu", "orca"], default="auto")
    parser.add_argument("--package-3mf", help="Headlessly package inputs into a native .3mf project file")
    parser.add_argument("--open", action="store_true", help="Also open GUI when used with --package-3mf")
    parser.add_argument("--no-wait", action="store_true", help="Do not wait on Windows/Linux GUI process")
    parser.add_argument("--dry-run", action="store_true", help="Verify slicer binary and file resolution without launching")
    args = parser.parse_args()

    try:
        exe, label = find_slicer_exe(slicer=args.slicer)
        resolved = [resolve_file(f, fmt=args.format) for f in args.files]

        if args.dry_run:
            print(f"[DRY_RUN] Slicer: {label} -> {exe}", flush=True)
            for src, dst in zip(args.files, resolved):
                print(f"  {src} -> {dst}", flush=True)
            return

        if args.package_3mf:
            out_3mf = package_bambu_3mf(exe, label, resolved, args.package_3mf)
            if args.open:
                launch_slicer_gui(exe, label, [out_3mf], no_wait=args.no_wait)
        else:
            launch_slicer_gui(exe, label, resolved, no_wait=args.no_wait)

    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
