#!/bin/bash
# Polymarket Trading Bot Startup Script

cd "$(dirname "$0")"

# Activate virtual environment
if [ -d "venv" ]; then
    source venv/bin/activate
else
    echo "Creating virtual environment..."
    python3 -m venv venv
    source venv/bin/activate
    pip install -r requirements.txt
fi

# Load environment variables
if [ ! -f ".env" ]; then
    echo "ERROR: .env file not found!"
    exit 1
fi

# Start the bot
echo "Starting Polymarket copy trading bot..."
echo "Logs: $(pwd)/trades.log"
python src/main.py run
