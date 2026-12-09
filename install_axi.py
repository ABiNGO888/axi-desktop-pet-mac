"""One-command, idempotent installer for the AXI desktop pet.

Designed to be executed by another AI agent: every step prints a machine-readable
line, nothing is interactive, and the final line is either

    RESULT: OK                 (the pet is running and its MCP server answers)
    RESULT: FAIL:<reason>      (with the exact log tail above it)

It never deletes user files, never touches an existing config.json beyond choosing
the chat model for --light, and can be re-run safely.

Usage
  python install_axi.py                 # light model (0.5b, ~0.4 GB), then launch
  python install_axi.py --normal        # default model (1.5b, ~1.0 GB)
  python install_axi.py --verify-only   # only check an existing install
  python install_axi.py --no-launch     # prepare, do not start the GUI
  python install_axi.py --timeout 3600  # seconds to wait for the first heartbeat
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import doctor  # noqa: E402  (same folder, read-only helpers)
import autostart  # noqa: E402  (user-level boot autostart, no admin needed)

HEARTBEAT = BASE / 'task_notifications' / 'desktop_heartbeat.json'
LOG = BASE / 'install_log.txt'
VERSION = '2.6.17'


def say(step, text):
    print('[STEP %s] %s' % (step, text), flush=True)


def heartbeat():
    try:
        data = json.loads(HEARTBEAT.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data


def alive():
    hb = heartbeat()
    return bool(hb) and hb.get('version') == VERSION and (time.time() - hb.get('at', 0)) <= 8


def configure_autostart():
    """安装成功后默认开启开机自启；用户显式关掉过则尊重其选择。"""
    try:
        cfg = json.loads((BASE / 'config.json').read_text(encoding='utf-8'))
        want = bool(cfg.get('autostart', {}).get('enabled', True))
    except Exception:
        want = True
    ok, msg = autostart.sync(want)
    say('autostart', ('enabled' if want else 'disabled') if ok else ('failed: ' + msg))
    return ok


def tail(lines=25):
    try:
        rows = [l.rstrip() for l in LOG.read_text(encoding='utf-8', errors='replace').splitlines() if l.strip()]
    except OSError:
        return []
    return rows[-lines:]


def probe_mcp(py):
    """Ask our own stdio server for its tool list; this proves the packaged server runs."""
    try:
        import agent_guide
        agent_guide.probe(py, BASE)
        return True, '3/3 tools'
    except Exception as exc:
        return False, (str(exc) or exc.__class__.__name__)[:200]


def verify(py):
    ok = alive()
    print('heartbeat:', 'alive v%s' % VERSION if ok else 'not running / stale', flush=True)
    if not ok:
        return False
    ok_mcp, detail = probe_mcp(py)
    print('mcp probe:', detail, flush=True)
    return ok_mcp


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--light', action='store_true', help='use qwen2.5:0.5b (~0.4 GB)')
    ap.add_argument('--normal', action='store_true', help='use qwen2.5:1.5b (~1.0 GB)')
    ap.add_argument('--verify-only', action='store_true')
    ap.add_argument('--no-launch', action='store_true')
    ap.add_argument('--timeout', type=int, default=2400)
    args = ap.parse_args()

    print('AXI installer %s | folder %s' % (VERSION, BASE), flush=True)
    py = doctor.find_python311()
    if not py:
        print('installer: Python 3.11 (64-bit) is required', flush=True)
        print('RESULT: FAIL:python311-missing', flush=True)
        return 1
    print('python:', py, flush=True)

    if args.verify_only:
        if verify(py):
            print('RESULT: OK', flush=True)
            return 0
        print('RESULT: FAIL:not-running', flush=True)
        return 4

    if alive():
        say('1/4', 'already running — nothing to install')
        configure_autostart()
        print('RESULT: OK', flush=True)
        return 0

    code = doctor.main()
    if code in (1, 3, 5, 2):
        print('RESULT: FAIL:doctor-%d' % code, flush=True)
        return code

    mode = [] if args.normal else ['--light']
    say('2/4', 'starting launcher (venv + dependencies + models); log -> %s' % LOG.name)
    if args.no_launch:
        say('3/4', 'launcher skipped (--no-launch)')
        print('RESULT: OK:prepared', flush=True)
        return 0

    creation = 0
    if os.name == 'nt':
        creation = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    log = open(LOG, 'w', encoding='utf-8')
    proc = subprocess.Popen([py, str(BASE / 'launch.py'), *mode], cwd=BASE,
                            stdout=log, stderr=subprocess.STDOUT, creationflags=creation)

    say('3/4', 'waiting for first heartbeat (up to %ds)' % args.timeout)
    started = time.time()
    last_note = 0.0
    while time.time() - started < args.timeout:
        if alive():
            time.sleep(2)
            ok_mcp, detail = probe_mcp(py)
            say('4/4', 'pet is running; MCP probe: %s' % detail)
            if not ok_mcp:
                print('RESULT: FAIL:mcp-probe', flush=True)
                return 5
            configure_autostart()
            print('RESULT: OK', flush=True)
            print('next: open the 連動 wizard in the tray menu and pick your Agent', flush=True)
            return 0
        if proc.poll() is not None:
            print('launcher exited with code %s' % proc.returncode, flush=True)
            for row in tail():
                print('  | ' + row, flush=True)
            print('RESULT: FAIL:launcher-%s' % proc.returncode, flush=True)
            return 3
        now = time.time()
        if now - last_note > 20:
            rows = tail(2)
            print('[wait] %ds  %s' % (int(now - started), rows[-1] if rows else 'no log yet'), flush=True)
            last_note = now
        time.sleep(3)

    for row in tail():
        print('  | ' + row, flush=True)
    print('RESULT: FAIL:timeout', flush=True)
    return 4


if __name__ == '__main__':
    sys.exit(main())
