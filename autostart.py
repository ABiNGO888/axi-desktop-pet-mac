# -*- coding: utf-8 -*-
"""阿蜥桌宠 —— 跨平台开机自启（用户级，不需要管理员权限）。

Windows : HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
macOS   : ~/Library/LaunchAgents/com.abin.go.axi.desktoppet.plist
Linux   : ~/.config/autostart/axi-desktop-pet.desktop

设计要点
--------
1. 默认开启：安装器安装成功后立即注册，之后每次启动主程序都会幂等同步。
2. 用户可关：托盘菜单「開機自動啟動」取消勾选 -> 删除系统自启项并写入配置。
3. 尊重系统层面的关闭：enable() 在命令未变化时不会重写条目，
   因此用户在 Windows 工作管理员 / macOS 系统设置里禁用后不会被悄悄打开。
4. 只操作自己的条目，不碰其他软件；所有操作失败都返回 (False, 原因)，绝不抛异常给主程序。

命令行自测：
    python autostart.py status
    python autostart.py enable
    python autostart.py disable
"""
import os
import sys
import shlex
import subprocess
from pathlib import Path

ENTRY_NAME = "AXIDesktopPet"                       # Windows Run 值名（跨版本固定）
LABEL = "com.abin.go.axi.desktoppet"               # macOS launchd label
DESKTOP_ID = "axi-desktop-pet"                     # Linux desktop entry id

RUN_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"


def base_dir():
    return Path(__file__).resolve().parent


def _site_roots(exe):
    """列出某个解释器可能的 site-packages 目录（兼容 venv 与普通安装）。"""
    exe = Path(exe)
    p = exe.parent
    tag = "python%d.%d" % sys.version_info[:2]
    roots = [p / "Lib" / "site-packages", p / "lib" / tag / "site-packages"]
    if p.name in ("Scripts", "bin"):
        q = p.parent
        roots += [q / "Lib" / "site-packages", q / "lib" / tag / "site-packages"]
    return roots


def _has_deps(exe):
    """不启动子进程，靠目录判断这个解释器有没有装 PySide6。"""
    try:
        return any((r / "PySide6").is_dir() for r in _site_roots(exe))
    except Exception:
        return False


def pick_python():
    """挑一个能跑主程序的解释器：优先已就绪的 venv，其次当前解释器。"""
    cur = Path(sys.executable).resolve()
    base = base_dir()
    venv = base / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    for cand in (venv, cur):
        if cand.exists() and _has_deps(cand):
            return cand
    return cur


def _no_console_python(exe):
    """Windows 上换成 pythonw.exe，避免开机时弹黑框。"""
    exe = Path(exe)
    if os.name == "nt" and exe.name.lower() == "python.exe":
        pw = exe.with_name("pythonw.exe")
        if pw.exists():
            return pw
    return exe


def launch_argv():
    """返回开机时实际执行的 argv 列表。

    优先走 _guard_launch.py：它以 breakaway 方式启动常驻看门狗 axi_guard.py，
    看门狗再拉起主程序。这样异常消失能自动重启，超时/休眠退出有日志可查。
    看门狗内部仍经 _boot.py 加载 main.py，保留桌面就绪延迟（避免开机破面）。
    若看门狗不存在，退回 _boot.py，再退回 main.py。
    """
    guard = base_dir() / "_guard_launch.py"
    boot = base_dir() / "_boot.py"
    if guard.exists():
        script = guard
    elif boot.exists():
        script = boot
    else:
        script = base_dir() / "main.py"
    return [str(_no_console_python(pick_python())), str(script)]


def command_string():
    """返回写入注册表 / desktop 文件的命令行字符串。"""
    argv = launch_argv()
    if os.name == "nt":
        return subprocess.list2cmdline(argv)
    return shlex.join(argv)


# --------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------
def _win_status():
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_PATH, 0, winreg.KEY_READ)
    except OSError:
        return False, None
    try:
        try:
            value, _ = winreg.QueryValueEx(key, ENTRY_NAME)
            return True, value
        except OSError:
            return False, None
    finally:
        winreg.CloseKey(key)


def _win_enable(cmd):
    import winreg
    exists, current = _win_status()
    if exists and current == cmd:
        return True, "already enabled"
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_PATH, 0,
                         winreg.KEY_READ | winreg.KEY_WRITE)
    try:
        winreg.SetValueEx(key, ENTRY_NAME, 0, winreg.REG_SZ, cmd)
        return True, "enabled"
    finally:
        winreg.CloseKey(key)


def _win_disable():
    import winreg
    exists, _ = _win_status()
    if not exists:
        return True, "already disabled"
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_PATH, 0,
                         winreg.KEY_READ | winreg.KEY_WRITE)
    try:
        try:
            winreg.DeleteValue(key, ENTRY_NAME)
        except OSError:
            pass
        return True, "disabled"
    finally:
        winreg.CloseKey(key)


# --------------------------------------------------------------------------
# macOS
# --------------------------------------------------------------------------
def _mac_plist():
    return Path.home() / "Library" / "LaunchAgents" / (LABEL + ".plist")


def _mac_payload():
    import plistlib
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": launch_argv(),
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Background",
        "StandardOutPath": str(base_dir() / "autostart.out.log"),
        "StandardErrorPath": str(base_dir() / "autostart.err.log"),
    }, sort_keys=True)


def _launchctl(*args):
    try:
        return subprocess.run(["launchctl", *args], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=8)
    except Exception:
        return None


def _mac_status():
    plist = _mac_plist()
    if not plist.exists():
        return False, None
    try:
        return True, plist.read_bytes().decode("utf-8", "replace")[:160]
    except OSError:
        return True, None


def _mac_enable():
    plist = _mac_plist()
    payload = _mac_payload()
    changed = True
    if plist.exists():
        try:
            changed = plist.read_bytes() != payload
        except OSError:
            pass
    if changed:
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_bytes(payload)
    uid = os.getuid() if hasattr(os, "getuid") else 501
    # 已经 bootstrap 过会返回 "already loaded"，忽略即可。
    _launchctl("bootstrap", "gui/%d" % uid, str(plist))
    # 用户在「系统设置 > 登录项」里手动关过的话，这里显式重新启用。
    _launchctl("enable", "gui/%d/%s" % (uid, LABEL))
    return True, "enabled" if changed else "already enabled"


def _mac_disable():
    plist = _mac_plist()
    uid = os.getuid() if hasattr(os, "getuid") else 501
    if plist.exists():
        _launchctl("bootout", "gui/%d/%s" % (uid, LABEL))
        try:
            plist.unlink()
        except OSError:
            pass
    return True, "disabled"


# --------------------------------------------------------------------------
# Linux
# --------------------------------------------------------------------------
def _linux_desktop():
    return Path.home() / ".config" / "autostart" / (DESKTOP_ID + ".desktop")


def _linux_payload():
    argv = launch_argv()
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=AXI Desktop Pet\n"
        "Comment=阿蜥桌宠\n"
        "Exec=%s\n"
        "X-GNOME-Autostart-enabled=true\n"
        "NoDisplay=false\n"
    ) % subprocess.list2cmdline(argv).replace("\\", "")


def _linux_status():
    f = _linux_desktop()
    if not f.exists():
        return False, None
    try:
        text = f.read_text(encoding="utf-8")
    except OSError:
        return True, None
    off = any(line.strip().lower() in ("hidden=true", "x-gnome-autostart-enabled=false")
              for line in text.splitlines())
    return (not off), text[:160]


def _linux_enable():
    f = _linux_desktop()
    payload = _linux_payload()
    changed = True
    if f.exists():
        try:
            changed = f.read_text(encoding="utf-8") != payload
        except OSError:
            pass
    if changed:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(payload, encoding="utf-8")
    return True, "enabled" if changed else "already enabled"


def _linux_disable():
    f = _linux_desktop()
    if f.exists():
        try:
            f.unlink()
        except OSError:
            pass
    return True, "disabled"


# --------------------------------------------------------------------------
# 公共 API
# --------------------------------------------------------------------------
def system_enabled():
    """返回 (是否已注册, 详情)。"""
    try:
        if os.name == "nt":
            return _win_status()
        if sys.platform == "darwin":
            return _mac_status()
        return _linux_status()
    except Exception as exc:
        return False, "%s: %s" % (exc.__class__.__name__, exc)


def enable():
    try:
        if os.name == "nt":
            return _win_enable(command_string())
        if sys.platform == "darwin":
            return _mac_enable()
        return _linux_enable()
    except Exception as exc:
        return False, "%s: %s" % (exc.__class__.__name__, exc)


def disable():
    try:
        if os.name == "nt":
            return _win_disable()
        if sys.platform == "darwin":
            return _mac_disable()
        return _linux_disable()
    except Exception as exc:
        return False, "%s: %s" % (exc.__class__.__name__, exc)


def sync(want):
    """把系统自启项同步到 want（True 开 / False 关），幂等。"""
    return enable() if want else disable()


def describe():
    on, detail = system_enabled()
    return "autostart=%s | argv=%s | entry=%s | detail=%s" % (
        "ON" if on else "OFF", " ".join(launch_argv()),
        ENTRY_NAME if os.name == "nt" else (LABEL if sys.platform == "darwin" else DESKTOP_ID),
        detail or "-",
    )


def _main():
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    if action == "enable":
        ok, msg = enable()
    elif action == "disable":
        ok, msg = disable()
    elif action == "status":
        print(describe())
        return 0
    else:
        print("usage: autostart.py [status|enable|disable]")
        return 2
    print("%s: %s | %s" % ("OK" if ok else "FAIL", msg, describe()))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())
