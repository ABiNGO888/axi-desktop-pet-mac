# -*- coding: utf-8 -*-
"""开机自启专用启动器：等 Windows 桌面环境就绪后再启动主程序。

背景：开机自启用 pythonw.exe 无控制台启动，若 Windows 的 DPI/字体/GPU
合成器还没就绪，PySide6 会画出不完整的帧（例如填充丢失只剩描边、气泡
窗口没同步）。手动重启时环境已就绪，所以表现正常。这里加一个短延迟
规避该竞态；手动启动 main.py 不受影响。
"""
import os
import sys
import time
import runpy

# 只在学习/诊断开关关闭时等待；延迟 4 秒足够桌面合成器就绪
try:
    time.sleep(4)
except Exception:
    pass

here = os.path.dirname(os.path.abspath(__file__))
main_py = os.path.join(here, "main.py")
# 保证 main.py 的同级模块可直接 import
if here not in sys.path:
    sys.path.insert(0, here)

runpy.run_path(main_py, run_name="__main__")
