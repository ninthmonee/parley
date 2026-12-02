#!/bin/bash
# Double-click to start the Parley monorepo in development mode.
cd "$(dirname "$0")"
(sleep 2 && open "http://127.0.0.1:5173") &
./parley dev
