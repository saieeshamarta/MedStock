"""Compatibility command: real SDK tests replaced the old fake message bus."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from self_test import main
if __name__ == '__main__':
    raise SystemExit(main())
