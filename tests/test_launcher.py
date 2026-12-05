"""Checks process ownership, duplicate prevention and foreign-process protection."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import psutil
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from medstock_control import (
    AlreadyRunningError, NetworkLock, _check_port, _script_argument, _wait_for_child,
    belongs_to_project, managed_processes, stop_managed, validate_bundle,
)


class ProcessIdentificationTests(unittest.TestCase):
    def test_requires_actual_python_script_and_exact_project(self):
        project = Path(tempfile.gettempdir()) / "MedStock-process-tests"
        self.assertTrue(belongs_to_project([sys.executable, "-u", "coordinator.py"], str(project), project))
        self.assertTrue(belongs_to_project([sys.executable, str(project / "supplier.py"), "MedLine Direct"], None, project))
        self.assertFalse(belongs_to_project([sys.executable, "coordinator.py"], None, project))
        self.assertFalse(belongs_to_project([sys.executable, "coordinator.py"], str(project / "other"), project))
        self.assertFalse(belongs_to_project([sys.executable, "other.py", "coordinator.py"], str(project), project))
        self.assertFalse(belongs_to_project([sys.executable, "-c", "print('coordinator.py')"], str(project), project))
        self.assertFalse(belongs_to_project([sys.executable, "-m", "unrelated", "coordinator.py"], str(project), project))
        self.assertFalse(belongs_to_project(["not-python", "coordinator.py"], str(project), project))
        self.assertFalse(belongs_to_project([sys.executable, "coordinator.py", "MedLine Direct"], str(project.parent), project))

    def test_python_option_values_are_not_script_names(self):
        self.assertEqual(_script_argument([sys.executable, "-X", "dev", "-W", "ignore", "supplier.py"]), "supplier.py")
        self.assertIsNone(_script_argument([sys.executable, "-c", "0"]))

    def test_lock_prevents_duplicates_then_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with NetworkLock(root):
                with self.assertRaises(AlreadyRunningError):
                    with NetworkLock(root):
                        pass
            with NetworkLock(root):
                self.assertTrue((root / "logs" / "network-process.json").is_file())
            self.assertFalse((root / "logs" / "network-process.json").exists())

    def test_stale_marker_does_not_block_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "logs").mkdir()
            (root / "logs" / "network-process.json").write_text('{"pid": 99999999}')
            with NetworkLock(root):
                pass

    def test_foreign_port_is_never_killed(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as foreign:
            foreign.bind(("127.0.0.1", 0))
            foreign.listen()
            port = foreign.getsockname()[1]
            with self.assertRaisesRegex(RuntimeError, "left running"):
                _check_port(port)
            self.assertEqual(foreign.getsockname()[1], port)

    def test_installer_protects_identity_database_and_payment_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for protected in (".env", ".env.production", "private_keys.json", "clinic.db", "medstock_state.db", "medstock_state.db-wal", "ledger.sqlite3"):
                (root / protected).write_text("sensitive local data")
                (root / "package-files.txt").write_text(protected + "\n")
                with self.assertRaisesRegex(RuntimeError, "protected local file"):
                    validate_bundle(root)

    def test_forced_stop_includes_verified_venv_style_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "run_network.py").write_text(
                "import subprocess, sys, time\n"
                "if len(sys.argv) == 1: subprocess.Popen([sys.executable, 'run_network.py', 'worker'])\n"
                "time.sleep(40)\n", encoding="utf-8")
            child = subprocess.Popen([sys.executable, "run_network.py"], cwd=root,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            descendants = []
            try:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    descendants = psutil.Process(child.pid).children(recursive=True)
                    if descendants:
                        break
                    time.sleep(0.02)
                self.assertTrue(descendants)

                class InterruptedChild:
                    pid = child.pid
                    calls = 0
                    def wait(self, timeout=None):
                        self.calls += 1
                        if self.calls == 1:
                            raise KeyboardInterrupt
                        if self.calls == 2:
                            raise subprocess.TimeoutExpired("MedStock", timeout)
                        return child.wait(timeout=timeout)
                    def terminate(self):
                        child.terminate()

                _wait_for_child(InterruptedChild(), root)
                self.assertIsNotNone(child.poll())
                _, alive = psutil.wait_procs(descendants, timeout=2)
                # A reparented Linux zombie has terminated; Windows does not use zombies.
                self.assertTrue(all(p.status() == psutil.STATUS_ZOMBIE for p in alive))
            finally:
                for process in descendants:
                    try:
                        if process.is_running() and process.status() != psutil.STATUS_ZOMBIE:
                            process.kill()
                    except psutil.NoSuchProcess:
                        pass
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=3)

    def test_stop_terminates_only_confirmed_project_process(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            roots = [Path(first), Path(second)]
            processes = []
            try:
                for root in roots:
                    (root / "coordinator.py").write_text("import time; time.sleep(40)\n", encoding="utf-8")
                    processes.append(subprocess.Popen([sys.executable, "coordinator.py"], cwd=root,
                                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
                matches = managed_processes(roots[0])
                self.assertIn(processes[0].pid, [p.pid for p, _ in matches])
                self.assertNotIn(processes[1].pid, [p.pid for p, _ in matches])
                stopped = stop_managed(roots[0], matches)
                self.assertGreaterEqual(stopped, 1)
                processes[0].wait(timeout=3)
                self.assertIsNone(processes[1].poll(), "Unrelated Python process was terminated")
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.terminate()
                    process.wait(timeout=3)


if __name__ == "__main__":
    unittest.main()
