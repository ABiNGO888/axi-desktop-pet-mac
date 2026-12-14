#!/bin/bash
# 本机直启脚本（可选）：用已有 .venv 直接跑 main.py，跳过安装步骤。
# 一般用户用 START_AXI_2617_MAC.command 更省事。
cd "$(dirname "$0")" || exit 1
export OLLAMA_HOST=127.0.0.1:11434
export OLLAMA_NO_CLOUD=1
if ! ollama list >/dev/null 2>&1; then
  ollama serve > ollama_start.log 2>&1 &
  sleep 3
fi
if [ -x ".venv/bin/python" ]; then
  exec .venv/bin/python main.py
fi
exec python3.11 main.py
