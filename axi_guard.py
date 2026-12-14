# -*- coding: utf-8 -*-
"""阿蜥桌宠 —— 常驻看门狗 (guardian)。

解决的问题
----------
桌宠有时"运行一段时间就自己消失"。经排查：程序本身没有定时退出逻辑，
stderr 也没有异常；诱因来自外部：
  1) 系统休眠/唤醒导致时钟跳变、桌面环境重建；
  2) Windows 的 RADAR_PRE_LEAK_64 检测到 pythonw.exe 内存增长异常；
  3) 由终端/工具会话启动时，子进程随会话的 Job Object 被回收。

看门狗的职责：
  - 以 breakaway 方式常驻，脱离任何会话作业对象，不会被连带回收；
  - 用 subprocess.Popen 真正"持有"主程序，能读到退出码；
  - 把每次 启动/退出/重启 的原因、时间、退出码、运行时长、内存写入日志，
    让每次消失都有据可查；
  - 主程序异常退出 -> 自动重新拉起；
  - 内存超过阈值 -> 主动温和重启自愈（在 RADAR_PRE_LEAK 触发前先处理）；
  - 用户在托盘里主动"退出" -> 主程序写 .axi_stop 标记，看门狗据此停止，
    不再拉起（尊重用户的退出操作）。

命令行：
    pythonw axi_guard.py            # 正常常驻（由 _guard_launch.py 以 breakaway 启动）
    python  axi_guard.py --status   # 打印当前状态与最近日志
    python  axi_guard.py --stop     # 请求看门狗与主程序一起停止（写标记）
"""
import os
import sys
import time
import json
import signal
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "axi_guard.log"
STOP_FLAG = HERE / ".axi_stop"
STATE = HERE / ".axi_guard_state.json"

CHECK_INTERVAL = 6.0        # 监控轮询间隔（秒）
BOOT_DELAY = 4.0            # 首次拉起主程序前等桌面就绪，修复开机破面/无漫画框
MEM_LIMIT_MB = 5000.0       # 暂不按内存重启：模型映射内存会被误判为泄漏；仅每 30 秒记录趋势
MEM_GRACE = 2               # 连续 N 次超阈值才重启，避免瞬时抖动误判
RESTART_BACKOFF = 5.0       # 频繁退出时的退避，防止重启风暴
MAX_RESTARTS_WINDOW = 5     # 时间窗内最大重启次数
RESTART_WINDOW = 120.0      # 重启统计时间窗（秒）


def _log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


def _write_state(obj):
    try:
        STATE.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _fmt_dur(sec):
    if sec < 60:
        return "%.0f秒" % sec
    if sec < 3600:
        return "%.1f分" % (sec / 60)
    return "%.1f时" % (sec / 3600)


def _python_exe():
    """选一个能跑主程序的解释器（复用 autostart 的选择逻辑）。"""
    try:
        import autostart
        exe = Path(autostart.pick_python())
        if os.name == "nt" and exe.name.lower() == "python.exe":
            pw = exe.with_name("pythonw.exe")
            if pw.exists():
                return pw
        return exe
    except Exception:
        return Path(sys.executable)


def _rss_mb(proc):
    try:
        import psutil
        return psutil.Process(proc.pid).memory_info().rss / 1024.0 / 1024.0
    except Exception:
        return None


# 重定向句柄必须长期持有：Windows 上若父进程关闭了用于 stdout/stderr 的
# 文件对象，子进程后续写入会失败，表现为启动几秒后以退出码 5 结束。
_KEEP_HANDLES = []


def _spawn_child():
    """直接启动 main.py（不走 _boot.py 的 runpy，避免重复加载状态残留）。
    桌面就绪延迟由看门狗首次启动时的 1 秒 + 主程序自身加载时间提供。
    """
    script = HERE / "main.py"
    # 每次 spawn 用独立日志文件，避免多实例输出混淆，便于定位重启失败
    stamp = time.strftime("%H%M%S")
    out = open(HERE / ("axi_main_out_%s.log" % stamp), "a", encoding="utf-8")
    err = open(HERE / ("axi_main_err_%s.log" % stamp), "a", encoding="utf-8")
    _KEEP_HANDLES.append((out, err))  # 持久持有，防止 GC 关闭句柄
    kwargs = dict(cwd=str(HERE), stdout=out, stderr=err, close_fds=True)
    # 用 python.exe + CREATE_NO_WINDOW：不弹黑框，但标准句柄正常，
    # 避免 pythonw.exe 在被 Popen 嵌套启动时出现的退出码 5 问题。
    py_exe = Path(_python_exe())
    if os.name == "nt" and py_exe.name.lower() == "pythonw.exe":
        py_exe = py_exe.with_name("python.exe")
    if os.name == "nt":
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        CREATE_BREAKAWAY_FROM_JOB = 0x01000000
        CREATE_NO_WINDOW = 0x08000000
        kwargs["creationflags"] = (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP |
                                   CREATE_BREAKAWAY_FROM_JOB | CREATE_NO_WINDOW)
    else:
        # macOS/Linux：脱离当前会话，关掉终端或父进程退出时不会被 SIGHUP 带走。
        kwargs["start_new_session"] = True
    return subprocess.Popen([str(py_exe), str(script)], **kwargs)


def request_stop():
    STOP_FLAG.write_text(str(int(time.time())), encoding="utf-8")
    _log("收到停止请求，写 .axi_stop 标记")


def status():
    st = {}
    if STATE.exists():
        try:
            st = json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            pass
    print("看门狗状态:", json.dumps(st, ensure_ascii=False))
    print("停止标记:", "存在" if STOP_FLAG.exists() else "无")
    if LOG.exists():
        lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()
        print("--- 最近日志 (%s) ---" % LOG.name)
        for ln in lines[-25:]:
            print(ln)


def run():
    if STOP_FLAG.exists():
        # 首次启动时残留的旧标记：仅当很新才遵守，否则清掉重新开始
        try:
            ts = float(STOP_FLAG.read_text(encoding="utf-8").strip())
            if time.time() - ts < 30:
                STOP_FLAG.unlink(missing_ok=True)
        except Exception:
            STOP_FLAG.unlink(missing_ok=True)

    _log("=" * 56)
    _log("看门狗启动 pid=%d  内存阈值=%.0fMB  轮询=%.1fs" % (
        os.getpid(), MEM_LIMIT_MB, CHECK_INTERVAL))

    child = None
    started_at = 0.0
    mem_over = 0
    restart_times = []
    fast_deaths = 0  # 连续短命退出次数；过多则由外层重建看门狗进程
    last_wall = time.time()
    first_spawn = True   # 首次启动才等 4 秒桌面就绪，重启走快速路径
    last_hb = 0.0        # 状态心跳时间戳
    last_mem_log = 0.0   # 内存趋势日志时间戳

    try:
        while True:
            # 休眠唤醒检测：系统时钟跳变超过 60 秒时记录（用于排查闪退诱因），
            # 并用 monotonic 时钟接续，避免误判运行时长。
            wall = time.time()
            if abs(wall - last_wall) > 60:
                _log("系统时钟跳变 %.1f 分钟（疑似休眠唤醒），继续监控" % (
                    abs(wall - last_wall) / 60))
            last_wall = wall

            # 用户请求停止？
            if STOP_FLAG.exists():
                _log("检测到 .axi_stop，停止看门狗与子进程")
                if child and child.poll() is None:
                    try:
                        child.terminate()
                    except Exception:
                        pass
                break

            if child is None:
                # 重启频率保护
                now = time.time()
                restart_times = [t for t in restart_times if now - t < RESTART_WINDOW]
                if len(restart_times) >= MAX_RESTARTS_WINDOW:
                    _log("重启过于频繁（%d次/%s），退避 %.0fs" % (
                        len(restart_times), _fmt_dur(RESTART_WINDOW), RESTART_BACKOFF))
                    time.sleep(RESTART_BACKOFF)
                    continue
                # 首次启动等桌面就绪 4 秒（修复开机破面/无漫画框）；
                # 后续异常重启走快速路径（1秒），避免启动期失败。
                time.sleep(BOOT_DELAY if first_spawn else 1.0)
                first_spawn = False
                child = _spawn_child()
                started_at = time.time()
                restart_times.append(started_at)
                mem_over = 0
                _log("拉起主程序 pid=%d" % child.pid)
                _write_state({"guard_pid": os.getpid(), "child_pid": child.pid,
                              "started_at": started_at, "alive": True})
                continue

            rc = child.poll()
            if rc is not None:
                uptime = time.time() - started_at
                reason = "用户主动退出" if rc == 0 else "异常退出"
                _log("主程序消失: pid=%d 退出码=%s 判定=%s 运行时长=%s" % (
                    child.pid, rc, reason, _fmt_dur(uptime)))
                # 短命进程 dump 子进程日志，便于定位启动期失败
                if uptime < 12:
                    for lf in ("axi_main_out.log", "axi_main_err.log"):
                        try:
                            txt = (HERE / lf).read_text(encoding="utf-8", errors="replace")
                            tail = txt.strip().splitlines()[-6:]
                            if tail:
                                _log("  %s 尾部: %s" % (lf, " | ".join(tail)))
                        except Exception:
                            pass
                # 显式 wait 回收进程句柄，避免僵尸 Popen 影响下一次 spawn
                try:
                    child.wait(timeout=2)
                except Exception:
                    pass
                child = None
                _write_state({"guard_pid": os.getpid(), "child_pid": None,
                              "last_exit_code": rc, "last_uptime": uptime, "alive": False})
                # 连续短命退出（启动期失败）累计到阈值：本看门狗进程主动退出，
                # 由外层 _guard_launch.py 用全新进程重建（冷启动必成功）。
                if uptime < 12:
                    fast_deaths += 1
                    if fast_deaths >= 3:
                        _log("连续 %d 次启动期失败，交还外层重建看门狗" % fast_deaths)
                        return 2
                else:
                    fast_deaths = 0
                # 退出码0也可能是崩溃前的正常返回，仍拉起；只有 .axi_stop 才真正停
                time.sleep(1.0)
                continue

            # 内存监控
            mb = _rss_mb(child)
            if mb is not None and mb > MEM_LIMIT_MB:
                mem_over += 1
                _log("主程序内存 %.0fMB 超阈值（%d/%d）" % (mb, mem_over, MEM_GRACE))
                if mem_over >= MEM_GRACE:
                    uptime = time.time() - started_at
                    _log("内存持续过高，温和重启自愈：pid=%d 已运行 %s" % (
                        child.pid, _fmt_dur(uptime)))
                    try:
                        child.terminate()
                    except Exception:
                        pass
                    try:
                        child.wait(timeout=8)
                    except Exception:
                        try:
                            child.kill()
                        except Exception:
                            pass
                    child = None
                    mem_over = 0
                    time.sleep(1.0)
                    continue
            elif mem_over:
                mem_over = 0

            # 心跳：每 15 秒刷新状态文件。进程被外部强杀时不会再更新，
            # 下次排查看 last_seen 就能区分"应用自己退出"和"被会话/系统杀掉"。
            now_hb = time.time()
            if now_hb - last_hb >= 15.0:
                _write_state({
                    "guard_pid": os.getpid(),
                    "child_pid": child.pid,
                    "started_at": started_at,
                    "alive": child.poll() is None,
                    "last_seen": now_hb,
                    "rss_mb": mb,
                    "memory_limit_mb": MEM_LIMIT_MB,
                })
                last_hb = now_hb

            if now_hb - last_mem_log >= 30.0:
                _log("心跳 主程序 pid=%d 内存=%s 运行=%s" % (
                    child.pid,
                    ("%.0fMB" % mb) if mb is not None else "未知",
                    _fmt_dur(time.time() - started_at)))
                last_mem_log = now_hb

            time.sleep(CHECK_INTERVAL)
    finally:
        # 不删除 .axi_stop：外层 _guard_launch.py 需要据此判断用户是否真的要停止。
        _log("看门狗退出")


def _main():
    args = sys.argv[1:]
    if "--status" in args:
        status()
        return 0
    if "--stop" in args:
        request_stop()
        return 0
    run()
    return 0


if __name__ == "__main__":
    sys.exit(_main())
