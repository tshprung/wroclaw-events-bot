#!/bin/sh
# Cron wakes this lightweight guard. Normal scans remain every two hours in Warsaw.
set -eu
export TZ=Europe/Warsaw
if [ -f data/launch.once ]; then
    mv data/launch.once data/launch.started || exit 0
else
    case "$(date +%H%M)" in
        0605|0805|1005|1205|1405|1605|1805|2005|2205) ;;
        *) exit 0 ;;
    esac
fi
export CHILD_FILTER_MODEL=gpt-6-luna
exec .venv/bin/python -u -m src.main --scheduled
