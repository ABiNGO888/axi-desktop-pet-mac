#!/bin/bash
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/3.11/bin:$PATH"
if [ -x .venv/bin/python ]; then
  .venv/bin/python check_package.py --runtime --report
else
  python3 check_package.py --report
fi
result=$?
read -r -p 'Press Enter to close.'
exit "$result"
