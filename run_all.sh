#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "${1:-start}" in
  stop) exec python medstock_control.py stop ;;
  restart) exec python medstock_control.py restart ;;
  *) exec python medstock_control.py start ;;
esac
