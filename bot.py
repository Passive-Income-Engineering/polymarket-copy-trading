#!/usr/bin/env python3
"""
Wrapper to run the trading bot with correct Python path.
"""
import sys
from pathlib import Path

# Add project root to Python path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

# Now import and run the main module
from src import main as main_module

if __name__ == "__main__":
    main_module.main()
