#!/usr/bin/env bash
# Start every MedStock agent in the background. Logs go to logs/<agent>.log
# Usage: ./run_all.sh        Stop: ./run_all.sh stop
set -e
cd "$(dirname "$0")"
mkdir -p logs

if [ "$1" = "stop" ]; then
  [ -f logs/pids ] && xargs kill < logs/pids 2>/dev/null || true
  rm -f logs/pids
  echo "Stopped all agents."
  exit 0
fi

[ -f clinic.db ] || python data_gen.py

start() {  # start <logname> <command...>
  local name=$1; shift
  nohup "$@" > "logs/$name.log" 2>&1 &
  echo $! >> logs/pids
  echo "started $name (pid $!) -> logs/$name.log"
}

rm -f logs/pids
start forecast  python forecast_agent.py
start shortage  python shortage_agent.py
start medline   python supplier.py "MedLine Direct"
start valuemed  python supplier.py "ValueMed Supply"
start quickcare python supplier.py "QuickCare Dist"
sleep 3
start coordinator python coordinator.py

echo
echo "Next: open each agent's Inspector link (grep -h inspector logs/*.log) and click Connect -> Mailbox."
echo "Watch the coordinator: tail -f logs/coordinator.log"
