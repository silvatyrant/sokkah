#!/bin/sh
set -e

echo ""
echo "🟧🟧  SOKKAH – Game Manager  🟧🟧"
echo ""
echo "🐍  Python     : $(python --version 2>&1)"
echo "🗄️   Database   : ${DATABASE_URL%%@*}@…  (Supabase)"
echo "🌐  Listening  : 0.0.0.0:5555"
echo ""

exec python server.py
