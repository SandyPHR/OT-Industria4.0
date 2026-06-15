#!/usr/bin/env bash
set -e
export $(grep -v '^#' .env | xargs)
echo "Env cargado."