#!/bin/bash
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/3.11/bin:$PATH"
if ! command -v python3.11 >/dev/null 2>&1; then
  echo 'Install Python 3.11 from https://www.python.org/downloads/ then reopen this file.'
  read -r -p 'Press Enter to close.'
  exit 1
fi
python3.11 launch.py --light
result=$?
if [ "$result" -ne 0 ]; then read -r -p 'Press Enter to close.'; fi
exit "$result"
