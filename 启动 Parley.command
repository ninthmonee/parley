#!/bin/bash
# Double-click to start Parley in development mode: code changes take effect without a restart.
cd "$(dirname "$0")"
(sleep 1.5 && open "http://127.0.0.1:8780") &
python3 server.py --dev
