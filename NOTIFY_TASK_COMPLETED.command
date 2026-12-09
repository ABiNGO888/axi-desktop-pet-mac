#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ -x .venv/bin/python ]; then .venv/bin/python task_notify.py completed; else python3.11 task_notify.py completed; fi
