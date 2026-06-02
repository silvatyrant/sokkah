#!/bin/sh
set -e

echo "sokkah starting on 0.0.0.0:5555"
exec python server.py
