# -*- coding: utf-8 -*-
"""音乐播放检测。

只做「是不是正在放音乐」的判断，不碰音频内容：
1. Windows 下扫描已安装的播放器进程（QQ音乐 / 网易云 / Spotify / iTunes ...）；
2. 用进程的 CPU 时间增量区分「播放中」和「开着但暂停」；
3. 浏览器页面（YouTube / B站 / 网页播放器）用窗口标题关键词补充识别。

没有 psutil 时退化为 tasklist 进程名扫描（只判断是否开着播放器）。
"""
import os
import subprocess
import time

try:
    import psutil
except ImportError:
    psutil = None

PLAYER_NAMES = (
    "qqmusic", "cloudmusic", "spotify", "itunes", "foobar2000", "foobar",
    "winamp", "aimp", "kugou", "kuwo", "tidal", "deezer", "pandora",
    "applemusic", "music.exe", "wmplayer", "groove", "vlc", "potplayer",
    "mcplayer", "neteasecloudmusic", "qqmusichd", "网易云音乐", "qq音乐",
)
BROWSER_NAMES = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe")
TITLE_HINTS = (
    "youtube", "bilibili", "b站", "网易云音乐", "qq音乐", "spotify",
    "music", "音乐", "歌曲", "播放", "player", "soundcloud", "podcast",
)
TITLE_MUTE = ("暂停", "已暂停", "paused", "stopped")


def _norm(text):
    return str(text or "").lower().replace(" ", "")


def _window_titles():
    """用 tasklist /V 取窗口标题；频率低（默认 2 秒一次），开销可接受。"""
    if os.name != "nt":
        return ()
    try:
        out = subprocess.run(["tasklist", "/V", "/FO", "CSV", "/NH"],
                             capture_output=True, timeout=2)
        text = out.stdout.decode("gbk", "ignore")
        titles = []
        for line in text.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) >= 2:
                titles.append(parts[-1])
        return tuple(titles)
    except Exception:
        return ()


class MusicDetector:
    """每调用 update() 做一次采样；playing 表示当前检测到音乐。"""

    def __init__(self, cfg=None):
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", True))
        self.mode = str(cfg.get("mode", "auto")).lower()
        self.hold = max(0.2, float(cfg.get("hold_seconds", 1.5)))
        self.release = max(0.2, float(cfg.get("release_seconds", 4.0)))
        self.cpu_threshold = max(0.0, float(cfg.get("cpu_threshold", 0.002)))
        self.require_cpu = bool(cfg.get("require_cpu", True))
        self.extra_apps = tuple(_norm(x) for x in (cfg.get("apps") or []) if x)
        self.extra_titles = tuple(_norm(x) for x in (cfg.get("title_keywords") or []) if x)
        self._last = 0.0
        self._cpu_base = {}
        self._on_since = None
        self._off_since = None
        self.playing = False
        self.reason = "idle"

    def reset(self):
        self._cpu_base.clear()
        self._on_since = None
        self._off_since = None
        self.playing = False
        self.reason = "idle"

    def update(self, now=None):
        now = time.monotonic() if now is None else now
        if not self.enabled or self.mode == "off":
            self.playing = False
            self.reason = "disabled"
            return False
        # 采样间隔：CPU 增量需要至少 0.7 秒才有意义；窗口标题也不要每帧拉。
        if now - self._last < 0.8:
            return self.playing
        elapsed = max(0.05, now - self._last)
        self._last = now

        candidates = {}
        titles = ()
        if psutil is not None:
            try:
                for proc in psutil.process_iter(["pid", "name"]):
                    name = _norm(proc.info.get("name"))
                    if self._hit_name(name):
                        candidates[proc.info["pid"]] = proc
            except Exception:
                candidates = {}
        else:
            try:
                out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                                     capture_output=True, timeout=2)
                text = out.stdout.decode("gbk", "ignore")
                for line in text.splitlines():
                    name = _norm(line.split('","')[0].strip('"'))
                    if self._hit_name(name):
                        candidates[hash(name)] = name
            except Exception:
                pass

        cpu = 0.0
        if psutil is not None and candidates:
            current = {}
            for pid, proc in candidates.items():
                try:
                    t = proc.cpu_times()
                    current[pid] = t.user + t.system
                except Exception:
                    continue
            for pid, value in current.items():
                if pid in self._cpu_base:
                    cpu += max(0.0, value - self._cpu_base[pid]) / elapsed
            self._cpu_base = current

        active = False
        reason = "idle"
        if candidates:
            if not self.require_cpu or self.mode == "apps" or cpu >= self.cpu_threshold:
                active = True
                reason = "app cpu=%.4f" % cpu
            else:
                reason = "app idle cpu=%.4f" % cpu

        if self.mode in ("auto", "title") and not active:
            titles = _window_titles()
            for title in titles:
                low = _norm(title)
                if any(k in low for k in TITLE_MUTE):
                    continue
                if any(k in low for k in self.extra_titles) or any(k in low for k in TITLE_HINTS):
                    active = True
                    reason = "title " + title[:40]
                    break

        # 防抖：开/关都要持续一小段时间，避免切歌瞬间动画抽搐。
        if active:
            self._off_since = None
            if self._on_since is None:
                self._on_since = now
            if now - self._on_since >= self.hold:
                self.playing = True
        else:
            self._on_since = None
            if self._off_since is None:
                self._off_since = now
            if now - self._off_since >= self.release:
                self.playing = False
        self.reason = reason + (" playing" if self.playing else "")
        return self.playing

    def _hit_name(self, name):
        if not name:
            return False
        return any(key in name for key in PLAYER_NAMES + self.extra_apps)
