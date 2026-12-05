"""Run isolated tests; never load your real seeds or alter clinic.db.

Uses the installed real uAgents library. External mailboxes, registration, and
live data providers are excluded; ASI:One itself still needs a live check.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    root = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='medstock-self-test-') as folder:
        environment = os.environ.copy()
        for key in ('COORDINATOR_SEED', 'FORECAST_ADDRESS', 'SHORTAGE_ADDRESS', 'OPENFDA_API_KEY', 'ASI1_API_KEY'):
            environment.pop(key, None)
        environment.update(MEDSTOCK_TEST_MODE='1', MEDSTOCK_LIVE_DATA='false',
                           AGENT_SEED_SECRET='medstock-public-test-seed-not-for-deployment',
                           MEDSTOCK_DB_PATH=str(Path(folder) / 'clinic.db'),
                           MEDSTOCK_STATE_PATH=str(Path(folder) / 'state.db'),
                           PYTHONPATH=str(root), PYTHONUTF8='1', PAYMENT_METHOD='demo')
        print('Testing real SDK messaging and conversation logic using temporary demo data.\n', flush=True)
        return subprocess.call([sys.executable, '-m', 'unittest', 'discover', '-s', str(root / 'tests'), '-p', 'test_*.py', '-v'],
                               cwd=folder, env=environment)


if __name__ == '__main__':
    raise SystemExit(main())
