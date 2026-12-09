"""Read-only environment report for the AXI desktop pet.

Safe to run anywhere: it writes nothing, downloads nothing, installs nothing.
Exit codes are stable so an installer agent can branch on them.

  0 = ready (python 3.11, writable folder, enough disk)
  1 = Python 3.11 (64-bit) not found
  2 = Ollama not found
  3 = not enough free disk (< 3 GB)
  4 = cannot reach GitHub / Ollama registry (offline install still possible
      when the three speech models and the chat model are already present)
  5 = install folder is not writable

Run: python doctor.py
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
NEED_GB = 3.0
MODEL_LIGHT = 'qwen2.5:0.5b'
MODEL_NORMAL = 'qwen2.5:1.5b'


def free_gb(path: Path) -> float:
    try:
        usage = shutil.disk_usage(str(path))
        return usage.free / (1024 ** 3)
    except OSError:
        return 0.0


def python_candidates():
    seen = []
    if sys.version_info[:2] == (3, 11):
        seen.append(sys.executable)
    for name in ('py', 'python3.11', 'python3', 'python'):
        exe = shutil.which(name)
        if exe:
            seen.append(exe)
    local = os.environ.get('LOCALAPPDATA')
    if local:
        seen.append(str(Path(local) / 'Programs' / 'Python' / 'Python311' / 'python.exe'))
    seen += ['/usr/local/bin/python3.11', '/opt/homebrew/bin/python3.11', '/usr/bin/python3.11']
    out, uniq = [], set()
    for exe in seen:
        if exe and exe not in uniq and Path(exe).exists():
            uniq.add(exe)
            out.append(exe)
    return out


def find_python311():
    for exe in python_candidates():
        if Path(exe).name.lower().startswith('py'):
            code = 'import sys;print(sys.version_info[:2])'
            try:
                r = subprocess.run([exe, '-3.11', '-c', code], capture_output=True, text=True, timeout=20)
                if r.returncode == 0 and '(3, 11)' in r.stdout:
                    base = subprocess.run([exe, '-3.11', '-c', 'import sys;print(sys.executable)'],
                                          capture_output=True, text=True, timeout=20)
                    if base.returncode == 0:
                        return base.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                pass
            continue
        try:
            r = subprocess.run([exe, '-c', 'import sys;print(sys.version_info[:2])'],
                               capture_output=True, text=True, timeout=20)
            if r.returncode == 0 and '(3, 11)' in r.stdout:
                return exe
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def ollama_path():
    exe = shutil.which('ollama')
    if exe:
        return exe
    candidates = [Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Ollama' / 'ollama.exe',
                  Path('/Applications/Ollama.app/Contents/Resources/ollama'),
                  Path('/usr/local/bin/ollama'), Path('/opt/homebrew/bin/ollama')]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def port_open(port=11434):
    with socket.socket() as s:
        s.settimeout(1.2)
        return s.connect_ex(('127.0.0.1', port)) == 0


def models(ollama):
    if not ollama:
        return []
    try:
        r = subprocess.run([ollama, 'list'], capture_output=True, text=True, timeout=20)
        return [line.split()[0] for line in r.stdout.splitlines()[1:] if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return []


def reachable(url, timeout=8):
    for method in ('HEAD', 'GET'):
        try:
            req = urllib.request.Request(url, method=method, headers={'User-Agent': 'axi-doctor', 'Range': 'bytes=0-0'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                r.read(1)
                return True
        except Exception:
            continue
    return False


def reachable_any(urls):
    return any(reachable(u) for u in urls)


def main() -> int:
    print('AXI doctor — 只做检查，不修改任何东西')
    print('platform :', sys.platform, '| 64bit:', sys.maxsize > 2 ** 32)
    print('folder   :', BASE)

    code = 0
    py = find_python311()
    print('python311:', py or 'NOT FOUND')
    if not py:
        print('  fix: install Python 3.11 (64-bit) and tick "Add python.exe to PATH"')
        print('       https://www.python.org/downloads/release/python-3119/')
        code = code or 1

    ol = ollama_path()
    print('ollama   :', ol or 'NOT FOUND')
    if not ol:
        print('  fix: install Ollama from https://ollama.com/download (no admin needed on macOS)')
        code = code or 2
    else:
        print('  service :', 'listening' if port_open() else 'not running (launcher starts it)')
        print('  models  :', ', '.join(models(ol)) or '(none yet)')

    free = free_gb(BASE)
    print('disk free: %.1f GB' % free)
    if free < NEED_GB:
        print('  fix: free at least %.1f GB (venv + deps + models)' % NEED_GB)
        code = code or 3

    writable = os.access(str(BASE), os.W_OK)
    print('writable :', writable)
    if not writable:
        print('  fix: unzip to a normal folder such as D:\\AXI — not C:\\Program Files')
        code = code or 5

    net_gh = reachable_any(['https://api.github.com', 'https://github.com', 'https://gh-proxy.com'])
    net_ol = reachable_any(['https://registry.ollama.ai/v2/', 'https://ollama.com'])
    speech = list((BASE / 'models' / 'downloads').glob('*.tar.bz2')) if (BASE / 'models' / 'downloads').is_dir() else []
    have_model = bool(models(ol))
    print('network  : github=%s ollama=%s | speech packs on disk=%d' % (net_gh, net_ol, len(speech)))
    if not (net_gh or net_ol) and not (have_model and len(speech) >= 3):
        print('  fix: network is needed for the first install (model + 3 speech packs)')
        code = code or 4
    elif not (net_gh or net_ol):
        print('  note: currently offline, but model and speech packs are already present')

    print('DOCTOR: ' + ('OK' if code == 0 else 'FAIL code=%d' % code))
    return code


if __name__ == '__main__':
    sys.exit(main())
