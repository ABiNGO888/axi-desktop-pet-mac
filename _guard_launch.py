# -*- coding: utf-8 -*-
"""常驻守护启动器：维持看门狗 axi_guard.py 长期存活。

架构（双层）：
  _guard_launch.py  ──spawn──>  axi_guard.py  ──spawn──>  main.py (阿蜥)
       (外层循环，永不退出)          (监控主程序)

为什么分两层：同一个父进程在 Popen 子进程死亡后再次 spawn，新子进程会在
启动阶段以退出码 5 静默失败；冷启动则永远成功。因此 axi_guard 在连续重启
失败时主动退出，由本外层用"全新进程"重新拉起看门狗，等效于冷启动。

重要：若从工具会话手动启动，请走 _start_guard.py（用 WMI 创建本进程）。
工具会话的 Job Object 是嵌套的，CREATE_BREAKAWAY_FROM_JOB 只能脱离一层，
IsProcessInJob 仍为 True，会话结束会把整条链一起回收。注册表 Run 启动
不受此影响。
"""
import os
import subprocess
import sys
import time
from pathlib import Path

DIR = Path(__file__).resolve().parent
PY = Path(sys.executable)
if PY.name.lower() == "pythonw.exe" or not PY.exists():
    alt = PY.with_name("python.exe")
    if alt.exists():
        PY = alt

OUT = open(DIR / "axi_guard_out.log", "a", encoding="utf-8")
ERR = open(DIR / "axi_guard_err.log", "a", encoding="utf-8")

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
CREATE_NO_WINDOW = 0x08000000
FLAGS = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB | CREATE_NO_WINDOW


def _log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        OUT.write(line + "\n")
        OUT.flush()
    except Exception:
        pass
    print(line, flush=True)


def spawn_guard():
    argv = [str(PY), str(DIR / "axi_guard.py")]
    kwargs = dict(cwd=str(DIR), stdout=OUT, stderr=ERR, close_fds=True)
    if os.name == "nt":
        kwargs["creationflags"] = FLAGS
    else:
        # macOS/Linux：新会话，终端关闭后看门狗仍存活。
        kwargs["start_new_session"] = True
    try:
        return subprocess.Popen(argv, **kwargs)
    except OSError:
        if os.name == "nt":
            kwargs["creationflags"] = DETACHED_PROCESS | CREATE_NO_WINDOW
        return subprocess.Popen(argv, **kwargs)


def main():
    stop = DIR / ".axi_stop"
    if stop.exists():
        try:
            ts = float(stop.read_text(encoding="utf-8").strip())
        except Exception:
            ts = 0.0
        if time.time() - ts < 30:
            _log("检测到 30 秒内的 .axi_stop，尊重用户退出，不启动")
            return 0
        try:
            stop.unlink(missing_ok=True)
        except Exception:
            pass

    _log("=" * 56)
    _log("常驻外层启动 pid=%d" % os.getpid())
    while True:
        p = spawn_guard()
        _log("拉起看门狗 pid=%d" % p.pid)
        rc = p.wait()
        if stop.exists():
            _log("用户停止，外层退出")
            return 0
        _log("看门狗退出 rc=%s，2 秒后用全新进程重建" % rc)
        time.sleep(2.0)


if __name__ == "__main__":
    sys.exit(main())
