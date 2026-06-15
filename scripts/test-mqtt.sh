#!/usr/bin/env bash
set -e
TOPIC="${1:-ot/plc/status}"
echo "Suscribiendo a $TOPIC (Ctrl+C para salir)..."
mosquitto_sub -h localhost -p 1883 -t "$TOPIC" -v