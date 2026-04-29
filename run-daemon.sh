#!/bin/bash
# Run trading bot as background daemon with auto-restart

cd "$(dirname "$0")"

LOGFILE="$(pwd)/daemon.log"
PIDFILE="$(pwd)/bot.pid"

# Check if already running
if [ -f "$PIDFILE" ]; then
    OLD_PID=$(cat "$PIDFILE")
    if ps -p "$OLD_PID" > /dev/null 2>&1; then
        echo "Bot already running with PID $OLD_PID"
        exit 1
    else
        rm "$PIDFILE"
    fi
fi

# Activate venv
source venv/bin/activate

# Start bot in background with auto-restart loop
(
    while true; do
        echo "[$(date)] Starting trading bot..." >> "$LOGFILE"
        # Run with caffeinate -i to prevent idle sleep
        caffeinate -i python bot.py run-multi >> "$LOGFILE" 2>&1
        EXIT_CODE=$?
        echo "[$(date)] Bot exited with code $EXIT_CODE" >> "$LOGFILE"
        
        if [ $EXIT_CODE -eq 0 ]; then
            echo "[$(date)] Clean exit, not restarting" >> "$LOGFILE"
            break
        fi
        
        echo "[$(date)] Restarting in 10 seconds..." >> "$LOGFILE"
        sleep 10
    done
) &

DAEMON_PID=$!
echo $DAEMON_PID > "$PIDFILE"
echo "Trading bot started as daemon (PID: $DAEMON_PID)"
echo "Logs: $LOGFILE"
echo "To stop: kill $(cat $PIDFILE)"
