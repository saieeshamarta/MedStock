"""One-window launcher and narrowly scoped process control for MedStock.

No process is stopped merely because it is Python or occupies a familiar port.
A managed process must execute a known MedStock script from this exact project.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

PROJECT = Path(__file__).resolve().parent
MANAGED_SCRIPTS = frozenset({
    "run_network.py", "coordinator.py", "forecast_agent.py", "shortage_agent.py", "supplier.py",
})
NETWORK_SCRIPT = "run_network.py"


class AlreadyRunningError(RuntimeError):
    pass


class NetworkLock:
    """OS-owned lock: automatically released on exit, even after a crash.

    Use for the full run_network.py lifetime. The JSON marker is informational;
    the OS lock, rather than a stale PID file, enforces exclusive ownership.
    """
    def __init__(self, root: Path, name: str = "network"):
        self.root = Path(root).resolve()
        self.name = name
        self.handle = None
        self.marker = self.root / "logs" / f"{name}-process.json"

    def __enter__(self):
        directory = self.root / "logs"
        directory.mkdir(parents=True, exist_ok=True)
        self.handle = (directory / f"{self.name}.lock").open("a+b")
        try:
            self.handle.seek(0, os.SEEK_END)
            if self.handle.tell() == 0:
                self.handle.write(b"0")
                self.handle.flush()
            self.handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self.handle.close()
            self.handle = None
            raise AlreadyRunningError(
                "MedStock is already running in another window. "
                "Use that window, or run RESTART_MEDSTOCK.cmd to load updated code."
            ) from error
        try:
            self.marker.write_text(json.dumps({"pid": os.getpid(), "project": str(self.root)}), encoding="utf-8")
        except OSError:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        if self.handle is None:
            return
        # Do not erase a replacement process's marker.
        try:
            if json.loads(self.marker.read_text(encoding="utf-8")).get("pid") == os.getpid():
                self.marker.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        try:
            self.handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        finally:
            self.handle.close()
            self.handle = None


def _psutil():
    try:
        import psutil
        return psutil
    except ImportError as error:
        raise RuntimeError(
            "A launcher dependency is missing. Run INSTALL_MEDSTOCK.cmd once "
            "to install the supplied requirements into your existing environment."
        ) from error


def _script_argument(cmdline: list[str]) -> str | None:
    """Return Python's actual script argument, never a later data argument."""
    if len(cmdline) < 2:
        return None
    executable = Path(cmdline[0]).name.lower()
    if not re.fullmatch(r"python(?:w|\d+(?:\.\d+)?)?(?:\.exe)?", executable):
        return None
    index = 1
    while index < len(cmdline):
        token = cmdline[index]
        if token in ("-m", "-c"):
            return None
        if token in ("-W", "-X"):
            index += 2
            continue
        if token == "--":
            index += 1
            return cmdline[index] if index < len(cmdline) else None
        if token.startswith("-"):
            index += 1
            continue
        return token
    return None


def belongs_to_project(cmdline: list[str], cwd: str | None, project: Path) -> bool:
    script = _script_argument(cmdline)
    if not script:
        return False
    path = Path(script)
    if path.name.lower() not in MANAGED_SCRIPTS:
        return False
    if not path.is_absolute():
        if not cwd:
            return False
        path = Path(cwd) / path
    try:
        candidate = path.resolve()
        root = project.resolve()
        return candidate.parent == root and candidate.name.lower() in MANAGED_SCRIPTS
    except (OSError, RuntimeError):
        return False


def managed_processes(project: Path):
    psutil = _psutil()
    result = []
    for process in psutil.process_iter(["pid", "cmdline", "cwd", "create_time"], ad_value=None):
        try:
            info = process.info
            if process.pid == os.getpid():
                continue
            if belongs_to_project(info.get("cmdline") or [], info.get("cwd"), project):
                # Snapshot creation time protects against a PID being reused.
                result.append((process, info.get("create_time")))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return result


def _still_owned(process, created, project: Path) -> bool:
    psutil = _psutil()
    try:
        if created is None or abs(process.create_time() - created) > 0.001:
            return False
        return belongs_to_project(process.cmdline(), process.cwd(), project)
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return False


def stop_managed(project: Path, matches=None) -> int:
    psutil = _psutil()
    matches = managed_processes(project) if matches is None else matches
    stopped = []
    for process, created in matches:
        if not _still_owned(process, created, project):
            continue
        try:
            script = Path(_script_argument(process.cmdline()) or "MedStock").name
            print(f"Stopping MedStock {script} (PID {process.pid})...", flush=True)
            process.terminate()
            stopped.append((process, created))
        except psutil.NoSuchProcess:
            pass
        except psutil.AccessDenied as error:
            raise RuntimeError(f"Windows would not stop MedStock PID {process.pid}. Close its terminal and try again.") from error
    _, alive = psutil.wait_procs([p for p, _ in stopped], timeout=5)
    for process in alive:
        created = next(created for p, created in stopped if p.pid == process.pid)
        if _still_owned(process, created, project):
            process.kill()
    _, remaining = psutil.wait_procs(alive, timeout=2)
    if remaining:
        raise RuntimeError("An existing MedStock process has not stopped yet. Close its terminal before starting again.")
    return len(stopped)


def dependency_problems() -> list[str]:
    problems = []
    for package, exact in (("uagents", "0.25.5"), ("uagents-core", "0.4.9"),
                           ("python-dotenv", None), ("requests", None), ("psutil", None)):
        try:
            found = importlib.metadata.version(package)
            if exact and found != exact:
                problems.append(f"{package}: expected {exact}, found {found}")
        except importlib.metadata.PackageNotFoundError:
            problems.append(f"{package}: missing")
    return problems


def _check_port(port: int) -> None:
    # Port occupancy is only an error condition; it never authorizes termination.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as error:
            raise RuntimeError(
                f"Port {port} is still occupied by a process this launcher could not verify as MedStock. "
                "It was left running. Close the application using that port, then start MedStock again."
            ) from error


def _network_active(matches) -> bool:
    for process, _ in matches:
        try:
            script = _script_argument(process.cmdline())
            if script and Path(script).name.lower() == NETWORK_SCRIPT:
                return True
        except Exception:
            continue
    return False


def _child_targets(child, project: Path):
    psutil = _psutil()
    identifiers = {child.pid}
    try:
        identifiers.update(p.pid for p in psutil.Process(child.pid).children(recursive=True))
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    return [(p, created) for p, created in managed_processes(project) if p.pid in identifiers]


def _wait_for_child(child: subprocess.Popen, project: Path) -> int:
    # On Windows, a virtual-environment python.exe may be a launcher with a base
    # Python child. Keep verified descendants so a forced exit cannot orphan it.
    targets = _child_targets(child, project)
    try:
        return child.wait()
    except KeyboardInterrupt:
        print("\nStopping MedStock...", flush=True)
        # Ctrl+C is also delivered to the child in the same console group.
        try:
            return child.wait(timeout=8)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            known = {(p.pid, created): (p, created) for p, created in targets}
            known.update({(p.pid, created): (p, created) for p, created in _child_targets(child, project)})
            stop_managed(project, list(known.values()))
            try:
                return child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                # The direct subprocess was created here; do not broaden this to
                # other Python applications when process inspection is unavailable.
                child.terminate()
                return child.wait(timeout=3)


def launch(project: Path, restart: bool = False) -> int:
    problems = dependency_problems()
    if problems:
        raise RuntimeError("Requirements need updating:\n  " + "\n  ".join(problems) + "\nRun INSTALL_MEDSTOCK.cmd once.")
    # Brief serialisation prevents two simultaneous clicks racing through migration.
    with NetworkLock(project, name="launcher"):
        matches = managed_processes(project)
        if _network_active(matches) and not restart:
            print("MedStock is already running. Keep its window open and use @drpill in ASI:One.")
            print(f"Combined log: {project / 'logs' / 'medstock.log'}")
            return 0
        if restart or matches:
            stop_managed(project, matches)
        check = subprocess.run([sys.executable, str(project / "run_network.py"), "--check"], cwd=project)
        if check.returncode:
            return check.returncode
        # Import only config in a fresh child to preserve the same .env rules as runtime.
        # run_network --check already validates and checks the port before launch.
        print("\nStarting all six MedStock agents in this window. Keep it open during your demo.\n", flush=True)
        child = subprocess.Popen([sys.executable, "-u", str(project / "run_network.py")], cwd=project)
        # The launcher serialisation lock can stay held only until network lock is owned.
        marker = project / "logs" / "network-process.json"
        deadline = time.monotonic() + 5
        while child.poll() is None and time.monotonic() < deadline:
            try:
                data = json.loads(marker.read_text(encoding="utf-8"))
                if data.get("project") == str(project.resolve()):
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.05)
    return _wait_for_child(child, project)


def validate_bundle(project: Path) -> None:
    manifest = project / "package-files.txt"
    if not manifest.is_file():
        raise RuntimeError("The ZIP is incomplete: package-files.txt is missing. Extract the complete ZIP and try again.")
    entries = [line.strip() for line in manifest.read_text(encoding="utf-8-sig").splitlines() if line.strip() and not line.startswith("#")]
    if not entries:
        raise RuntimeError("The package file list is empty.")
    for relative in entries:
        path = Path(relative)
        if path.is_absolute() or ".." in path.parts:
            raise RuntimeError("The package file list contains an invalid path.")
        basename = path.name.lower()
        protected_name = (
            basename == "private_keys.json"
            or (basename.startswith(".env") and basename != ".env.example")
            or basename.endswith((".db", ".db-wal", ".db-shm", ".db-journal", ".sqlite", ".sqlite3", ".sqlite-wal", ".sqlite-shm", ".sqlite3-wal", ".sqlite3-shm"))
        )
        if path.parts[0].lower() in (".git", "logs", "backups", ".venv", "__pycache__") or protected_name:
            raise RuntimeError("The package attempts to replace a protected local file.")
        source = project / path
        if not source.is_file():
            raise RuntimeError(f"The extracted package is incomplete: {relative} is missing.")
        if source.suffix == ".py":
            compile(source.read_bytes(), str(source), "exec")
    print("Incoming Python files passed syntax validation. Existing identity and database files will be preserved.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "restart", "stop", "status", "check-deps", "validate-bundle"), nargs="?", default="start")
    parser.add_argument("--project", type=Path, default=PROJECT)
    options = parser.parse_args(argv)
    project = options.project.resolve()
    try:
        if options.action == "validate-bundle":
            validate_bundle(project)
            return 0
        if options.action == "check-deps":
            problems = dependency_problems()
            print("\n".join(problems) if problems else "Required packages are installed.")
            return bool(problems)
        if options.action == "stop":
            count = stop_managed(project)
            print(f"Stopped {count} MedStock Python process(es)." if count else "No MedStock agent process from this project is running.")
            return 0
        if options.action == "status":
            matches = managed_processes(project)
            print(f"{len(matches)} MedStock Python process(es) from {project}.")
            for process, _ in matches:
                print(f"PID {process.pid}: {Path(_script_argument(process.cmdline()) or '').name}")
            return 0
        return launch(project, restart=options.action == "restart")
    except (RuntimeError, OSError, SyntaxError) as error:
        print(f"\nMedStock could not continue: {error}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
