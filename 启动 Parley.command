#!/bin/bash
cd "$(dirname "$0")"
(sleep 1.5 && open "http://127.0.0.1:8780") &
python3 server.py
