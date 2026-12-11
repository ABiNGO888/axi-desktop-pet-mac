# -*- coding: utf-8 -*-
"""音乐播放检测。

优先用 Windows 音频会话（系统混音器的每进程输出电平）判断「现在真的有声音在放」：
- 读的是程序输出电平，不是麦克风，不需要录音权限；
- 音乐暂停 / 停止后电平归零，动画会立刻退出；
- 桌宠自己的 TTS 语音按 PID 排除，不会误触发。

音频会话不可用时退化为进程 CPU + 窗口标题判断。
"""
import os
import subprocess
import time

try:
    import psutil
except ImportError:
    psutil = None

try:
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
except Exception:
    AudioUtilities = None
    IAudioMeterInformation = None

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
        self.hold = max(0.2, float(cfg.get("hold_seconds", 1.0)))
        self.release = max(0.2, float(cfg.get("release_seconds", 1.5)))
        self.audio_enabled = bool(cfg.get("audio_enabled", True))
        self.audio_threshold = max(0.0005, float(cfg.get("audio_threshold", 0.004)))
        self._audio_failed = False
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

    def _audio_levels(self):
        """返回 [(pid, 输出电平), ...]；只读系统混音器，不录音。失败返回 None。"""
        if AudioUtilities is None or self._audio_failed:
            return None
        try:
            out = []
            me = os.getpid()
            for sess in AudioUtilities.GetAllSessions():
                pid = int(getattr(sess, "ProcessId", 0) or 0)
                if not pid or pid == me:      # 排除桌宠自己（TTS 语音）
                    continue
                try:
                    if int(getattr(sess, "State", 0)) != 1:   # ACTIVE
                        continue
                    meter = sess._ctl.QueryInterface(IAudioMeterInformation)
                    peak = float(meter.GetPeakValue())
                except Exception:
                    continue
                if peak > 0.0:
                    out.append((pid, peak))
            return out
        except Exception:
            self._audio_failed = True
            return None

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

        active = False
        reason = "idle"

        # 首选：系统音频会话电平。音乐一停，电平归零，动画马上退出。
        levels = None
        if self.audio_enabled and self.mode not in ("apps", "off"):
            levels = self._audio_levels()
        if levels is not None:
            loud = [(pid, peak) for pid, peak in levels if peak >= self.audio_threshold]
            if loud:
                pid, peak = max(loud, key=lambda item: item[1])
                active = True
                try:
                    pname = psutil.Process(pid).name() if psutil and pid else "?"
                except Exception:
                    pname = "?"
                reason = "audio %s(pid=%s) peak=%.4f" % (pname, pid, peak)
            else:
                reason = "audio silent peak=%.4f" % max([p for _, p in levels] or [0.0])
        else:
            # 回退：没有音频会话接口时，用进程 CPU + 窗口标题（旧逻辑）。
            candidates = {}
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

            if candidates:
                if not self.require_cpu or self.mode == "apps" or cpu >= self.cpu_threshold:
                    active = True
                    reason = "app cpu=%.4f" % cpu
                else:
                    reason = "app idle cpu=%.4f" % cpu

            if self.mode in ("auto", "title") and not active:
                for title in _window_titles():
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
