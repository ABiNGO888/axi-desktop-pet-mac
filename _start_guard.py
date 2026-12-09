# -*- coding: utf-8 -*-
"""手动启动器：通过 WMI 创建常驻外层 _guard_launch.py。

为什么不用 subprocess.Popen + CREATE_BREAKAWAY_FROM_JOB：
实测工具会话的 Job Object 是嵌套的，breakaway 只脱离一层，
IsProcessInJob 仍为 True，会话结束会把整条进程链一起回收，
表现为"运行一会儿就消失"且没有退出日志。
WMI 的 Win32_Process.Create 由系统服务创建进程，不在调用者的 Job 中。

开机自启不需要本脚本：注册表 Run 已经直接指向 _guard_launch.py。
macOS / Linux 没有 WMI，直接 Popen 即可（没有嵌套 Job 问题）。
"""
import os
import subprocess
import sys
from pathlib import Path

DIR = Path(__file__).resolve().parent

# 用 pythonw.exe 启动外层，避免闪控制台；外层内部会切回 python.exe + CREATE_NO_WINDOW。
py = Path(sys.executable)
if os.name == "nt" and py.name.lower() == "python.exe":
    pyw = py.with_name("pythonw.exe")
    if not pyw.exists():
        pyw = py
else:
    pyw = py

script = DIR / "_guard_launch.py"
cmdline = subprocess.list2cmdline([str(pyw), str(script)])
helper = DIR / "_wmi_spawn.ps1"


def _write_logs(stdout, stderr):
    try:
        with open(DIR / "axi_launch_out.log", "a", encoding="utf-8") as f:
            f.write(stdout.strip() + "\n")
    except Exception:
        pass
    if stderr.strip():
        try:
            with open(DIR / "axi_launch_err.log", "a", encoding="utf-8") as f:
                f.write(stderr.strip() + "\n")
        except Exception:
            pass


ok = False
if os.name == "nt":
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(helper), "-Cmd", cmdline, "-Dir", str(DIR)],
            capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace",
        )
        stdout, stderr = res.stdout or "", res.stderr or ""
        _write_logs(stdout, stderr)
        print(stdout.strip() or stderr.strip())
        ok = res.returncode == 0 and stdout.strip().startswith("PID=")
    except Exception as e:
        _write_logs("", repr(e))
        print("WMI 启动失败：%s" % e)

if not ok:
    if os.name == "nt":
        print("WMI 启动失败，回退到 Popen（可能随会话被回收）")
    out = open(DIR / "axi_launch_out.log", "a", encoding="utf-8")
    err = open(DIR / "axi_launch_err.log", "a", encoding="utf-8")
    kwargs = dict(cwd=str(DIR), stdout=out, stderr=err, close_fds=True)
    if os.name == "nt":
        kwargs["creationflags"] = (0x00000008 | 0x00000200 | 0x01000000 | 0x08000000)
    try:
        p = subprocess.Popen([str(pyw), str(script)], **kwargs)
    except OSError:
        if os.name == "nt":
            kwargs["creationflags"] = 0x00000008 | 0x08000000
        p = subprocess.Popen([str(pyw), str(script)], **kwargs)
    print("FALLBACK_GUARD_LAUNCHER_PID=%d" % p.pid)
