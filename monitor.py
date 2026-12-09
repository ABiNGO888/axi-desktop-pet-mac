# -*- coding: utf-8 -*-
"""全局键鼠监听：产出与 Clack-Clack 对齐的输入帧。

帧结构（GUI 侧 33ms 轮询 frame() 取快照）：
  keys:    当前按住的键 code 集合
  buttons: 按住鼠标键 MouseLeft/Middle/Right 集合
  cursor:  {x, y} 屏幕坐标
  pulses:  [{id, code, atMs}] 新近按下/点击/滚轮事件
监听线程只更新数据，GUI 主线程轮询，保证线程安全。
"""
import time
from collections import deque

import sys
try:
    from pynput import keyboard, mouse
except Exception:
    keyboard = mouse = None

# 功能键 name -> (code, 显示标签)
_SPECIAL = {
    "space": ("Space", "␣"),
    "enter": ("Enter", "↵"),
    "backspace": ("Backspace", "⌫"),
    "tab": ("Tab", "⇥"),
    "shift": ("Shift", "⇧"),
    "shift_l": ("ShiftLeft", "⇧"),
    "shift_r": ("ShiftRight", "⇧"),
    "ctrl": ("ControlLeft", "ctrl"),
    "ctrl_l": ("ControlLeft", "ctrl"),
    "ctrl_r": ("ControlRight", "ctrl"),
    "alt": ("AltLeft", "⌥"),
    "alt_l": ("AltLeft", "⌥"),
    "alt_r": ("AltRight", "⌥"),
    "cmd": ("MetaLeft", "⌘"),
    "cmd_l": ("MetaLeft", "⌘"),
    "cmd_r": ("MetaRight", "⌘"),
    "caps_lock": ("CapsLock", "⇪"),
    "esc": ("Escape", "esc"),
    "delete": ("Delete", "Del"),
    "up": ("ArrowUp", "↑"),
    "down": ("ArrowDown", "↓"),
    "left": ("ArrowLeft", "←"),
    "right": ("ArrowRight", "→"),
}

_MOUSE = ["MouseLeft", "MouseMiddle", "MouseRight"]
_BTN = {
    mouse.Button.left: "MouseLeft",
    mouse.Button.middle: "MouseMiddle",
    mouse.Button.right: "MouseRight",
} if mouse is not None else {}


def _normalize_key(key):
    """返回 (code, label)；不可识别返回 (None, None)。"""
    try:
        if hasattr(key, "name"):
            return _SPECIAL.get(key.name, (str(key.name), str(key.name).upper()))
        vk=getattr(key,"vk",None); ch=getattr(key,"char",None)
        physical={186:"Semicolon",187:"Equal",188:"Comma",189:"Minus",190:"Period",191:"Slash",192:"Backquote",219:"BracketLeft",220:"Backslash",221:"BracketRight",222:"Quote"}
        if vk is not None:
            if 65<=vk<=90: return "Key"+chr(vk),ch if ch and ch.isprintable() else chr(vk)
            if 48<=vk<=57: return "Digit"+chr(vk),ch if ch and ch.isprintable() else chr(vk)
            if vk in physical: return physical[vk],ch if ch and ch.isprintable() else physical[vk]
        if ch and ch.isprintable():
            if ch.isascii() and ch.isalpha(): return f"Key{ch.upper()}",ch
            if ch in "0123456789": return f"Digit{ch}",ch
            punctuation={chr(59):"Semicolon",chr(58):"Semicolon","=":"Equal","+":"Equal",",":"Comma","<":"Comma","-":"Minus","_":"Minus",".":"Period",">":"Period","/":"Slash","?":"Slash","`":"Backquote","~":"Backquote","[":"BracketLeft","{":"BracketLeft",chr(92):"Backslash","|":"Backslash","]":"BracketRight","}":"BracketRight",chr(39):"Quote",chr(34):"Quote"}
            if ch in punctuation: return punctuation[ch],ch
            if ch in "!@#$%^&*()": return "Digit"+"1234567890"["!@#$%^&*()".index(ch)],ch
            return ch,ch
        if vk is not None:return "KeyCode"+str(vk),"Key "+str(vk)
    except Exception:
        return None, None
    return None, None


class StateMonitor:
    def __init__(self, timeout=1.5):
        self.timeout = timeout
        self.held_keys = set()
        self.held_buttons = set()
        self.cursor = (0, 0)
        self.pulses = deque(maxlen=256)
        self._pulse_id = 0
        self.last_key = 0.0
        self.last_mouse = 0.0
        self._kb = None
        self._ms = None

    def start(self):
        # pynput Listener is a Thread: a stopped instance cannot be started again.
        if self.running:
            return
        self.stop()
        if keyboard is None or mouse is None:return
        try:
            self._kb = keyboard.Listener(on_press=self._on_key, on_release=self._on_key_up)
            self._ms = mouse.Listener(on_move=self._on_move, on_click=self._on_click, on_scroll=self._on_scroll)
            self._kb.start();self._ms.start()
        except Exception:
            self.stop()

    def stop(self):
        for listener in (self._kb, self._ms):
            if listener is not None and listener.running:
                listener.stop()
        self._kb = self._ms = None
        self.held_keys.clear()
        self.held_buttons.clear()
        self.pulses.clear()
        self.last_key = self.last_mouse = 0.0

    @property
    def running(self):
        return bool(self._kb and self._ms and self._kb.running and self._ms.running)

    def _pulse(self, code, label=None):
        self._pulse_id += 1
        self.pulses.append({"id": self._pulse_id, "code": code, "label": label,
                            "atMs": time.time() * 1000})

    def _on_key(self, key):
        code, label = _normalize_key(key)
        if code is None:
            return
        self.last_key = time.time()
        if code not in self.held_keys:
            self._pulse(code, label)
        self.held_keys.add(code)

    def _on_key_up(self, key):
        code, _ = _normalize_key(key)
        if code is not None:
            self.held_keys.discard(code)

    def _on_move(self, x, y):
        if x <= 1 and y <= 1:      # pynput 偶尔报 (0,0)，别当成真的移动
            return
        self.last_mouse = time.time()
        self.cursor = (x, y)

    def _on_click(self, x, y, button, pressed):
        self.last_mouse = time.time()
        self.cursor = (x, y)
        code = _BTN.get(button)
        if code is None:
            return
        if pressed:
            if code not in self.held_buttons:
                self._pulse(code)
            self.held_buttons.add(code)
        else:
            self.held_buttons.discard(code)

    def _on_scroll(self, x, y, dx, dy):
        self.last_mouse = time.time()
        self.cursor = (x, y)
        self._pulse("WheelUp" if dy > 0 else "WheelDown")

    def frame(self):
        """GUI 轮询取快照；复制集合避免跨线程修改；清理超时脉冲。"""
        now_ms = time.time() * 1000
        now = time.time()
        # 漏掉的 release 会让键一直「按住」：超过 1.5s 没新按键就自动释放
        if self.held_keys and now - self.last_key > 1.5:
            self.held_keys.clear()
        if self.held_buttons and now - self.last_mouse > 1.5:
            self.held_buttons.clear()
        recent = deque(maxlen=256)
        for p in self.pulses:
            if now_ms - p["atMs"] < self.timeout * 1000:
                recent.append(p)
        self.pulses = recent
        return {
            "seq": self._pulse_id,
            "keys": set(self.held_keys),
            "buttons": set(self.held_buttons),
            "cursor": {"x": self.cursor[0], "y": self.cursor[1]},
            "pulses": list(self.pulses),
            "paused": False,
            "privacy": False,
        }

    def current(self):
        """旧状态机判定：type / mouse / idle。"""
        now = time.time()
        if now - self.last_key <= self.timeout:
            return "type"
        if now - self.last_mouse <= self.timeout:
            return "mouse"
        return "idle"
