#!/bin/bash
cd "$(dirname "$0")"
echo ""
echo "ViceCut"
echo "Se il browser non si apre, vai su http://127.0.0.1:8765"
echo "Per chiudere l'app: Ctrl+C"
echo ""
exec /usr/bin/python3 server.py
