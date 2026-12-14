# -*- coding: utf-8 -*-
"""
阿蜥桌宠 —— 透明置顶桌面宠物壳（分层渲染）
- 身体层 / 键盘·鼠标道具层 / 手部层 / 字母方块，分层叠加绘制
- 状态：idle 待机、type 身前键盘打字（手帧 + 上浮字母方块）、mouse 身前键盘鼠标搭鼠
- 身体位置固定，不跟随鼠标；键鼠操作只切换姿态与道具，参照原程序
- 左键拖拽，右键 / 托盘菜单切姿态、置顶、缩放、退出
- 白底素材自动边缘 flood-fill 去背景并缓存透明 PNG
"""
import os
import re
import io
import sys
import json
import math
import random
import queue
import threading
import time
import atexit
import traceback
from collections import deque

import numpy as np
from PIL import Image
from scipy import ndimage

from PySide6.QtCore import Qt, QPoint, QPointF, QTimer, QRectF
from PySide6.QtGui import (
    QPixmap, QIcon, QAction, QPainter, QColor, QFont, QPainterPath, QPen,
    QPolygonF, QBrush, QLinearGradient, QRegion, QBitmap, QTransform, QImage,
    QCursor,
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QMenu, QSystemTrayIcon,
)

from monitor import StateMonitor
from colorfix import correct_colors
import animation_rig as rig
import sign_animation as sr
import task_notify
import autostart
import sign_text
import alarm_clock
from datetime import datetime
from idle_animation import IdleCycle, curious_wrist
from speech_mouth import MouthMotion, deform as deform_speech_mouth
from pet_interaction import WakeGate, VoiceSession, caption_content
from local_wake import LocalWake, MODEL_NAME
from wake_greeting import choose_greeting
from caption_animation import ReplyCaption
from playback_sync import PlaybackState
from caption_window import CaptionWindow
from functools import partial
import hand_animation as ha
from pet_actions import DeleteAction, CharacterRegistry, ShiftChange
import delete_visual

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VERSION_LABEL = "阿蜥 V2.6.17 · 本地 AI"


def load_config():
    with open(os.path.join(BASE_DIR, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg):
    try:
        with open(os.path.join(BASE_DIR, "config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def remove_white_bg(src, dst, thresh):
    """从图片四边做连通域 flood-fill，把与边缘连通的近白背景置透明；
    角色内部的眼白等被描边包围，不会被误删。结果缓存到 dst。"""
    if os.path.exists(dst):
        return dst
    im = Image.open(src).convert("RGBA")
    arr = np.array(im)
    h, w = arr.shape[:2]
    rgb = arr[..., :3].astype(int)
    lum = rgb.mean(axis=2)
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    # 背景：高亮且低饱和的灰白；彩色（绿/黄/粉）即使亮也保留
    white = (lum >= thresh) & (sat <= 20)
    visited = np.zeros((h, w), dtype=bool)
    q = deque()

    for x in range(w):
        for y in (0, h - 1):
            if white[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if white[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))

    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and white[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))

    arr[..., 3] = np.where(visited, 0, arr[..., 3])
    # 裁紧到角色 bbox，保证不同素材缩放后角色大小一致
    ys, xs = np.where(arr[..., 3] > 40)
    if len(xs):
        pad = 12
        arr = arr[max(0, ys.min() - pad):min(h, ys.max() + pad + 1),
                  max(0, xs.min() - pad):min(w, xs.max() + pad + 1)]
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    Image.fromarray(arr).save(dst)
    return dst


class PetWindow(QWidget):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self._delete_action=DeleteAction();self._delete_pose=None;self._delete_poll_at=0.
        self._characters=CharacterRegistry();self._shift=ShiftChange()
        self.scale = cfg.get("scale", 1.0)
        self.drag_pos = None
        self.current = None
        self.pose_paths = {}
        self.tray = None
        self.auto_follow = True
        cfg["auto_follow"]=cfg["mac_auto_follow"]=cfg["always_on_top"]=True
        cfg.setdefault("settings",{})["showKeyBubbles"]=True
        cfg.setdefault("letters",{})["enabled"]=True

        # 分层 pixmap
        self.body_pm = None
        self.body_h = 0
        self.prop_pm = {}
        self.hand_pm = {}
        self.tiles = []
        self.hand_side = 0  # 0 左 1 右，按压交替
        self.hand_down_until = 0.0
        self.body_bob = 0   # 打字敲击时身体下沉像素
        self.body_extra = cfg.get("body_extra", 0.16)  # 底部道具预留比例
        self.person_scale = float(cfg.get("person_scale", 1.0))  # 人物整体缩放（键盘鼠标不缩）
        # 素材接合锚点：由 _measure_assets.py 自动测出，代码只读不猜
        self.asset_anchors = {}
        try:
            ap = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "_anchors.json")
            if os.path.exists(ap):
                with open(ap, encoding="utf-8") as f:
                    self.asset_anchors = json.load(f)
        except Exception:
            self.asset_anchors = {}
        # 整块手臂素材（画师「双手素材」切成左右两张）
        self.arm_sprite_info = {}
        self.arm_sprite_pm = {}
        self.arm_upper_pm = {}
        self.hand_sprite_pm = {}
        self.hand_joints = {}
        hj_path = os.path.join(BASE_DIR, "assets/props/hand_joints.json")
        if os.path.isfile(hj_path):
            try:
                self.hand_joints = json.load(io.open(hj_path, encoding="utf-8"))
                for _s, _j in self.hand_joints.items():
                    _pp = QPixmap(os.path.join(BASE_DIR, _j["palm"]))
                    _j["palm_pm"] = _pp
                    for _f in _j.get("fingers", []):
                        _f["pm"] = QPixmap(os.path.join(BASE_DIR, _f["file"]))
            except Exception:
                self.hand_joints = {}
        try:
            root_dir = os.path.dirname(os.path.abspath(__file__))
            mj = os.path.join(root_dir, "assets", "props", "arm_sprite.json")
            if os.path.exists(mj):
                with open(mj, encoding="utf-8") as f:
                    self.arm_sprite_info = json.load(f)
                for k, meta in self.arm_sprite_info.items():
                    pm = QPixmap(os.path.join(root_dir, meta["file"]))
                    if not pm.isNull():
                        self.arm_sprite_pm[k] = pm
                    up = meta.get("upper_file")
                    if up:
                        pu = QPixmap(os.path.join(root_dir, up))
                        if not pu.isNull():
                            self.arm_upper_pm[k] = pu
                    hd = meta.get("hand_file")
                    if hd:
                        ph = QPixmap(os.path.join(root_dir, hd))
                        if not ph.isNull():
                            self.hand_sprite_pm[k] = ph
        except Exception:
            self.arm_sprite_info = {}
            self.arm_sprite_pm = {}

        # 输入帧 / 手部跟随 / 握鼠（对齐原程序规格）
        self.frame_data = None
        self.last_pulse_id = 0
        self.grab_until = 0.0          # 握爪截止 ms
        self.hand_pos = {"left": None, "right": None}
        self.hand_target = {"left": None, "right": None}
        self.hand_press = {"left": 0.0, "right": 0.0}   # 0..1 下压量（打字动画）
        self.finger_press = {side: [0.0]*4 for side in ("left", "right")}
        self._finger_pulse = {side: [-1.0]*4 for side in ("left", "right")}
        self._rig_cache = {}
        self._hand_clock = time.monotonic()
        self._motion_clock = time.monotonic()
        self._mouse_active = False
        self._typing_active = False
        self.last_key_time = time.time()               # 最近一次键盘输入
        self.last_active_time = time.time()            # 最近一次键鼠活动（用于打瞌睡）
        self.dozing = False
        self.doze_start = None                          # 开始打瞌睡的时间（驱动 ZZZ）
        self.eye_mode = "normal"                        # normal / focus(斜眼皮) / lid(横线)
        self.eye_blink_until = 0.0
        self.lid_until = 0.0                            # 偶发横线眼皮的结束时间
        self.next_lid_time = time.time() + random.uniform(4.0, 8.0)
        self.gaze = {"x": 0.0, "y": 0.0}                # 瞳孔朝向 -1..1
        self.next_eye_blink = time.time() + 3.0
        # 听音乐动画：左右摇摆 + 陶醉闭眼 + 头顶音符
        self.music_detector = None
        self.music_active = False
        self.music_t = 0.0
        self.music_phase = 0.0
        self.music_nod_phase = 0.0
        self.beat_tracker = None               # 节拍检测：命中鼓点时触发点头
        self.nod_hit_at = -999.0               # 最近一次检测到拍点的时间
        self.nod_beat_interval = 0.68          # 由拍点估计出的间隔
        self._beat_log_at = 0.0
        self.music_since = 0.0
        self.music_note_until = 0.0
        self.next_music_note = time.time() + 3.0
        self.next_music_blink = time.time() + 2.0
        self._music_test_until = 0.0
        self.mouse_prop_pos = dict(x=cfg.get("props",{}).get("mouse",{}).get("x",.1), y=cfg.get("props",{}).get("mouse",{}).get("y",.905))
        # 舌头：鼠标一动/按键/滚轮才伸出来按住鼠标，停手后收回
        self.tongue_t = 0.0
        self.tongue_until = 0.0
        self._last_cursor = None
        self.TONGUE_HOLD = 1200          # ms，鼠标动作后舌头保持伸出
        self.mouse_prop_size = (0, 0)
        self.keyboard_prop_rect = None
        self._wake_gate = WakeGate(cfg.get("head_chat", {}).get("wake_seconds",3.0))
        self._local_wake = LocalWake(os.path.join(BASE_DIR,"models",MODEL_NAME),cfg.get("local_wake",{}).get("threshold",.16),seconds=cfg.get("head_chat",{}).get("wake_seconds",3.),energy_floor=cfg.get("local_wake",{}).get("energy_floor",.0025))
        self._local_wake_failed=False
        self._local_wake_retry_at=0.
        self._queued_wake=False
        # 语音闹钟：到点举牌 + 循环语音提醒（10 次后每 5 分钟一次），点牌子或叫阿西阿西关闭。
        self._alarms=alarm_clock.AlarmClock(BASE_DIR,cfg)
        self._alarm_phrase_q=queue.Queue()
        self._alarm_phrase_busy=False
        self._alarm_voice=False
        self._alarm_last_phrase=""
        self._alarm_pending_text=""
        # 響鈴期間的「關閉詞」監聽窗口：播報結束後開麥，聽「關閉/停/知道了」。
        self._alarm_listen_busy=False
        self._alarm_listen_stop=None
        self._alarm_close_hit=False
        self._alarm_listen_at=0.
        # 取消提醒的待確認狀態：{'ids':[...],'at':monotonic}，45 秒內有效。
        self._alarm_cancel_pending=None
        self._wake_greeting_text=""
        self._head_press = None
        self._voice_session = None
        self._voice_status = ""
        self._greeting_until = 0.
        self._notice = ""
        self._notice_until = 0.
        self._ai_voice_level = 0.
        self._speech_mouth = MouthMotion()
        self._subtitle_text = ""
        self._subtitle_who = ""
        self._subtitle_until = 0.
        self._sentence_playback=ReplyCaption()
        self._playback=PlaybackState()
        self._body_img = None
        self._body_region = None
        self.prev_now = time.time()
        self.settings = cfg.get("settings", {})
        self._last_debug = 0.0
        self.debug_log = os.path.join(BASE_DIR, "debug.log")

        # 规格常量（毫秒 / 秒）
        self.GRAB_HOLD = 450
        self.GRAB_TRANSITION = 0.12
        self.MOUSE_RECENT = 180
        self.TYPE_RECENT = 700
        self.READY_HOLD = 440

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._caption_window=CaptionWindow(self)

        self.poses = {p["id"]: p for p in cfg["poses"]}
        self._prepare_assets()
        self._build_tray()

        self.props_cfg = cfg.get("props", {})
        self.hands_cfg = cfg.get("hands", {})
        self.arm_cfg = cfg.get("arms", {})
        self.letters_cfg = cfg.get("letters", {})
        self.tongue_cfg = cfg.get("tongue", {})
        self.mouth_cfg = cfg.get("mouth", {})
        self.eyes_cfg = cfg.get("eyes", {})
        self.tail_cfg = cfg.get("tail", {})
        self.tail_pm = None
        self.tail_flip = 0.0
        self.tail_flip_target = 0.0
        self._tail_curl = 1.10
        self._tail_curl_target = 1.10
        self.head_pm = None
        self.head_nomouth_pm = None
        self.neck_pm = None
        self.headless_pm = None
        self.head_yaw = 0.0
        self.head_dx = 0.0
        self.head_dy = 0.0
        self.body_lean = 0.0
        self.tail_phase = random.uniform(0.0, 6.28)
        self.tail_next_swap = time.time() + random.uniform(
            *self.tail_cfg.get("swap_interval", [8.0, 20.0]))

        self.show_pose("idle")
        self._place_initial()

        self.monitor = StateMonitor(cfg.get("active_timeout", 1.5))
        if self.auto_follow:
            self.monitor.start()

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_state)
        self.poll_timer.start(cfg.get("poll_interval", 600))

        # 动效 / 帧刷新定时器
        self.anim = cfg.get("animation", {})
        self.phase = 0.0
        self._blinking = False
        self.blink_pose = "blink" if "blink" in self.poses else None
        self.blink_pm = None
        self.blink_gaps = self.anim.get("blink_gaps", [4.1, 5.7, 3.3])
        self.blink_index = 0
        self.next_blink = time.time() + self.blink_gaps[0]
        self.blink_until = 0.0
        self.blink_duration = self.anim.get("blink_close", 0.09) + self.anim.get("blink_open", 0.16)

        self.fx_timer = QTimer(self)
        self.fx_timer.timeout.connect(self._tick)
        self.fx_timer.start(int(self.cfg.get("rig", {}).get("render_interval_ms", 33)))
        # 開機靜默自癒：把所有已安裝 Agent 的連線修回穩定入口，冪等不打擾。
        # 不再彈「首次連動」精靈——設定一次後永久生效，換版本/重開機都不用重設。
        QTimer.singleShot(900, self._autolink_silent)

    # ---------- 素材 ----------
    def _prepare_assets(self):
        raw_dir = os.path.join(BASE_DIR, self.cfg["assets_dir"])
        color_dir = os.path.join(BASE_DIR, self.cfg.get("color_dir", "assets/color"))
        proc_dir = os.path.join(BASE_DIR, self.cfg["processed_dir"])
        thresh = self.cfg.get("white_threshold", 245)
        use_color = self.cfg.get("color_correct", False)
        for p in self.cfg["poses"]:
            raw = os.path.join(raw_dir, p["file"])
            proc = os.path.join(proc_dir, p["file"])
            if not os.path.exists(raw):
                continue
            source = raw
            if use_color:
                colored = os.path.join(color_dir, p["file"])
                correct_colors(raw, colored)
                source = colored
            remove_white_bg(source, proc, thresh)
            self.pose_paths[p["id"]] = proc

        # 道具图（键盘 / 鼠标），透明底直接加载
        for name, pc in self.cfg.get("props", {}).items():
            f = os.path.join(BASE_DIR, pc["file"])
            if os.path.exists(f):
                self.prop_pm[name] = QPixmap(f)

        # 手部分层帧（左右手，独立图层）
        for key in ("left", "right"):
            f = self.cfg.get("hands", {}).get(key)
            if f and os.path.exists(os.path.join(BASE_DIR, f)):
                self.hand_pm[key] = QPixmap(os.path.join(BASE_DIR, f))
        # 舌头素材（画师风格的分叉舌，贴图 + 相似变换对齐鼠标）
        self.tongue_pm = None
        tf = self.cfg.get("tongue", {}).get("sprite")
        if tf and os.path.exists(os.path.join(BASE_DIR, tf)):
            self.tongue_pm = QPixmap(os.path.join(BASE_DIR, tf))
        # 舌头骨链专用：轴水平直条（根在左、尖在右），供逐段贴图
        self.tongue_flat_pm = None
        tff = self.cfg.get("tongue", {}).get("bone", {}).get("flat")
        if tff and os.path.exists(os.path.join(BASE_DIR, tff)):
            self.tongue_flat_pm = QPixmap(os.path.join(BASE_DIR, tff))
        # 上唇（画师素材，压在舌根上方）
        self.lip_pm = None
        lf = self.cfg.get("lip", {}).get("file")
        if lf and os.path.exists(os.path.join(BASE_DIR, lf)):
            self.lip_pm = QPixmap(os.path.join(BASE_DIR, lf))
        # V2.3.2: approved claw artwork, shoulder-anchored transparent frames.
        sc=self.cfg.get("sign",{})
        self._sign_texture=None
        try:
            mf=os.path.join(BASE_DIR,sc.get("manifest","assets/props/claw_sign/manifest.json"))
            with open(mf,encoding="utf-8") as f:
                manifest=json.load(f)
            frames=[QPixmap(os.path.join(os.path.dirname(mf),name)) for name in manifest["frames"]]
            if len(frames)>1 and all(not frame.isNull() for frame in frames):
                grips=[QPixmap(os.path.join(os.path.dirname(mf),name)) for name in manifest["grip_frames"]]
                if len(grips)!=len(frames) or any(g.isNull() for g in grips):
                    raise ValueError("incomplete grip frames")
                self._sign_texture=frames
                self._sign_grips=grips
                self._sign_manifest=manifest
        except (OSError,ValueError,KeyError,TypeError):
            pass
        self._sign_cycle=sr.SignCycle(sc.get("rise_seconds",.85),7.0,sc.get("fall_seconds",.85))
        self.sign_state="hidden"; self.sign_t=0.; self.sign_cooldown_until=0.
        self._sign_frame=None
        self._task_paths=[];self._task_active=False;self._task_poll_at=0.;self._task_pixmap=None;self._task_index=-1
        self._task_event=None;self._task_text="";self._task_sub=None;self._task_head=None;self._task_frames={};self._task_spoken=set();self._task_hold_at=None;self._task_voice=False
        ic=self.cfg.get("idle_actions",{})
        self._idle_cycle=IdleCycle(ic.get("wait_seconds",[12.,25.]),ic.get("sleep_seconds",[12.,22.]),ic.get("look_seconds",5.6),curious=ic.get("curious_seconds",6.4),allow_curious=ic.get("curious_enabled",True))
        self._idle_tongue_pm=QPixmap(os.path.join(BASE_DIR,ic.get("tongue_tip_file","assets/props/idle_tongue_tip.png")))
        with open(os.path.join(BASE_DIR,"assets/props/idle_pose.json"),encoding="utf-8") as f:
            self._idle_pose_meta=json.load(f)
        self._idle_pose_pm={side:QPixmap(os.path.join(BASE_DIR,self._idle_pose_meta[side]["file"])) for side in ("left","right")}
        self._curious_weight=0.
        self._rest_arm_weight=1.
        self.idle_action="rest"
        self._idle_gaze=(0.,0.)
        if self.cfg.get("debug", False):
            print("PROPS:", list(self.prop_pm.keys()), "HANDS:", list(self.hand_pm.keys()),
                  "TONGUE:", self.tongue_pm is not None, "LIP:", self.lip_pm is not None, flush=True)

    def hands_cfg_get(self, key):
        return self.cfg.get("hands", {}).get(key)

    # ---------- 状态轮询（33ms 输入帧） ----------
    def _poll_state(self):
        if not self.auto_follow or getattr(self,"_ai_open",False):
            return
        frame = self.monitor.frame()
        self.frame_data = frame
        now = time.time()
        now_ms = now * 1000

        mouse_codes = {"MouseLeft", "MouseMiddle", "MouseRight", "WheelUp", "WheelDown"}
        key_pulse = [p for p in frame["pulses"]
                     if p["code"] not in mouse_codes and now_ms - p["atMs"] < self.TYPE_RECENT]
        mouse_pulse = [p for p in frame["pulses"]
                       if p["code"] in mouse_codes and now_ms - p["atMs"] < self.MOUSE_RECENT]

        # 光标移动检测（移动鼠标也算「在动鼠标」）
        cur = frame.get("cursor") or {"x": 0, "y": 0}
        px, py = cur.get("x", 0), cur.get("y", 0)
        if self._last_cursor is None:
            self._last_cursor = (px, py)
        dxc, dyc = px - self._last_cursor[0], py - self._last_cursor[1]
        self._last_cursor = (px, py)
        moved = (dxc * dxc + dyc * dyc) > 4
        big_moved = (dxc * dxc + dyc * dyc) > 25
        if big_moved or frame["keys"] or frame["buttons"] or frame["pulses"]:
            self.last_active_time = now

        # 握鼠：鼠标键按住 / 近期点击滚轮 / 光标在动 / 握爪未超时
        grabbed = bool(frame["buttons"]) or bool(mouse_pulse) or moved or now_ms < self.grab_until
        if frame["buttons"] or mouse_pulse or moved:
            self.grab_until = now_ms + self.GRAB_HOLD

        if frame["keys"] or key_pulse:
            state = "type"
        elif grabbed:
            state = "mouse"
        else:
            state = "idle"

        self._typing_active = bool(frame["keys"] or key_pulse)
        self._mouse_active = bool(grabbed)
        if state in self.poses and state != self.current:
            if self.pose_paths.get(state) == self.pose_paths.get(self.current):
                self.current = state
            else:
                self.show_pose(state)

        self._update_hand_targets(state, frame, now)
        self._update_mouse_prop(frame, now)

        # 舌头触发：光标移动 / 鼠标键 / 滚轮 才算「在动鼠标」
        if moved or mouse_pulse or frame["buttons"]:
            self.tongue_until = now_ms + self.TONGUE_HOLD


        if now - self._last_debug > 0.5 and self.cfg.get("debug", False):
            self._last_debug = now
            try:
                with open(self.debug_log, "a", encoding="utf-8") as f:
                    f.write(f"{now:.2f} state={self.current} keys={len(frame['keys'])} "
                            f"buttons={len(frame['buttons'])} pulses={len(frame['pulses'])} "
                            f"tiles={len(self.tiles)} hands={self.hand_pos} "
                            f"mp={self.mouse_prop_pos} gaze={self.gaze} "
                            f"eye={getattr(self,'eye_mode','-')} idle={time.time()-getattr(self,'last_active_time',0):.1f} "
                            f"cur={frame['cursor']} win=({self.x()},{self.y()})\n")
            except Exception:
                pass

    KEY_ROWS = [
        "1234567890",
        "qwertyuiop",
        "asdfghjkl",
        "zxcvbnm",
        "",
    ]

    def _key_pos(self, code):
        """Center of actual keycap, calibrated on existing reversed PNG."""
        kb=self.props_cfg.get("keyboard",{}); uv=ha.key_uv(code,kb)
        if uv is None: return None
        w,h=self._content_width(),self.height()
        kw=round(w*kb.get("scale_w",.56)); kh=round(h*kb.get("scale_h",.102))
        left=round(kb.get("x",.5)*w-kw/2); top=round(kb.get("y",.912)*h-kh/2)
        return {"x":(left+uv[0]*kw)/w,"y":(top+uv[1]*kh)/h}

    @staticmethod
    def _is_left_key(code):
        return ha.hand_for(code,{})=="right"

    def _arm_body_anchor(self, side, kind):
        rc=self.cfg.get("rig",{}); ac=self.arm_cfg
        coords=ac.get(kind,{})[side]; w,h=self._content_width(),self.height()
        bw=self.body_pm.width() if self.body_pm is not None else w
        bh=self.body_h or h; dx,dy=self._body_delta()
        return rig.anchor_on_body(coords["x"],coords["y"],w,h,bw,bh,self.person_scale,dx,dy,rc.get("neck_y",.43),rc.get("seat_y",.79))

    def _update_hand_targets(self,state,frame,now):
        """Two independent channels. Each hand owns its key, deadline and joints."""
        ac=self.arm_cfg; rc=self.cfg.get("rig",{}); kb=self.props_cfg.get("keyboard",{}); w,h=self._content_width(),self.height()
        dt=min(.1,max(.001,time.monotonic()-self._hand_clock)); self._hand_clock=time.monotonic()
        frame=frame or {}; channels=self.__dict__.setdefault("_hand_channels",{s:ha.HandChannel(s) for s in ("left","right")})
        if now>=getattr(self,"_next_rest_pose",0):
            self._rest_pose=random.choice((0,1,2,3)); self._next_rest_pose=now+random.uniform(4.,9.)
        for side in ("left","right"):
            sign=-1 if side=="left" else 1; idx=0 if side=="left" else 1
            shoulder=self._arm_body_anchor(side,"shoulder_uv"); rx,ry=self._arm_body_anchor(side,"rest_uv")
            meta=self.arm_sprite_info.get(side,{}); kx=ac.get("sprite_w",.078)*self.scale; hs=ac.get("hand_scale",.93)
            held={ha.canonical(c) for c in frame.get("keys",()) if ha.hand_for(c,kb)==side}
            events=[(p.get("id",0),ha.canonical(p["code"])) for p in frame.get("pulses",()) if ha.hand_for(p.get("code",""),kb)==side and 0<=now*1000-p.get("atMs",0)<rc.get("key_hold_ms",230)]
            # Once the input state leaves typing, discard unfinished visual-only key motions.
            # Do not let a stale contact delay the resting pose.
            channel=channels[side]
            if state != "type":
                channel.code=None; channel.queue.clear(); channel.contacted=False
                code=None
            else:
                code=channel.select(events,held,now,rc.get("hands_release_s",.23))
            kp=self._key_pos(code) if code else None
            active=kp is not None; fp=self.finger_press[side]
            previous=self.__dict__.setdefault("_hand_was_active",{})
            entering=active and not previous.get(side,False)
            previous[side]=active
            if len(fp)!=4: fp=self.finger_press[side]=[0.]*4
            wanted=[0.]*4; angles=self.__dict__.setdefault("_wrist_angles",{}); angle=0.
            bends=self.__dict__.setdefault("_elbow_bends",{})
            desired=(-ac.get("typing_elbow_out_px",15.) if active else ac.get("bend_px",1.1))*self.scale
            bends[side]=desired if entering or not active else bends.get(side,desired)+(desired-bends.get(side,desired))*rig.ease(15.,dt)
            if active:
                fi=ha.finger_for(code,side); target=(kp["x"]*w,kp["y"]*h)
                bend=bends[side]
                # Small rotation toward the key; solve with the same angle drawn below.
                angle=float(np.clip((target[0]-shoulder[0])*.18,-8.,8.))
                angles[side]=angle if entering else angles.get(side,0.)+(angle-angles.get(side,0.))*rig.ease(20.,dt)
                # First move to selected key, then flex the selected digit. Compensate
                # for the changing finger length so the contact stays on that cap.
                tx,ty=ha.contact_wrist(meta,fi,fp[fi],shoulder,target,side,kx,hs,bend,angles.get(side,0.))
                pos=self.hand_pos[side]; dist=math.hypot(pos["x"]*w-tx,pos["y"]*h-ty) if pos else float("inf")
                if dist<1.8*self.scale:
                    wanted[fi]=1.
                    if fp[fi]>.70: channels[side].contact(now)
                for i,t in enumerate(wanted): fp[i]+=(t-fp[i])*rig.ease(42. if t>fp[i] else 22.,dt)
                tx,ty=ha.contact_wrist(meta,fi,fp[fi],shoulder,target,side,kx,hs,bend,angles.get(side,0.))
            else:
                pose=getattr(self,"_rest_pose",0); phase=now*1.1+idx*2.0
                lift=(2.6 if pose==idx+1 else 0.)*self.scale
                tx=rx-sign*(1.2 if pose==3 else .35)*self.scale; ty=ry-lift+math.sin(phase)*.55*self.scale
                if self.dozing: ty=ry-.8*self.scale
                angle=sign*(-12. if pose!=3 else -17.)
                wanted=[.10*(.5+.5*math.sin(now*.8+i*1.9+idx*2.1)) for i in range(4)]
                for i,t in enumerate(wanted): fp[i]=t
            target={"x":tx/w,"y":ty/h}; self.hand_target[side]=target
            if self.hand_pos[side] is None:
                self.hand_pos[side]={"x":rx/w,"y":ry/h}
            k=1.0 if entering or not active else rig.ease(rc.get("wrist_response",28.),dt)
            for axis in ("x","y"): self.hand_pos[side][axis]+=(target[axis]-self.hand_pos[side][axis])*k
            if not active: angles[side]=angle
            self.hand_press[side]=max(fp) if active else 0.

    def _update_mouse_prop(self, frame, now):
        """鼠标道具：跟着真实鼠标的方向，在键盘旁这块小区域里上下左右走动。"""
        mc = self.props_cfg.get("mouse", {})
        dx, dy = mc.get("x", 0.14), mc.get("y", 0.92)
        # 舌头还没伸到鼠标身上之前，鼠标钉在默认位不许动
        if getattr(self, "tongue_t", 0.0) < 0.97:
            self.mouse_prop_pos = {"x": dx, "y": dy}
            return
        if not mc.get("follow_cursor", False):
            self.mouse_prop_pos = {"x": dx, "y": dy}
            return
        area = mc.get("area", {})
        dl, dr = area.get("left", 0.02), area.get("right", 0.34)
        dt, db = area.get("top", 0.8), area.get("bottom", 0.99)
        gx, gy = QCursor.pos().x(), QCursor.pos().y()
        if mc.get("map_screen", False):
            # 用整块屏幕的归一化位置映射到键盘旁的小区域：鼠标往哪走，它就往哪挪
            scr = QApplication.primaryScreen().availableGeometry()
            nx = (gx - scr.left()) / max(1, scr.width())
            ny = (gy - scr.top()) / max(1, scr.height())
            # 角色是镜像朝向：鼠标往右推，它要往左走；上下同理
            if mc.get("flip_x", True):
                nx = 1.0 - nx
            if mc.get("flip_y", True):
                ny = 1.0 - ny
            tx = dl + max(0.,min(1.,nx)) * (dr - dl)
            ty = dt + max(0.,min(1.,ny)) * (db - dt)
        else:
            nx = (gx - self.x()) / max(1, self._content_width())
            ny = (gy - self.y()) / max(1, self.height())
            pad = 0.12
            if dl - pad <= nx <= dr + pad and dt - pad <= ny <= db + pad:
                tx = min(max(nx, dl), dr)
                ty = min(max(ny, dt), db)
            else:
                tx, ty = dx, dy
        if self.mouse_prop_pos is None:
            self.mouse_prop_pos = {"x": tx, "y": ty}
        else:
            k = mc.get("follow_ease", 0.22)
            self.mouse_prop_pos["x"] += (tx - self.mouse_prop_pos["x"]) * k
            self.mouse_prop_pos["y"] += (ty - self.mouse_prop_pos["y"]) * k

        # 不让道具被窗口边缘裁掉
        mw, mh = self.mouse_prop_size
        w, h = max(1, self._content_width()), max(1, self.height())
        if mw > 0 and mh > 0:
            hx, hy = mw * 0.5 / w, mh * 0.5 / h
            self.mouse_prop_pos["x"] = min(max(self.mouse_prop_pos["x"], hx), 1 - hx)
            self.mouse_prop_pos["y"] = min(max(self.mouse_prop_pos["y"], hy), 1 - hy)

    def _assert_topmost(self, now):
        """防止桌宠被别的置顶窗口压到下层（现象：进程还在、桌面却看不到阿蜥）。

        Qt 只在建窗时设了一次 WindowStaysOnTopHint，之后不会再抢回来；有些聊天/播放/
        全屏工具会把自己提到置顶带最上层，于是阿蜥被整块盖住。这里每 1.5 秒检查一次：
        如果窗口矩形上方压着别的进程的可见窗口，就把自己重新提到置顶带最上层。
        只改层级，不改位置、不改大小、不抢焦点（SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE），
        未被遮挡时什么都不做，避免无谓地压在别人的浮窗上。
        """
        if now < getattr(self, "_topmost_check_at", 0.0):
            return
        self._topmost_check_at = now + 1.5
        if not self.cfg.get("always_on_top", True):
            return
        if os.name != "nt":
            # macOS：窗口层级由系统管理，raise_ 足够，且不会打断用户操作
            try:
                self.raise_()
            except Exception:
                pass
            return
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            hwnd = wintypes.HWND(int(self.winId()))
            r = wintypes.RECT()
            if not u.GetWindowRect(hwnd, ctypes.byref(r)):
                return
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            covered = False
            h = u.GetWindow(hwnd, 3)          # GW_HWNDPREV：z 序中紧挨在自己上面的窗口
            hops = 0
            while h and hops < 24:
                hops += 1
                if u.IsWindowVisible(h):
                    other = wintypes.DWORD()
                    u.GetWindowThreadProcessId(h, ctypes.byref(other))
                    if other.value != pid.value:   # 跳过自己的气泡/牌子等辅助窗口
                        cr = wintypes.RECT()
                        if u.GetWindowRect(h, ctypes.byref(cr)):
                            if (cr.left < r.right and cr.right > r.left
                                    and cr.top < r.bottom and cr.bottom > r.top):
                                covered = True
                                break
                h = u.GetWindow(h, 3)
            if not covered:
                return
            u.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
            self._topmost_fixes = getattr(self, "_topmost_fixes", 0) + 1
        except Exception:
            pass

    def _update_window_follow(self, now):
        """窗口追随真实鼠标：让「键盘旁那只鼠标道具」始终吸住屏幕光标。
        打字/拖拽时不跟随，避免影响操作。"""
        wf = self.cfg.get("window_follow", {})
        if not wf.get("enabled", True):
            return
        if self.drag_pos is not None or self.current == "type" or self.sign_state!="hidden" or self._head_press is not None:
            return
        if now < getattr(self, "_wf_pause_until", 0.0):
            return
        fr = self.frame_data
        pos = self.mouse_prop_pos
        mw, mh = self.mouse_prop_size
        if not fr or not pos or mw <= 0:
            return
        gx, gy = QCursor.pos().x(), QCursor.pos().y()
        if gx <= 1 and gy <= 1:      # 光标数据还没初始化，别把窗口甩到角落
            return
        # 固定偏移：让光标落在窗口「键盘左侧那只鼠标」的锚点上
        ax = wf.get("anchor_x", 0.085) * self._content_width()
        ay = wf.get("anchor_y", 0.780) * self.height()
        tx = gx - ax - mw * 0.5
        ty = gy - ay - mh * 0.5
        # 限制在可用屏幕内（纵向允许稍微探出屏幕顶部，保证舌头能舔到上方光标）
        scr = QApplication.primaryScreen().availableGeometry()
        tx = min(max(tx, scr.left()), scr.right() - self.width())
        ty = min(max(ty, scr.top() - int(self.height() * 0.45)), scr.bottom() - self.height())
        dt = min(max(now - getattr(self, "_wf_last", now), 0.0), 0.1)
        self._wf_last = now
        k = 1.0 - math.exp(-wf.get("ease", 7.0) * dt)
        cur = self.pos()
        nx = int(round(cur.x() + (tx - cur.x()) * k))
        ny = int(round(cur.y() + (ty - cur.y()) * k))
        if abs(nx - cur.x()) >= 1 or abs(ny - cur.y()) >= 1:
            self.move(nx, ny)
            self.update()

    # ---------- 姿态 ----------
    def _content_width(self):
        """Original body/keyboard layout width; transparent sign overflow is not layout space."""
        pm = getattr(self, "body_pm", None)
        return pm.width() if pm is not None else self.width()

    def show_pose(self, state):
        if state not in self.pose_paths:
            return
        pm = QPixmap(self.pose_paths[state])
        if pm.isNull():
            return
        base = self.cfg.get("display_size", 320)
        target = int(base * self.scale)
        self.body_pm = pm.scaledToHeight(target, Qt.SmoothTransformation)
        self.body_h = self.body_pm.height()
        hp_f = self.cfg.get("head_file", "assets/body/head.png")
        bl_f = self.cfg.get("body_headless_file", "assets/body/body_headless.png")
        if os.path.exists(hp_f) and os.path.exists(bl_f):
            hpm = QPixmap(hp_f)
            bpm2 = QPixmap(bl_f)
            tw_ = self.body_pm.width()
            if not hpm.isNull() and not bpm2.isNull():
                self.head_pm = hpm.scaled(tw_, target, Qt.IgnoreAspectRatio,
                                          Qt.SmoothTransformation)
                npf = self.cfg.get("neck_patch_file")
                if npf and os.path.exists(npf):
                    npix = QPixmap(npf)
                    if not npix.isNull():
                        self.neck_pm = npix.scaled(tw_, target, Qt.IgnoreAspectRatio,
                                                   Qt.SmoothTransformation)
                nm = self.cfg.get("head_nomouth_file")
                if nm and os.path.exists(nm):
                    npm = QPixmap(nm)
                    if not npm.isNull():
                        self.head_nomouth_pm = npm.scaled(tw_, target, Qt.IgnoreAspectRatio,
                                                          Qt.SmoothTransformation)
                self.headless_pm = bpm2.scaled(tw_, target, Qt.IgnoreAspectRatio,
                                               Qt.SmoothTransformation)
        tf = self.tail_cfg.get("file", "assets/body/tail.png")
        if self.tail_cfg.get("enabled", True) and os.path.exists(tf):
            tp = QPixmap(tf)
            if not tp.isNull():
                k = target / 1058.0
                self.tail_pm = tp.scaled(max(4, int(round(tp.width() * k))),
                                         max(4, int(round(tp.height() * k))),
                                         Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self._body_img = self.body_pm.toImage()
        self._body_region = None
        try:
            ai = self.body_pm.toImage().createAlphaMask()
            if not ai.isNull():
                self._body_region = QRegion(QBitmap.fromImage(ai))
        except Exception:
            self._body_region = None
        self.current = state
        if not self.auto_follow:
            self.tongue_t = 1.0 if state=="mouse" else 0.0
        self._blinking = False
        self.blink_until = 0.0
        self.blink_pm = None
        self.tiles.clear()
        # 底部预留道具高度，键盘完整可见
        m = getattr(self, "_sign_manifest", None)
        extra = 0
        if m:
            k = (self.body_h/m["reference_body_height"])*(self.person_scale/m["reference_person_scale"])
            extra = math.ceil(max(0, m["canvas"][0]-m.get("content_width",231))*k) + 6
        self.resize(self.body_pm.width()+extra, self.body_h + int(self.body_h * self.body_extra))
        self.update()
        if self.tray:
            self.tray.setIcon(QIcon(self.body_pm))
            self.tray.setContextMenu(self._tray_menu())
            self.tray.show()

    # ---------- 帧刷新：脉冲消费 / 字母方块 / 手帧 / 眨眼 ----------
    def _tick(self):
        now = time.time()
        self._assert_topmost(now)
        if now >= getattr(self,"_agent_heartbeat_at",0.):
            self._agent_heartbeat_at=now+2.
            task_notify.heartbeat()
        now_ms = now * 1000
        dt = min(.1,max(.001,time.monotonic()-self._motion_clock)); self._motion_clock=time.monotonic()
        self._tick_head_chat()
        self._tick_local_wake()
        if self._playback.cue is not None:
            _,level=self._playback.sample(time.monotonic())
            self._set_voice_level(level)
        self._speech_mouth.step(time.monotonic(),dt)
        self._tick_sign(now)
        self._tick_alarms(now)
        self._tick_idle_actions()
        self._tick_music(now, dt)
        sign_busy=self.sign_state!="hidden"
        focused=self._chat_focus() or sign_busy
        if self.auto_follow or sign_busy:
            want = 1.0 if now_ms < self.tongue_until else 0.0
            self.tongue_t += (want-self.tongue_t)*rig.ease(19. if want else 12.,dt)
            if abs(want-self.tongue_t)<.007: self.tongue_t=want
        frame = self.frame_data
        mouse_codes = {"MouseLeft", "MouseMiddle", "MouseRight", "WheelUp", "WheelDown"}

        # 消费新脉冲 -> 字母方块（鼠标键/滚轮不弹字符）
        show_bub = True
        if frame:
            for p in frame["pulses"]:
                if p["id"] > self.last_pulse_id and show_bub and p["code"] not in mouse_codes:
                    label = p.get("label") or p["code"]
                    # Keyboard events (including Backspace/Delete) only drive key bubbles.
                    # File-delete animation is triggered exclusively by a confirmed file-delete
                    # event in the Agent mailbox, never by text editing or typing cancellation.
                    self._spawn_tile(label, p["id"], now_ms, p["code"])
            self.last_pulse_id = max(self.last_pulse_id, max([p["id"] for p in frame["pulses"]], default=0))

        mono=time.monotonic()
        if mono>=self._delete_poll_at:
            self._delete_poll_at=mono+.35
            if task_notify.consume_deletions():self._delete_action.request(mono)
        # The trash-throw animation is reserved for a real, authorized deletion
        # reported by an Agent via axi_deleted (consume_deletions above).
        # Watching the OS Recycle Bin made unrelated system deletions trigger it
        # constantly, so that automatic polling is intentionally disabled.
        eligible=(self.sign_state=="hidden" and not self._chat_focus() and not self._queued_wake and self.drag_pos is None and self._shift.start is None)
        self._delete_pose=self._delete_action.step(mono,eligible and self._shift.current=="axi")
        self._shift.step(mono,eligible and self._delete_pose is None)
        # Tiny torso compression, seat is kept fixed by the skinning field.
        self.body_bob += (1.2*max(self.hand_press.values())-self.body_bob)*rig.ease(12.,dt)

        # 窗口追随真实鼠标：键盘旁那只鼠标始终吸住光标
        self._update_window_follow(now)

        # 眼睛状态：打字/刚敲键时认真（斜眼皮），长时间没动静就打瞌睡，其余偶发半眯
        ec = self.eyes_cfg
        if frame:
            key_pulses = [p for p in frame["pulses"] if p["code"] not in mouse_codes]
            if frame["keys"] or key_pulses:
                self.last_key_time = now
                self.last_active_time = now
        # 认真眼神只在「连续打字超过 focus_after 秒」才出现，平常是白色圆眼
        if self.current == "type":
            if getattr(self, "type_since", None) is None:
                self.type_since = now
        else:
            self.type_since = None
        typing_long = (getattr(self, "type_since", None) is not None
                       and now - self.type_since >= ec.get("focus_after", 3.0))
        if typing_long:
            self.eye_mode = "focus"
            self.dozing = False
        elif self.current == "type":
            self.eye_mode = "normal"
            self.dozing = False
        elif self.idle_action == "sleep":
            self.eye_mode = "doze"
            self.dozing = True
        elif self.idle_action in ("look","curious"):
            self.eye_mode = "normal"
            self.dozing = False
        elif now < self.lid_until:
            self.eye_mode = "lid"
            self.dozing = False
        else:
            self.eye_mode = "normal"
            self.dozing = False
            if now >= self.next_lid_time:
                self.lid_until = now + random.uniform(*ec.get("lid_duration", [1.2, 2.4]))
                self.next_lid_time = now + random.uniform(*ec.get("lid_interval", [7.0, 15.0]))
        # 听音乐时保持清醒、微眯享受，不与打瞌睡/专注斜眼打架
        if self.music_t > 0.15:
            self.eye_mode = "normal"
            self.dozing = False
            self.idle_accum = 0.
        # 打瞌睡时缓慢呼吸起伏
        if focused and self.current!="type":
            self.eye_mode="normal";self.dozing=False;self.idle_accum=0.
        if self._delete_pose is not None:
            self.eye_mode="focus";self.dozing=False
        if self.dozing:
            self.body_bob += (1.0 + 1.1 * math.sin(now * 1.35) - self.body_bob)*rig.ease(5.,dt)
            if self.doze_start is None:
                self.doze_start = now
        else:
            self.doze_start = None
        if now >= self.next_eye_blink:
            self.eye_blink_until = now + ec.get("blink_duration", 0.12)
            self.next_eye_blink = now + random.uniform(
                ec.get("blink_min", 2.8), ec.get("blink_max", 6.5))

        # 字母方块生命周期（按规格存活时长）
        life = self.letters_cfg.get("life", 1.15)
        life_wheel = self.letters_cfg.get("life_wheel", 1.0)
        alive = []
        for t in self.tiles:
            age = (now_ms - t["born"]) / 1000.0
            t["age"] = age
            span = life_wheel if t["code"].startswith("Wheel") else life
            if age < span:
                alive.append(t)
        self.tiles = alive

        # Torso bends progressively toward the actual prop; pelvis/feet fixed.
        lc=self.cfg.get("rig",{})
        pos=self.mouse_prop_pos or {"x":.1,"y":.905}
        offset=max(-1.,min(1.,(pos["x"]-.45)/.35))
        target=offset*lc.get("torso_reach_px",11.)*self.scale*self.tongue_t
        self.body_lean += (target-self.body_lean)*rig.ease(lc.get("torso_response",8.),dt)

        # 头部：跟着光标左右转头（-1 左 / +1 右），平滑逼近。
        # 光标离桌宠太远时回正，避免鼠标停在右侧时头长期偏右、不在身体正中央。
        fr = self.frame_data
        if fr:
            cw = max(1.0, self._content_width())
            cxm = self.x() + cw * 0.5
            mx = fr["cursor"]["x"]
            if abs(mx - cxm) > cw * 0.75:
                tyaw = 0.0
            else:
                tyaw = (mx - cxm) / (cw * 1.15)
        else:
            tyaw = 0.0
        if self.idle_action in ("look","curious"):
            tyaw=0.0 if self.idle_action=="curious" else self._idle_gaze[0]
        elif self.sign_state!="hidden":
            tyaw=0.0
        if self.music_t > 0.0:
            tyaw += self.music_t * math.sin(self.music_phase) * 0.32
        tyaw = max(-1.0, min(1.0, tyaw))
        self.head_yaw += (tyaw - self.head_yaw) * min(1.0, 0.16)

        # Tail has a random lateral direction, curl and delayed traveling wave.
        tc=self.tail_cfg
        if tc.get("enabled",True):
            self.tail_phase+=dt*tc.get("speed",2.2)*(1.+.26*math.sin(now*.71))
            if now>=self.tail_next_swap:
                self.tail_flip_target=random.uniform(.88,1.) if self.tail_flip_target<.5 else random.uniform(0.,.12)
                self._tail_curl_target=random.uniform(.75,1.45)
                self.tail_next_swap=now+random.uniform(*tc.get("swap_interval",[3.,7.]))
            self.tail_flip+=(self.tail_flip_target-self.tail_flip)*rig.ease(tc.get("flip_speed",2.2),dt)
            self._tail_curl+=(self._tail_curl_target-self._tail_curl)*rig.ease(2.0,dt)

        if not self.auto_follow:
            self._update_hand_targets(self.current,None,now)
        self._update_blink(now)
        self._sync_chat_caption()
        self.update()

        if self.cfg.get("debug") and now - getattr(self, "_last_render", 0) > 0.15:
            self._last_render = now
            pm = QPixmap(self.size())
            pm.fill(Qt.transparent)
            self.render(pm)
            tmp = os.path.join(BASE_DIR, "window_shot.tmp.png")
            pm.save(tmp)
            os.replace(tmp, os.path.join(BASE_DIR, "window_shot.png"))

    def _spawn_tile(self, ch, pulse_id, now_ms, code):
        if len(self.tiles) >= max(1,self.letters_cfg.get("max_tiles", 7)):
            self.tiles.pop(0)
        w = self._content_width()
        ax = self.letters_cfg.get("anchor_x", 0.5) * w
        ay = self.letters_cfg.get("anchor_y", 0.72) * (self.body_h or self.height())
        # 优先落在真实键位上方；取不到就退回锚点 + 轻微左右摆
        x = None
        if self.letters_cfg.get("follow_key", True):
            kp = self._key_pos(code)
            if kp:
                # 键盘窄，按精确键位会互相压叠：沿键盘宽度做黄金分割散开
                kb = self.props_cfg.get("keyboard", {})
                kw = kb.get("scale_w", 0.56) * w
                gx0 = kb.get("x", 0.5) * w - kw * 0.38
                gx1 = kb.get("x", 0.5) * w + kw * 0.38
                f = (pulse_id * 0.6180339887) % 1.0
                x = gx0 + f * (gx1 - gx0)
                ay = kp["y"] * self.height() - self.letters_cfg.get("height", 17) * 0.15
        if x is None:
            side = -1 if (pulse_id % 2 == 0) else 1
            x = ax + side * w * 0.06
        self.tiles.append({
            "ch": ch, "id": pulse_id, "code": code,
            "x": x, "y": ay, "born": now_ms, "age": 0.0,
        })

    def _update_blink(self, now):
        if not self.anim.get("blink_enabled", True) or not self.blink_pose:
            return
        if self.current in ("walk", "duel"):
            return
        if self._blinking:
            if now >= self.blink_until:
                self._blinking = False
                self.blink_index = (self.blink_index + 1) % len(self.blink_gaps)
                self.next_blink = now + self.blink_gaps[self.blink_index]
            return
        if now >= self.next_blink:
            self._blinking = True
            self.blink_until = now + self.blink_duration

    def _get_blink_pm(self):
        if self.blink_pm is None and self.blink_pose in self.pose_paths:
            bp = QPixmap(self.pose_paths[self.blink_pose])
            target = int(self.cfg.get("display_size", 320) * self.scale)
            self.blink_pm = bp.scaledToHeight(target, Qt.SmoothTransformation)
        return self.blink_pm

    def _body_delta(self):
        rc=self.cfg.get("rig",{})
        # body_lean is now logical pixel displacement at the neck, not degrees.
        dx = self.body_lean/max(.01,self.person_scale)
        dy = float(self.body_bob)
        if self.music_t > 0.0:
            mc = self.cfg.get("music_dance", {})
            amp = float(mc.get("sway_px", 7.0)) / max(.01, self.person_scale)
            dx += self.music_t * math.sin(self.music_phase) * amp
            dy += self.music_t * (1.0 - math.cos(self.music_phase * 2.0)) * amp * 0.16
        return dx, dy

    def _lean_transform(self):
        # Only the head/neck use this rigid translation. The torso itself is skinned.
        dx,dy=self._body_delta()
        return QTransform.fromTranslate(dx,dy)

    def _lean_map(self,x,y):
        dx,dy=self._body_delta();rc=self.cfg.get("rig",{})
        return rig.body_point(x,y,self.body_h or self.height(),dx,dy,rc.get("neck_y",.43),rc.get("seat_y",.79))

    def _deform_window(self,x,y):
        bx,by=self._inv_scale_pt(x,y)
        return self._scale_pt_win(*self._lean_map(bx,by))

    def _texture(self,pm,key):
        # Cache decoded textures; invalidate at zoom/pose reload by cacheKey.
        k=(key,pm.cacheKey())
        if k not in self._rig_cache:
            im=pm.toImage().convertToFormat(QImage.Format_RGBA8888_Premultiplied)
            buf=np.frombuffer(im.constBits(),dtype=np.uint8).reshape(im.height(),im.bytesPerLine())
            arr=buf[:,:im.width()*4].reshape(im.height(),im.width(),4).copy()
            # Only keep latest size of each texture.
            for old in list(self._rig_cache):
                if old[0]==key: del self._rig_cache[old]
            self._rig_cache[k]=(arr,rig.row_centers(arr) if key.startswith("arm") else None)
        return self._rig_cache[k]

    @staticmethod
    def _rig_image(arr):
        arr=np.ascontiguousarray(arr,dtype=np.uint8)
        h,w=arr.shape[:2]
        return QImage(arr.data,w,h,arr.strides[0],QImage.Format_RGBA8888_Premultiplied).copy()

    def _draw_deformed_body(self,p,pm):
        x=(self._content_width()-pm.width())//2
        dx,dy=self._body_delta(); rc=self.cfg.get("rig",{})
        if abs(dx)+abs(dy)<.05:
            p.drawPixmap(x,0,pm); return
        src,_=self._texture(pm,"torso")
        out=rig.warp_body(src,dx,dy,rc.get("neck_y",.43),rc.get("seat_y",.79))
        p.drawImage(QPointF(x,0),self._rig_image(out))

    def _head_map(self, x, y):
        """身体图坐标 -> 当前头部姿态（含头旋转与整体倾斜）；返回 (x, y, 缩放)。"""
        tr = getattr(self, "_head_tr", None)
        scl = 1.0
        if tr is not None:
            pt = tr.map(QPointF(x, y))
            x, y = pt.x(), pt.y()
            scl = math.hypot(tr.m11(), tr.m12())
        dx, dy = self._body_delta()
        return x+dx, y+dy, scl

    def _neck_patch_pm(self):
        """从身体图裁出领口真实像素做脖子补丁：颜色/描边与身体完全一致。"""
        src = getattr(self, "headless_pm", None)
        if src is None or src.isNull():
            return None
        key = ("neck_patch", src.cacheKey())
        got = self._rig_cache.get(key)
        if got is not None:
            return got
        mc = self.cfg.get("music_dance", {})
        h = src.height()
        y0 = int(h * float(mc.get("neck_src_top", 0.410)))
        y1 = int(h * float(mc.get("neck_src_bottom", 0.620)))
        patch = src.copy(0, y0, src.width(), max(1, y1 - y0))
        self._rig_cache[key] = patch
        return patch

    def _draw_neck(self, p):
        """脖子补丁：垫在头下面。头抬起时露出的是身体自身像素，不会漏出透明缝。"""
        if getattr(self, "music_t", 0.0) <= 0.01:
            return
        mc = self.cfg.get("music_dance", {})
        if not mc.get("neck_patch", True):
            return
        patch = self._neck_patch_pm()
        if patch is None:
            return
        w = self._content_width()
        h = self.body_h or self.height()
        x = (w - patch.width()) / 2.0
        top = h * float(mc.get("neck_patch_top", 0.375))
        height = h * float(mc.get("neck_patch_height", 0.245))
        p.drawPixmap(QRectF(x, top, patch.width(), height), patch,
                     QRectF(0, 0, patch.width(), patch.height()))

    def _draw_head(self, p):
        """头部绕脖子（底边固定）左右转：顶边横移+压缩，形成透视梯形。"""
        pm = self.head_pm
        lc = self.cfg.get("lip", {})
        # 控鼠吐舌时默认保留完整头图：这样下巴线/嘴线不会整段消失。
        # 只有明确开启 use_nomouth_when_tongue 时，才切到无嘴版本头图。
        if (lc.get("enabled", False) and self.head_nomouth_pm is not None
                and self._tongue_visible()
                and lc.get("use_nomouth_when_tongue", False)):
            pm = self.head_nomouth_pm
        if pm is None or pm.isNull():
            return
        yaw = self.head_yaw
        theta = yaw * math.radians(16.0)
        st = math.sin(theta)
        sx = 0.88 + 0.12 * math.cos(theta)        # 侧转压缩到 0.88
        w0, h0 = float(pm.width()), float(pm.height())
        dx_top = st * w0 * 0.068                  # 顶边横移
        t = abs(st) * w0 * 0.045                  # 顶边内收
        cx_t = w0 / 2.0 + dx_top
        top = 0.0
        # 虚拟底边略低于图像底，让下巴线也跟着头一起动，避免"头动下巴不动"的撕裂感
        bot = h0 * 1.05
        if self.music_t > 0.0:
            mc = self.cfg.get("music_dance", {})
            # 真实上下点头：顶边和底边同移（整头平移，不变形），避免脖子破面。
            amp = float(mc.get("nod_px", 9.0)) * max(.1, self.scale)
            if mc.get("beat_sync", True) and self.beat_tracker:
                since = time.monotonic() - self.nod_hit_at
                if since <= 2.6:
                    # 拍点驱动：快速低头、缓慢回位，全程不抬头（避免仰头破面）。
                    dur = min(0.38, max(0.16, self.nod_beat_interval * 0.55))
                    u = min(1.0, max(0.0, since / dur))
                    wave = math.sin(math.pi * u) * amp
                else:
                    # 纯音乐无鼓点：退回固定周期，仍然只低头。
                    wave = max(0.0, math.sin(self.music_nod_phase)) * amp
            else:
                nod = math.sin(self.music_nod_phase)
                up_ratio = float(mc.get("nod_up_ratio", 1.0))
                wave = nod * amp * (up_ratio if nod < 0 else 1.0)
            top += self.music_t * wave
            bot += self.music_t * wave
        src_q = QPolygonF([QPointF(0, 0), QPointF(w0, 0), QPointF(w0, h0), QPointF(0, h0)])
        dst_q = QPolygonF([QPointF(cx_t - w0 * sx / 2 + t, top),
                           QPointF(cx_t + w0 * sx / 2 - t, top),
                           QPointF(w0, bot), QPointF(0.0, bot)])
        tr = QTransform()
        ok = QTransform.quadToQuad(src_q, dst_q, tr)
        if not ok:
            tr = QTransform()
            tr.translate(dx_top * 0.6, 0)
        # 静态水平微调：负值左移 / 正值右移。加在变换上，整头（含下巴线/眼睛/舌头跟随）一起平移，
        # 不改鼠标跟随与音乐摇摆，也不会造成倾斜破面。
        head_dx = float(self.cfg.get("head_dx", 0.0)) * max(0.1, self.scale)
        if head_dx:
            tr.translate(head_dx, 0)
        self._head_tr = tr
        p.save()
        p.setTransform(tr, True)
        opening=self._speech_mouth.opening
        if opening>=.025 and not self._tongue_visible() and pm is self.head_pm:
            src,_=self._texture(pm,"speech_head")
            p.drawImage(QPointF(0,0),self._rig_image(deform_speech_mouth(src,opening,self._speech_mouth.phase)))
        else:
            p.drawPixmap(0, 0, pm)
        p.restore()

    def _draw_tail(self, p):
        """尾巴：曲线版（程序绘制锥形 + 统一描边 + S 型摆动）或素材版。"""
        tc = self.tail_cfg
        if not tc.get("enabled", True):
            return
        if tc.get("style", "sprite") == "bone":
            self._draw_tail_bone(p)
            return
        if tc.get("style", "sprite") == "curve":
            self._draw_tail_curve(p)
            return
        pm = self.tail_pm
        if not tc.get("enabled", True) or pm is None or pm.isNull():
            return
        w, h = self._content_width(), self.height()
        bw = self.body_pm.width() if self.body_pm else w
        bh = self.body_h or h
        left = tc.get("left", 0.7213) * bw
        top = tc.get("top", 0.4839) * bh
        tw, th = pm.width(), pm.height()
        amp = tc.get("amp", 0.030) * bh
        seg = max(2, int(tc.get("seg", 5)))
        ph = self.tail_phase
        cx = tc.get("center_x", 0.449) * bw
        shift = tc.get("flip_shift", 0.10) * bw * self.tail_flip
        scale_x = 1.0 - 2.0 * self.tail_flip
        try:
            warped = self._tail_warp(ph, amp)
        except Exception:
            warped = None
        if warped is not None:
            # 换边：绕身体中轴整幅镜像，瞬切（不再做压缩过渡，避免尾巴被压成细线/断裂）
            flip = float(getattr(self, "tail_flip", 0.0))
            p.save()
            if flip >= 0.5:
                p.translate(cx * 2.0 + shift, 0)
                p.scale(-1.0, 1.0)
            else:
                p.translate(shift, 0)
            p.drawPixmap(QPointF(left, top), warped)
            p.restore()
            return
        p.save()
        p.translate(cx + shift, 0)
        p.scale(scale_x, 1.0)
        p.translate(-cx, 0)
        for k in range(0, th, seg):
            t = 1.0 - (k + seg * 0.5) / th
            off = amp * (t ** 1.7) * math.sin(ph - t * 2.6)
            sh = min(seg + 1, th - k)
            p.drawPixmap(QRectF(left + off, top + k, tw, sh), pm, QRectF(0, k, tw, sh))
        p.restore()

    def _draw_claw_sign(self,p,front=False):
        """Draw the indexed sprite behind the character in logical window coordinates."""
        if self.sign_state=="hidden" or not self._sign_texture:return
        frames=self._sign_grips if front else self._sign_texture
        index=sr.frame_index(self.sign_t,len(frames))
        im=frames[index]
        if self._task_active and not front:
            if index not in self._task_frames:
                self._task_frames[index]=sign_text.render(im,self._sign_manifest,index,self._task_text,getattr(self,'_task_sub',None),getattr(self,'_task_head',None))
            im=self._task_frames[index]
        p.save();p.setTransform(QTransform(),False)
        p.setRenderHint(QPainter.SmoothPixmapTransform,True)
        m=self._sign_manifest
        sx,sy=self._arm_body_anchor("right","shoulder_uv")
        k=(self.body_h/m["reference_body_height"])*(self.person_scale/m["reference_person_scale"])
        px,py=m["pivot"];cw,ch=m["canvas"]
        p.drawPixmap(QRectF(sx-px*k,sy-py*k,cw*k,ch*k),im,QRectF(im.rect()))
        p.restore()
        if (not front and self._task_active and self.sign_state=='hold' and self._task_paths
                and self._task_event and self._task_event.get('verify_agent') and self.isVisible()):
            # Only record after drawing the full board, never at queue/animation start.
            try:task_notify.mark_verification_painted(self._task_paths[0].parent,self._task_event)
            except OSError:pass

    def _sign_arm_opacity(self,side):
        if side!="right" or self.sign_state=="hidden" or not self._sign_texture:return 1.
        return sr.normal_arm_opacity(self.sign_t)

    def _draw_tail_bone(self, p):
        """骨链尾巴：从臀部沿 N 段逐段求方向，每段角度 = 基础弧 + 带相位延迟的摆动。
        根固定在身后，尖端宽度自然收到 w1（不再是突刺）。"""
        tc = self.tail_cfg
        bw = self.body_pm.width() if self.body_pm else self._content_width()
        bh = self.body_h or self.height()
        # One anatomical root for both directions, behind the seated pelvis.
        ox = tc.get("root_x", .449)*bw
        oy = tc.get("root_y", .85)*bh
        length = tc.get("bone_len", .46)*bh
        nseg=max(12,int(tc.get("bone_seg",34)))
        w0=tc.get("curve_r0",.078)*bw
        w1=tc.get("curve_r1",.014)*bw
        edge=tc.get("curve_edge",1.4)
        side=1.-2.*self.tail_flip
        chain=rig.tail_chain((ox,oy),length,nseg,side,self.tail_phase,self._tail_curl,math.radians(tc.get("bone_amp",14.)))
        pts=[]
        for i,(x,y,a) in enumerate(chain):
            t=i/nseg; wid=w0*(1.-t)**.95+w1
            pts.append((x,y,a,wid))

        # 左右轮廓点：沿法线偏开半径，尖端用短折线收口，整条尾巴是单一闭合路径
        left, right = [], []
        for px_, py_, pa, pr in pts:
            nx, ny = -math.sin(pa), math.cos(pa)
            left.append(QPointF(px_ + nx * pr, py_ + ny * pr))
            right.append(QPointF(px_ - nx * pr, py_ - ny * pr))

        path = QPainterPath()
        path.moveTo(left[0])
        for q in left[1:]:
            path.lineTo(q)
        # 尖端：绕末端中心从左侧回勾到右侧
        ex, ey, ea, er = pts[-1]
        for k in range(1, 6):
            ang = ea + math.pi * 0.5 - math.pi * k / 5.0
            path.lineTo(ex + math.cos(ang) * er, ey + math.sin(ang) * er)
        for q in reversed(right):
            path.lineTo(q)
        path.closeSubpath()

        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        grad = QLinearGradient(ox, oy, pts[-1][0], pts[-1][1])
        grad.setColorAt(0.0, QColor(tc.get("color_hi", "#8BDB7E")))
        grad.setColorAt(1.0, QColor(tc.get("color", "#7BCF6E")))
        p.setBrush(QBrush(grad))
        pen = QPen(QColor(tc.get("edge", "#2E3827")))
        pen.setWidthF(max(1.5, edge * 2.0))
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawPath(path)
        p.restore()

    def _draw_tail_curve(self, p):
        """曲线尾巴：静态离屏图 + 逐行横向摆动，形成随机 S 型游动。"""
        tc = self.tail_cfg
        pm = getattr(self, "_tail_curve_pm", None)
        if pm is None or pm.isNull():
            pm = self._build_tail_pixmap()
            self._tail_curve_pm = pm
        if pm is None or pm.isNull():
            return
        sway = tc.get("sway", 0.030)
        bh = self.body_h or self.height()
        if sway <= 0.001 or bh <= 1:
            p.drawPixmap(0, 0, pm)
            return
        amp = sway * bh
        ph = getattr(self, "tail_phase", 0.0)
        key = int(ph * 8)
        cache = getattr(self, "_tail_warp_curve", None)
        if cache is None or getattr(self, "_tail_warp_key", None) != key:
            w, h = pm.width(), pm.height()
            out = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
            out.fill(0)
            pp = QPainter(out)
            pp.setRenderHint(QPainter.SmoothPixmapTransform, True)
            # 尾巴实际纵向范围（根部到下端点），摆动按这段归一，尾尖最大
            y_root = tc.get("curve_oy", 0.895) * bh
            y_tip = y_root + tc.get("curve_ty", -0.425) * bh
            span = max(1.0, abs(y_root - y_tip))
            seg = 3
            for y0 in range(0, h, seg):
                t = (y_root - y0) / span          # 0=根，1=尖
                t = max(0.0, min(1.0, t))
                off = amp * (t ** 1.8) * math.sin(ph - t * 3.2)
                sh = min(seg, h - y0)
                pp.drawPixmap(QRectF(off, y0, w, sh), pm, QRectF(0, y0, w, sh))
            pp.end()
            self._tail_warp_curve = QPixmap.fromImage(out)
            self._tail_warp_key = key
            cache = self._tail_warp_curve
        p.drawPixmap(0, 0, cache)

    def _build_tail_pixmap(self):
        tc = self.tail_cfg
        bw = self.body_pm.width() if self.body_pm else self._content_width()
        bh = self.body_h or self.height()
        ox = tc.get("curve_ox", 0.700) * bw
        oy = tc.get("curve_oy", 0.945) * bh
        c1 = (tc.get("curve_c1x", 0.165) * bw, tc.get("curve_c1y", -0.135) * bh)
        c2 = (tc.get("curve_c2x", 0.195) * bw, tc.get("curve_c2y", -0.330) * bh)
        tp = (tc.get("curve_tx", 0.010) * bw, tc.get("curve_ty", -0.425) * bh)
        r0 = tc.get("curve_r0", 0.072) * bw
        r1 = tc.get("curve_r1", 0.015) * bw
        edge_w = tc.get("curve_edge", 2.6)
        N = 64
        pts = []
        for i in range(N + 1):
            t = i / float(N)
            u = 1.0 - t
            x = 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * tp[0]
            y = 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * tp[1]
            r = r0 * (1.0 - t) ** 0.85 + r1
            if t > 0.84:
                r *= max(0.25, 1.0 - (t - 0.84) / 0.16 * 0.75)
            pts.append((ox + x, oy + y, r))

        pm = QPixmap(self._content_width(), self.height())
        pm.fill(Qt.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.Antialiasing, True)
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(tc.get("edge", "#2E3827")))
        for x, y, r in pts:
            q.drawEllipse(QPointF(x, y), r + edge_w, r + edge_w)
        grad = QLinearGradient(ox, oy, ox + tp[0], oy + tp[1])
        grad.setColorAt(0.0, QColor(tc.get("color_hi", "#8BDB7E")))
        grad.setColorAt(1.0, QColor(tc.get("color", "#7BCF6E")))
        q.setBrush(QBrush(grad))
        for x, y, r in pts:
            q.drawEllipse(QPointF(x, y), r, r)
        q.end()
        return pm

    def _tail_warp(self, phase, amp):
        if np is None or self.tail_pm is None or self.tail_pm.isNull():
            return None
        src = getattr(self, "_tail_np", None)
        if src is None:
            img = self.tail_pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            h_ = img.height()
            w_ = img.width()
            src = np.frombuffer(img.constBits(), np.uint8, count=h_ * w_ * 4).reshape(h_, w_, 4).copy()
            self._tail_np = src
        h_, w_ = src.shape[:2]
        ys = np.arange(h_, dtype=np.float32)
        t = 1.0 - (ys + 0.5) / h_                 # 0=根，1=尾尖
        # S 型：沿长度相位递进，根部微动、尾尖大幅摆，形成波浪而非整体平移
        off = amp * (0.12 + 0.88 * np.power(t, 1.45)) * np.sin(phase - t * 4.2)
        # 亚像素双线性重采样，边缘平滑无台阶
        yy, xx = np.mgrid[0:h_, 0:w_].astype(np.float32)
        xs = xx + off[:, None]
        out = np.zeros((h_, w_, 4), np.float32)
        coords = np.stack([yy, xs], axis=0)
        for c in range(4):
            out[..., c] = ndimage.map_coordinates(
                src[..., c].astype(np.float32), coords, order=1, mode="constant", cval=0.0)
        out = np.ascontiguousarray(np.clip(out, 0, 255).astype(np.uint8))
        img = QImage(out.data, w_, h_, w_ * 4, QImage.Format_RGBA8888)
        return QPixmap.fromImage(img.copy())

    # ---------- 绘制 ----------
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing);p.setRenderHint(QPainter.SmoothPixmapTransform)
        renderer=self._characters.entries[self._shift.current][1]
        if self._shift.start is not None:
            # Render each character into a transparent buffer; existing rig resets its transform.
            pm=QPixmap(self.size());pm.fill(Qt.transparent);q=QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing);q.setRenderHint(QPainter.SmoothPixmapTransform)
            if renderer is None:self._paint_axi_scene(q)
            else:renderer(self,q)
            q.end();p.drawPixmap(int(self._shift.offset(time.monotonic(),self.width())),0,pm)
        elif renderer is None:self._paint_axi_scene(p)
        else:renderer(self,p)
        self._draw_tiles(p);p.end()

    def _paint_axi_scene(self,p):
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        lean = getattr(self, "body_lean", 0.0)
        p.save()
        # 人物整体缩放（键盘/鼠标不缩放，在各自绘制里反向放大回来）
        ps = getattr(self, "person_scale", 1.0)
        if abs(ps - 1.0) > 1e-3:
            p.translate(self._content_width() * 0.5, self.height())
            p.scale(ps, ps)
            p.translate(-self._content_width() * 0.5, -self.height())
        self._draw_tail(p)
        self._draw_claw_sign(p)

        # 身体（头以下）+ 独立头部（可转头）
        body = self.body_pm
        if body is not None:
            x = (self._content_width() - body.width()) // 2
            if self.headless_pm is not None:
                self._draw_deformed_body(p,self.headless_pm)
            else:
                p.drawPixmap(x,0,body)
        self._draw_arms(p, draw_hand=False)
        p.save()
        p.setTransform(self._lean_transform(),True)
        self._draw_neck(p)
        self._draw_head(p)
        p.restore()

        self._draw_eyes(p)
        self._draw_claw_sign(p,front=True)
        self._draw_props(p)
        self._draw_arms(p, draw_arm=False)    # 手补在键盘之上
        self._draw_hands(p)
        self._draw_tongue(p)
        self._draw_idle_tongue(p)
        self._draw_mouth(p)
        self._draw_lip(p)
        self._draw_zzz(p)
        self._draw_music_note(p)
        p.restore()
        delete_visual.draw(p,self._delete_pose,self._content_width(),self.height())

    def _scale_pt_win(self, x, y):
        """窗口坐标 -> 人物缩放后的窗口坐标（底部中心为锚点）。"""
        ps = getattr(self, "person_scale", 1.0)
        if abs(ps - 1.0) < 1e-3:
            return x, y
        ax, ay = self._content_width() * 0.5, self.height()
        return ax + (x - ax) * ps, ay + (y - ay) * ps

    def _inv_scale_pt(self, x, y):
        """把屏幕/窗口坐标换算进「人物缩放空间」，让手、舌头能对准没缩放的键盘鼠标。"""
        ps = getattr(self, "person_scale", 1.0)
        if abs(ps - 1.0) < 1e-3:
            return x, y
        ax, ay = self._content_width() * 0.5, self.height()
        return (x - ax) / ps + ax, (y - ay) / ps + ay

    def _win_to_body(self, x, y):
        """窗口坐标 -> 人物缩放空间的坐标（身体图层所在空间）。"""
        ps = getattr(self, "person_scale", 1.0)
        ax, ay = self._content_width() * 0.5, self.height()
        return (x - ax) / ps + ax, (y - ay) / ps + ay

    def _body_to_win(self, x, y):
        """人物缩放空间（身体图层坐标）-> 窗口坐标。"""
        ps = getattr(self, "person_scale", 1.0)
        ax, ay = self._content_width() * 0.5, self.height()
        return (x - ax) * ps + ax, (y - ay) * ps + ay

    def _anchor(self, *path, default=None):
        """从 assets/_anchors.json 取自动测量的锚点。"""
        cur = getattr(self, "asset_anchors", {}) or {}
        for k in path:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur

    def _draw_skinned_arms(self,p,draw_arm,draw_hand):
        """Draw complete arms once, above keyboard; no independently resized paw."""
        if not draw_hand: return
        ac=self.arm_cfg; rc=self.cfg.get("rig",{}); w,h=self._content_width(),self.height()
        p.save();p.setTransform(QTransform(),False)
        p.setRenderHint(QPainter.SmoothPixmapTransform,True)
        for side in ("left","right"):
            opacity=self._sign_arm_opacity(side)
            if opacity<=0.:continue
            p.setOpacity(opacity)
            meta=self.arm_sprite_info.get(side); pm=self.arm_sprite_pm.get(side)
            if not meta or pm is None or pm.isNull(): continue
            shoulder=self._arm_body_anchor(side,"shoulder_uv")
            ht=self.hand_pos.get(side)
            hx,hy=(ht["x"]*w,ht["y"]*h) if ht else self._arm_body_anchor(side,"rest_uv")
            deleting=side=="right" and self._delete_pose is not None
            if deleting:
                wx,wy=self._delete_pose["wrist"];hx,hy=wx*w,wy*h
            press=float(self.hand_press.get(side,0.))  # contact solver already compensates finger flex
            fp=list(self.finger_press.get(side,[0.]*4)); fp=(fp+[0.]*4)[:4]
            if max(fp)<.001 and press>0.: fp=[press,press*.72,press*.86,press*.55]
            src,centers=self._texture(pm,"arm_full_"+side)
            kx=ac.get("sprite_w",.078)*self.scale
            bend=getattr(self,"_elbow_bends",{}).get(side,ac.get("bend_px",1.1)*self.scale)
            angle=getattr(self,"_wrist_angles",{}).get(side,0.)
            u=self._curious_amount()
            if deleting:fp=[.65]*4;press=0.;u=0.;angle=-.35
            p.setOpacity(opacity*(1-u))
            # Negative bend creates an outward elbow while typing.
            out,rect=rig.skin_user_limb(src,centers,meta,shoulder,(hx,hy),1 if side=="left" else -1,fp,kx,ac.get("hand_scale",.93),bend,angle,rc.get("skin_quality",2),rc.get("finger_flex",.22))
            im=self._rig_image(out);p.drawImage(QRectF(*rect),im,QRectF(im.rect()))
            self.__dict__.setdefault("_arm_end",{})[side]=(hx,hy)
            self.__dict__.setdefault("_hand_draw",{})[side]=(hx,hy,meta["w"]*kx*ac.get("hand_scale",.93),(meta["h"]-meta["wrist_row"])*kx*ac.get("hand_scale",.93))
            if u>0.:
                pm=self._idle_pose_pm[side]; root=self._idle_pose_meta[side]["root"]
                k=self.body_h*self.person_scale/940.
                p.setOpacity(opacity*u)
                p.drawPixmap(QRectF(shoulder[0]-root[0]*k,shoulder[1]-root[1]*k,pm.width()*k,pm.height()*k),pm,QRectF(pm.rect()))
        p.restore()

    def _draw_arms(self, p, draw_arm=True, draw_hand=True):
        """从身体轮廓伸出的锥形手臂，向上无缝接进身体、向下压在手掌上。"""
        ac = self.arm_cfg
        if not ac.get("enabled", False):
            return
        if ac.get("mode")=="sprite_bone" and self.cfg.get("rig",{}).get("enabled",True):
            self._draw_skinned_arms(p,draw_arm,draw_hand)
            return
        # 用窗口坐标绘制：否则会被 person_scale 再压一次，config 里的位置全部失真
        p.save()
        p.setTransform(QTransform(), False)
        w, h = self._content_width(), self.height()
        if ac.get("mode") in ("sprite", "sprite_bone"):
            # 整块手臂素材：sprite=整体相似变换；sprite_bone=沿主轴切段贴骨链，可弯曲+呼吸
            bone = ac.get("mode") == "sprite_bone"
            self._arm_end = {}
            info = getattr(self, "arm_sprite_info", {}) or {}
            pms = getattr(self, "arm_sprite_pm", {}) or {}
            for side in ("left", "right"):
                opacity=self._sign_arm_opacity(side)
                if opacity<=0.:continue
                p.setOpacity(opacity)
                sp = pms.get(side)
                meta = info.get(side)
                sh = ac.get("shoulder", {}).get(side)
                if sp is None or not meta or not sh:
                    continue
                sx, sy = self._lean_map(sh["x"] * w, sh["y"] * h)
                ht = (ac.get("hand_target") or {}).get(side) \
                    or (self.hands_cfg.get("base") or {}).get(side) or {"x": 0.5, "y": 0.88}
                press = float(self.hand_press.get(side, 0.0))
                depth = float(ac.get("press_px", 5.0))
                hx, hy = self._lean_map(ht["x"] * w, ht["y"] * h + press * depth)
                if not bone:
                    p0 = (meta["top_x"] * sp.width(), 0.0)
                    p1 = (meta["bottom_x"] * sp.width(),
                          sp.height() * float(ac.get("hand_at", 0.96)))
                    v0 = (p1[0] - p0[0], p1[1] - p0[1])
                    v1 = (hx - sx, hy - sy)
                    l0 = math.hypot(*v0) or 1.0
                    l1 = math.hypot(*v1) or 1.0
                    k = l1 / l0 * float(ac.get("sprite_scale", 1.0))
                    ang = math.atan2(v1[1], v1[0]) - math.atan2(v0[1], v0[0])
                    tr = QTransform()
                    tr.translate(sx, sy)
                    tr.rotate(math.degrees(ang))
                    tr.scale(k, k)
                    tr.translate(-p0[0], -p0[1])
                    p.save()
                    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                    p.setTransform(tr, False)
                    p.drawPixmap(0, 0, sp)
                    p.restore()
                    self._arm_end[side] = (hx, hy)
                    continue
                # ---- 上臂骨链：肩 -> 肘控制点 -> 腕 ----
                up_pm = (getattr(self, "arm_upper_pm", {}) or {}).get(side) or sp
                sw, sh_px = up_pm.width(), up_pm.height()
                kx = float(ac.get("sprite_w", 0.135)) * (sp.width() / max(1, sw))
                mx0 = meta.get("mid_x", 0.5) * sw
                if draw_arm:
                    # 骨链终点比手腕再往下 hand_overlap，手臂末端插进手掌内部，
                    # 手掌按压下沉/倾斜时不会在腕口撕出缝
                    hxa = hx
                    hya = hy + float(ac.get("hand_overlap", 8.0))
                    outward = -1.0 if side == "left" else 1.0
                    bend = float(ac.get("bend_px", 6.0))
                    br = math.sin(time.time() * 1.7 + (0.0 if side == "left" else 1.9)) \
                        * float(ac.get("breath_px", 1.4))
                    cx = (sx + hxa) * 0.5 + outward * (bend + br)
                    cy = (sy + hya) * 0.5 + (hya - sy) * float(ac.get("elbow_dy", 0.06))
                    n = max(6, int(ac.get("seg", 16)))
                    pts = []
                    for i in range(n + 1):
                        t = i / n
                        u = 1.0 - t
                        pts.append((u * u * sx + 2 * u * t * cx + t * t * hxa,
                                    u * u * sy + 2 * u * t * cy + t * t * hya))
                    seg_h = sh_px / n
                    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                    for i in range(n):
                        x0, y0 = pts[i]
                        x1, y1 = pts[i + 1]
                        mx, my = (x0 + x1) * 0.5, (y0 + y1) * 0.5
                        seg = math.hypot(x1 - x0, y1 - y0) or 0.1
                        ang = math.degrees(math.atan2(y1 - y0, x1 - x0)) - 90.0
                        ky = (seg / seg_h) * float(ac.get("overlap", 1.10))
                        p.save()
                        p.translate(mx, my)
                        p.rotate(ang)
                        p.scale(kx, ky)
                        p.drawPixmap(QRectF(-mx0, -seg_h * 0.5, sw, seg_h),
                                     up_pm, QRectF(0, i * seg_h, sw, seg_h))
                        p.restore()
                # ---- 肩球：素材圆头太扁，程序补一个饱满的圆肩，坐实「手臂长在身上」 ----
                if draw_arm and ac.get("shoulder_ball", True):
                    kw = 116.0 * kx
                    rr = kw * float(ac.get("shoulder_ball_k", 0.72))
                    p.save()
                    p.setRenderHint(QPainter.Antialiasing, True)
                    p.setPen(QPen(QColor(ac.get("line_color", "#2E3827")),
                                  float(ac.get("line", 2.6)), Qt.SolidLine,
                                  Qt.RoundCap, Qt.RoundJoin))
                    p.setBrush(QBrush(QColor(ac.get("color", "#7BCF6E"))))
                    p.drawEllipse(QPointF(sx, sy), rr, rr * 0.95)
                    p.restore()
                # ---- 手部关节：绕腕点旋转 + 按压压扁 ----
                hand_pm_layer = (getattr(self, "hand_sprite_pm", {}) or {}).get(side)
                if draw_hand and hand_pm_layer is not None:
                    hw, hh = hand_pm_layer.width(), hand_pm_layer.height()
                    hk = kx * float(ac.get("hand_scale", 1.0))
                    tilt = float(ac.get("hand_tilt", 7.0)) * press * (-1.0 if side == "left" else 1.0)
                    sqy = 1.0 - float(ac.get("hand_squash", 0.07)) * press
                    ax = meta.get("hand_top_x", 0.5) * hw
                    p.save()
                    p.translate(hx, hy)
                    p.rotate(tilt)
                    p.scale(hk, hk * sqy)
                    jot = (getattr(self, "hand_joints", {}) or {}).get(side)
                    palm_pm = (jot or {}).get("palm_pm")
                    if palm_pm is not None and not palm_pm.isNull():
                        # 掌部固定，指根以下逐指绕轴弯（打字时压下）
                        p.drawPixmap(QRectF(-ax, 0, palm_pm.width(), palm_pm.height()),
                                     palm_pm, QRectF(0, 0, palm_pm.width(), palm_pm.height()))
                        amax = float(ac.get("finger_deg", 12.0))
                        for fi, fj in enumerate(jot.get("fingers", [])):
                            fpm = fj.get("pm")
                            if fpm is None or fpm.isNull():
                                continue
                            ang = amax * float(fj.get("amp", 1.0)) * press \
                                * (-1.0 if side == "right" else 1.0)
                            sq = 1.0 - float(ac.get("finger_squash", 0.14)) \
                                * float(fj.get("amp", 1.0)) * press
                            fw = fj.get("w", 0)
                            fh = fj.get("h", 0)
                            p.save()
                            p.translate(fj["x"] + fw * 0.5 - ax, fj["y"])
                            p.rotate(ang)
                            p.scale(1.0, sq)
                            p.drawPixmap(QRectF(-fw * 0.5, 0, fw, fh), fpm,
                                         QRectF(0, 0, fw, fh))
                            p.restore()
                    else:
                        p.drawPixmap(QRectF(-ax, 0, hw, hh),
                                     hand_pm_layer, QRectF(0, 0, hw, hh))
                    p.restore()
                    self.__dict__.setdefault("_hand_draw", {})[side] = (hx, hy, hw * kx, hh * kx)
                self._arm_end[side] = (hx, hy)
            p.restore()
            return
        bh = self.body_h or h
        edge = QColor(ac.get("edge", "#2E3827"))
        lw = max(2.4, ac.get("line", 2.2) * (self.height() / 350.0))
        root_w = ac.get("width_px", 0.0) or ac.get("width", 0.052) * bh
        wrist_w = ac.get("wrist_px", 0.0) or ac.get("wrist", 0.034) * bh
        bend = ac.get("bend", 0.012) * w
        grip = ac.get("grip", 0.30)
        hand_draw = getattr(self, "_hand_draw", {})
        p.setRenderHint(QPainter.Antialiasing, True)

        for side in ("left", "right"):

            opacity=self._sign_arm_opacity(side)

            if opacity<=0.:continue

            p.setOpacity(opacity)
            sh = ac.get("shoulder", {}).get(side)
            if not sh:
                continue
            hd = hand_draw.get(side)
            hp = self.hand_pos.get(side) or {"x": 0.5, "y": 0.78}
            if hd:
                # 手臂末端塞到掌心中段（不是腕口），由手掌素材整体盖住，绝不会露缝
                ex = hd[0]
                ey = hd[1] + hd[3] * float(ac.get("end_grip", 0.45))
            else:
                ex, ey = hp["x"] * w, hp["y"] * h + bh * float(ac.get("end_extend", 0.022))
            # 只沿竖直方向往下多插一段：沿手臂方向推会把末端推到掌心外侧，造成错位
            pad = float(ac.get("end_pad", 8.0))
            if pad > 0:
                ey += pad
            if not hasattr(self, "_arm_end"):
                self._arm_end = {}
            self._arm_end[side] = (ex, ey)
            # 肩点：config 给了就用 config（可左右对称微调），没给才用素材锚点
            auto = None if sh.get("x") is not None else self._anchor(
                "body", "shoulder_left" if side == "left" else "shoulder_right")
            if auto is not None:
                sx, sy = self._body_to_win(auto * (self.body_pm.width() if self.body_pm else w),
                                          sh["y"] * h)
                ins = float(ac.get("shoulder_inset_px", 0.0))
                sx += ins if side == "left" else -ins
            else:
                sx, sy = sh["x"] * w, sh["y"] * h
            sx, sy = self._lean_map(sx, sy)
            outward = -1.0 if side == "left" else 1.0
            # 二次贝塞尔：肘部朝外微鼓再收回，避免与身体轮廓平行形成双线
            cx = (sx + ex) / 2 + outward * bend
            cy = (sy + ey) / 2 + (ey - sy) * 0.10
            # 末段方向对齐手掌中轴：控制点向 ex 收，使手腕处近似垂直切入腕口
            cx = cx + (ex - cx) * ac.get("wrist_align", 0.55)

            def pt(t):
                u = 1 - t
                return (u * u * sx + 2 * u * t * cx + t * t * ex,
                        u * u * sy + 2 * u * t * cy + t * t * ey)

            n = 22
            lp, rp = [], []
            for i in range(n + 1):
                t = i / n
                x0, y0 = pt(t)
                xa, ya = pt(min(1.0, t + 0.02))
                xb, yb = pt(max(0.0, t - 0.02))
                tx, ty = xa - xb, ya - yb
                ln = math.hypot(tx, ty) or 1.0
                nx2, ny2 = -ty / ln, tx / ln
                # 剖面：肩部略收、上臂最粗、手腕收细（圆柱手臂太生硬）
                if t < 0.30:
                    prof = 1.06 - 0.06 * (t / 0.30)     # 根部略外扩，融进身体轮廓
                else:
                    prof = 1.0 - (1.0 - wrist_w / max(root_w, 0.01)) * ((t - 0.30) / 0.70)
                r = root_w * prof * 0.5
                lp.append(QPointF(x0 + nx2 * r, y0 + ny2 * r))
                rp.append(QPointF(x0 - nx2 * r, y0 - ny2 * r))

            # 与身体同色：从身体主体的实心绿取色，落在描边上就跳过
            skin = QColor(ac.get("color", "#65DD76"))
            img = getattr(self, "_body_img", None)
            if img is not None:
                pr = ac.get("skin_probe", {}).get(side, {})
                cx0 = int(pr.get("x", 0.22) * img.width())
                cy0 = int(pr.get("y", 0.72) * img.height())
                # 5x5 邻域取中位数，避开高光点导致手臂比身体亮
                vals = []
                for dy in (-2, -1, 0, 1, 2):
                    for dx in (-2, -1, 0, 1, 2):
                        c = img.pixelColor(max(0, min(img.width() - 1, cx0 + dx)),
                                           max(0, min(img.height() - 1, cy0 + dy)))
                        if c.alpha() > 200:
                            vals.append((c.red(), c.green(), c.blue()))
                if vals:
                    vals.sort(key=lambda t: t[0] + t[1] + t[2])
                    r_, g_, b_ = vals[len(vals) // 2]
                    skin = QColor(r_, g_, b_)
            poly = QPainterPath()
            poly.addPolygon(QPolygonF(lp + rp[::-1]))
            poly.closeSubpath()
            # 两端补圆头，根部圆润融进身体，不会出现平头断口
            c0 = QPainterPath()
            # 肩部圆头压扁成横向椭圆，避免在肩线冒出一个圆鼓包
            c0.addEllipse(QPointF(*pt(0.0)), root_w * 0.50, root_w * 0.30)
            c1 = QPainterPath()
            c1.addEllipse(QPointF(*pt(1.0)), wrist_w * 0.5, wrist_w * 0.5)
            full = poly.united(c0).united(c1)
            # 竖直渐变：上下两端各取身体同高度处的颜色，让手臂和身体渐变完全贴合
            brush = QBrush(skin)
            img2 = getattr(self, "_body_img", None)
            if img2 is not None and not img2.isNull() and ac.get("use_probe", True):
                bw2 = float(img2.width())
                bh2 = float(img2.height())

                def pick(px, py, side_):
                    # 统一从左侧镜像采样：右手臂直接沿用左臂同高度的身体色，避免采到右侧描边
                    mx = px if side_ == "left" else (w - px)
                    bx = (mx / max(1.0, w) * bw2) - 10.0
                    by = ((py - float(self.body_bob)) / max(1.0, bh) * bh2)
                    bx = max(0, min(bw2 - 1, bx))
                    by = max(0, min(bh2 - 1, by))
                    # 5x5 里挑最亮的实心像素，避开描边与阴影线
                    best, bestv = None, -1.0
                    for dy in (-2, -1, 0, 1, 2):
                        for dx in (-2, -1, 0, 1, 2):
                            c = img2.pixelColor(max(0, min(int(bw2) - 1, int(bx) + dx)),
                                                max(0, min(int(bh2) - 1, int(by) + dy)))
                            if c.alpha() <= 200:
                                continue
                            if not (c.green() > c.red() + 20 and c.green() > c.blue() + 20):
                                continue   # 排除肚皮黄、描边
                            v = c.green() - 0.5 * abs(c.red() - c.blue())
                            if v > bestv:
                                best, bestv = c, v
                    if best is None or bestv < 70:
                        return QColor(0, 0, 0, 0)
                    return best

                ca, cb = pick(sx, sy, side), pick(ex, ey, side)
                if ca.alpha() <= 200:
                    ca = cb
                if cb.alpha() <= 200:
                    cb = ca.lighter(104)
                if ca.alpha() > 200:
                    g = QLinearGradient(sx, sy, ex, ey)
                    g.setColorAt(0.0, ca)
                    g.setColorAt(1.0, cb)
                    brush = QBrush(g)
            p.setPen(Qt.NoPen)
            p.setBrush(brush)
            p.drawPath(full)
            # 内侧暗带：手臂朝身体中线那侧压一道阴影，有体积感，不再像贴片
            try:
                shade = skin.darker(114)
                shade.setAlpha(120)
                sh_pen = QPen(shade, max(1.8, root_w * 0.26))
                sh_pen.setCapStyle(Qt.RoundCap)
                p.setPen(sh_pen)
                p.setBrush(Qt.NoBrush)
                inner = lp if side == "left" else rp
                a0, a1 = int(n * 0.16), int(n * 0.90)
                p.drawPolyline(QPolygonF(inner[a0:a1]))
                p.setPen(Qt.NoPen)
            except Exception:
                pass
            # 只描两条侧边线，根部留空，看起来从身体里长出来
            pen = QPen(edge, lw)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            # 只描外侧一边：内侧靠身体那一侧不描边，手臂才像是从身体里长出来
            # （两侧都描会在肩部形成两条平行线，看起来像贴上去的一条）
            k0 = max(1, int(n * 0.14))
            outer = lp if side == "left" else rp
            inner_side = rp if side == "left" else lp
            for pts, kk, wmul in ((outer, k0, 1.0), (inner_side, int(n * 0.30), 0.85)):
                i = kk
                while i < len(pts) - 1:
                    j = min(len(pts) - 1, i + 3)
                    t = (i + j) / 2.0 / n
                    ramp = 0.20 + 0.80 * min(1.0, max(0.0, (t - 0.14) / 0.30))
                    pen.setWidthF(max(0.6, lw * ramp * wmul))
                    p.setPen(pen)
                    p.drawLine(pts[i], pts[j])
                    i = j
        p.setBrush(Qt.NoBrush)
        p.restore()

    def _visible_props(self):
        for name, pc in self.props_cfg.items():
            states = pc.get("show_in_state") or []
            if self.current in states:
                yield name, pc

    def _draw_props(self, p):
        w, h = self._content_width(), self.height()
        visible = {name for name, _ in self._visible_props()}
        ps = getattr(self, "person_scale", 1.0)
        inv = 1.0 / ps if abs(ps - 1.0) > 1e-3 else 1.0
        p.save()
        if inv != 1.0:      # 键盘/鼠标保持原始大小：围绕同一锚点反向抵消人物缩放
            p.translate(w * 0.5, h)
            p.scale(inv, inv)
            p.translate(-w * 0.5, -h)

        kb = self.prop_pm.get("keyboard")
        self.keyboard_prop_rect = None
        if "keyboard" in visible and kb is not None and not kb.isNull():
            pc = self.props_cfg["keyboard"]
            kw_ = int(round(w * pc.get("scale_w", 0.70)))
            kh_ = int(round(h * pc.get("scale_h", 0.26)))
            kb = kb.scaled(max(8, kw_), max(6, kh_), Qt.IgnoreAspectRatio,
                           Qt.SmoothTransformation)
            px = pc.get("x", 0.5) * w - kb.width() / 2
            py = pc.get("y", 0.95) * h - kb.height() / 2
            self.keyboard_prop_rect = QRectF(px, py, kb.width(), kb.height())
            if pc.get("flip_v", False):
                p.save()
                p.translate(px + kb.width() / 2, py + kb.height() / 2)
                p.rotate(180)          # 素材是倒着画的：整幅旋转 180° 回正
                p.drawPixmap(-kb.width() // 2, -kb.height() // 2, kb)
                p.restore()
            else:
                p.drawPixmap(round(px), round(py), kb)

        mp = self.prop_pm.get("mouse")
        if "mouse" in visible and mp is not None and not mp.isNull():
            pc = self.props_cfg["mouse"]
            mp = mp.scaledToHeight(int(h * pc.get("scale_h", 0.16)), Qt.SmoothTransformation)
            self.mouse_prop_size = (mp.width(), mp.height())
            pos = self.mouse_prop_pos or {"x": pc.get("x", 0.14), "y": pc.get("y", 0.92)}
            down = bool(self.frame_data and self.frame_data["buttons"])
            px = pos["x"] * w - mp.width() // 2
            py = pos["y"] * h - mp.height() // 2 + (2 if down else 0)
            rot = pc.get("rotation", 0)
            p.save()
            p.translate(px + mp.width() / 2, py + mp.height() / 2)
            if rot:
                p.rotate(rot)
            p.drawPixmap(-mp.width() // 2, -mp.height() // 2, mp)
            p.restore()
            p.setOpacity(1.0)
        p.restore()

    def _curious_amount(self):
        if (self.idle_action not in ("curious","rest") or self.current!="idle" or self.sign_state!="hidden"
                or self._chat_focus() or self.drag_pos is not None or self._head_press is not None
                or self.settings.get("paused",False) or self._tongue_visible()
                or self._speech_mouth.opening>=.025):
            return 0.
        return self._curious_weight if self.idle_action=="curious" else self._rest_arm_weight

    def _idle_tip_visible(self):
        return self.idle_action=="curious" and self._curious_amount()>.02 and not self._idle_tongue_pm.isNull()

    def _draw_idle_tongue(self,p):
        if not self._idle_tip_visible() or self.head_pm is None:return
        pm=self._idle_tongue_pm; bw,bh=self.head_pm.width(),self.head_pm.height()
        ic=self.cfg.get("idle_actions",{}); uv=ic.get("tongue_right_uv",[.635,.327])
        width=bw*ic.get("tongue_tip_width",.10)*self._curious_weight
        height=width*pm.height()/pm.width()
        p.save();p.setTransform(self._lean_transform(),True)
        tr=getattr(self,"_head_tr",None)
        if tr is not None:p.setTransform(tr,True)
        p.translate(uv[0]*bw,uv[1]*bh)
        p.drawPixmap(QRectF(0,-height*.15,width,height),pm,QRectF(pm.rect()));p.restore()

    def _draw_mouth(self, p):
        """吐舌时把嘴画成微张的小口，舌头从口中央伸出。"""
        mc = self.mouth_cfg
        if not mc.get("enabled", False):
            return
        if getattr(self, "tongue_t", 1.0) < 0.15:
            return
        if not self._tongue_visible():
            return
        w = self._content_width()
        bh = self.body_h or self.height()
        tw, th = self.tongue_cfg, None
        cx0 = self.tongue_cfg.get("anchor_x", 0.5) * w
        cy0 = (self.tongue_cfg.get("anchor_y", 0.345) + mc.get("y_offset", 0.012)) * bh
        cx, cy, hsc = self._head_map(cx0, cy0)
        mw = mc.get("w", 0.21) * self.body_pm.width() / 2 * hsc
        mh = mc.get("h", 0.075) * bh / 2 * hsc
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(mc.get("edge", "#3A1016")))
        pen.setWidthF(mc.get("outline", 2.0))
        p.setPen(pen)
        p.setBrush(QColor(mc.get("color", "#7A2733")))
        p.drawEllipse(QPointF(cx, cy), mw, mh)
        p.setBrush(Qt.NoBrush)

    def _draw_lip(self, p):
        """画师上唇素材：鼻孔对鼻孔贴上去，盖住舌根；随头部转头/身体倾斜一起走。"""
        lc = self.cfg.get("lip", {})
        if not lc.get("enabled", False):
            return
        if not self._tongue_visible() and not self._idle_tip_visible():
            return
        if lc.get("original_head_patch", False) and self.head_pm is not None:
            # Repaint only the mouth notch's upper lip using the SAME head texture
            # and transform. The cheeks/chin are never duplicated by an overlay.
            pm=self.head_pm; bw,bh=pm.width(),pm.height()
            points=lc.get("root_patch_uv", [])
            if len(points)<3: return
            path=QPainterPath(); path.moveTo(points[0][0]*bw,points[0][1]*bh)
            for u,v in points[1:]: path.lineTo(u*bw,v*bh)
            path.closeSubpath()
            p.save(); p.setTransform(self._lean_transform(),True)
            tr=getattr(self,"_head_tr",None)
            if tr is not None: p.setTransform(tr,True)
            # Clip is local to this head redraw only, never to the tongue.
            p.setClipPath(path,Qt.IntersectClip); p.drawPixmap(0,0,pm); p.restore()
            return
        pm = getattr(self, "lip_pm", None)
        if pm is None or pm.isNull(): return
        bw = self.body_pm.width() if self.body_pm else self._content_width()
        bh = self.body_h or self.height()
        tw=lc.get("w",.66)*bw; th=lc.get("h",.152)*bh
        x=(lc.get("anchor_x",.2957)+lc.get("dx",0.))*bw-lc.get("nostril_x",.3752)*tw
        y=(lc.get("anchor_y",.2432)+lc.get("dy",0.))*bh-lc.get("nostril_y",.3407)*th
        p.save(); p.setTransform(self._lean_transform(),True)
        tr=getattr(self,"_head_tr",None)
        if tr is not None: p.setTransform(tr,True)
        p.drawPixmap(QRectF(x,y,tw,th),pm,QRectF(pm.rect())); p.restore()

    def _draw_tongue_geo(self, p, root, tip, tt):
        """程序化舌头：二次贝塞尔中心线 + 渐变粗细 + 末端 V 形小分叉。"""
        tc = self.tongue_cfg
        g = tc.get("geo", {})
        w = self._content_width()
        ps = getattr(self, "person_scale", 1.0)
        sc = 1.0 / max(0.2, ps)
        rx, ry = root
        tx, ty = tip
        # 伸出进度：舌尖从嘴的位置滑到鼠标上方
        tx = rx + (tx - rx) * tt
        ty = ry + (ty - ry) * tt
        dx, dy = tx - rx, ty - ry
        L = math.hypot(dx, dy)
        if L < 2:
            return
        ux, uy = dx / L, dy / L
        nx, ny = -uy, ux
        # 舌根往嘴里再插一截，让平切面完全藏在上唇后面
        inset = g.get("root_inset", 0.055) * w
        rx -= ux * inset
        ry -= uy * inset
        bend = g.get("bend", 0.20) * L
        cxp = (rx + tx) * 0.5 + nx * bend
        cyp = (ry + ty) * 0.5 + ny * bend

        def pt(t):
            u = 1 - t
            return (u * u * rx + 2 * u * t * cxp + t * t * tx,
                    u * u * ry + 2 * u * t * cyp + t * t * ty)

        w_root = g.get("w_root", 0.050) * w * sc
        w_mid = g.get("w_mid", 0.036) * w * sc
        w_tip = g.get("w_tip", 0.017) * w * sc
        # 沙漏形：舌根与舌尖都粗，中间收腰。两端粗细由 w_root / w_tip_thick 控制，
        # 中段用平滑包络收腰到 w_mid（最小半宽）。
        w_tip_thick = g.get("w_tip_thick", w_root * 0.85)
        fork_w = g.get("fork_w", 0.038) * w * sc
        notch_t = g.get("notch", 0.80)
        head_len = g.get("head_len", 0.22)

        N = 44
        left, right = [], []
        for i in range(N + 1):
            t = i / N
            x0, y0 = pt(t)
            xa, ya = pt(min(1.0, t + 0.01))
            xb, yb = pt(max(0.0, t - 0.01))
            vx, vy = xa - xb, ya - yb
            ln = math.hypot(vx, vy) or 1.0
            mx2, my2 = -vy / ln, vx / ln
            # 端点宽度：根→尖的线性基线（两端粗）
            ends = w_root + (w_tip_thick - w_root) * t
            # 分段沙漏：两端各 head_len 保持全粗，中段平滑收到 w_mid，再平滑回到尖端粗度
            hl = min(0.45, max(0.05, head_len))
            if t < hl:
                env = 0.0                                   # 舌根段：全粗
            elif t > 1 - hl:
                env = 0.0                                   # 舌尖段：全粗
            else:
                u = (t - hl) / max(1e-6, (1 - 2 * hl))      # 0..1 中段
                env = math.sin(math.pi * u)                 # 中段正弦鼓包，中间达到 1
                env = env ** 0.6                            # 压平中部，让收腰区更宽
            ww = ends * (1 - env) + w_mid * env
            hw = ww * 0.5
            left.append(QPointF(x0 + mx2 * hw, y0 + my2 * hw))
            right.append(QPointF(x0 - mx2 * hw, y0 - my2 * hw))

        notch = pt(notch_t)
        # 舌尖分叉宽度直接取剖面末端宽度，让分叉从加粗的舌尖自然分出
        fw = max(fork_w, w_tip_thick)
        tipL = QPointF(tx + nx * fw * 0.5, ty + ny * fw * 0.5)
        tipR = QPointF(tx - nx * fw * 0.5, ty - ny * fw * 0.5)

        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)   # 自交处不挖空，避免舌根半圆与边线重叠造成横向缺口
        path.moveTo(left[0])
        for q in left[1:]:
            path.lineTo(q)
        path.lineTo(tipL)
        path.lineTo(QPointF(notch[0], notch[1]))
        path.lineTo(tipR)
        for q in reversed(right):
            path.lineTo(q)
        # 舌根圆头：从右侧法线绕远离舌尖的一侧画半圆回到左侧，避免平切口
        rr = w_root * 0.5
        base = math.atan2(uy, ux)
        steps = 14
        for k in range(1, steps):
            a = base + math.pi * 0.5 + math.pi * k / steps
            path.lineTo(rx + rr * math.cos(a), ry + rr * math.sin(a))
        path.lineTo(left[0])           # 精确收口到起点，避免多出细尖
        path.closeSubpath()

        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        tcol = QColor(tc.get("color", "#F26D86"))
        edge = QColor(tc.get("edge", "#2E3827"))
        p.setBrush(QBrush(tcol))
        pen = QPen(edge)
        pen.setWidthF(max(1.2, g.get("line", 1.8) * sc))
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawPath(path)
        p.restore()

    def _tongue_visible(self):
        return bool(self.tongue_cfg.get("enabled",True) and getattr(self,"tongue_t",0.)>.04)

    def _draw_tongue_bone(self,p,mouth_pt,fork_pt):
        """Straight articulated extension, continuous texture, fixed-size fork."""
        sp=getattr(self,"tongue_flat_pm",None)
        if sp is None or sp.isNull(): return
        bc=self.tongue_cfg.get("bone",{});mx,my=mouth_pt;fx,fy=fork_pt
        dx,dy=fx-mx,fy-my; length=math.hypot(dx,dy)
        if length<3.: return
        src,_=self._texture(sp,"tongue")
        q=int(self.cfg.get("rig",{}).get("skin_quality",2))
        out=rig.tongue_texture(src,length,bc.get("thick",9.5)*self.scale,bc.get("core_h",160.),bc.get("fork_start",.83),q)
        im=self._rig_image(out);hh=im.height()/q
        p.save();p.setTransform(QTransform(),False);p.translate(mx,my);p.rotate(math.degrees(math.atan2(dy,dx)))
        p.setRenderHint(QPainter.SmoothPixmapTransform,True)
        p.drawImage(QRectF(0,-hh*.5,length,hh),im,QRectF(im.rect()))
        p.restore()

    def _draw_tongue_sprite(self, p, sp, tc, mouth_pt, fork_pt):
        """贴素材舌头：舌根对到嘴、舌端对到鼠标上方，用相似变换（旋转+缩放）自动对齐。
        sprite_geo = [质心x, 质心y, 素材主轴角(度), 质心到舌根距离, 质心到舌尖距离]（前两项按宽高归一化）"""
        geo = tc.get("sprite_geo")
        if not geo:
            return
        cx_u, cy_u, ang_s, l1_u, l2_u = geo
        sw, sh = sp.width(), sp.height()
        cx, cy = cx_u * sw, cy_u * sh
        l1, l2 = l1_u * sw, l2_u * sw
        a0 = math.radians(ang_s)
        # 舌根点优先用素材实测的根部中心，没有就用主轴外推
        rw = tc.get("sprite_root")
        if rw:
            root_x, root_y = rw[0] * sw, rw[1] * sh
        else:
            root_x, root_y = cx - math.cos(a0) * l1, cy - math.sin(a0) * l1
        end_x, end_y = cx + math.cos(a0) * l2, cy + math.sin(a0) * l2
        # 用「根→末端」连线当素材主轴，长度按实际像素距离算
        src = math.hypot(end_x - root_x, end_y - root_y)
        dst = math.hypot(fork_pt[0] - mouth_pt[0], fork_pt[1] - mouth_pt[1])
        if src <= 1.0 or dst <= 1.0:
            return
        a = math.atan2(end_y - root_y, end_x - root_x)
        # 等比缩放：长度按嘴到鼠标距离，粗细跟随长度（sprite_scale 微调），避免斜放素材被非均匀缩放压扁
        sc_y = dst / src * tc.get("sprite_scale", 1.0)
        sc_x = sc_y * tc.get("sprite_aspect", 1.0)
        tgt_ang = math.degrees(math.atan2(fork_pt[1] - mouth_pt[1],
                                          fork_pt[0] - mouth_pt[0]))
        rot = tgt_ang - math.degrees(a) + tc.get("sprite_rotate", 0.0)
        tr = QTransform()
        tr.translate(mouth_pt[0], mouth_pt[1])
        tr.rotate(rot)
        tr.scale(sc_x, sc_y)
        tr.translate(-root_x, -root_y)
        # 额外旋转后，把「舌尖分叉点」重新拉回鼠标上的目标点
        cur = tr.map(QPointF(end_x, end_y))
        dx, dy = fork_pt[0] - cur.x(), fork_pt[1] - cur.y()
        tr = QTransform()
        tr.translate(mouth_pt[0] + dx, mouth_pt[1] + dy)
        tr.rotate(rot)
        tr.scale(sc_x, sc_y)
        tr.translate(-root_x, -root_y)
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setTransform(tr, False)   # 覆盖 person_scale：tr 已按窗口坐标构建
        p.drawPixmap(0, 0, sp)
        p.restore()

    def _draw_tongue(self, p):
        """一根粗舌从嘴中央伸出，中段略细，舌尖分两叉按住鼠标左右键。"""
        tc = self.tongue_cfg
        if not tc.get("enabled", True):
            return
        if not self._tongue_visible():
            return
        pos = self.mouse_prop_pos
        if not pos:
            return
        # 舌头伸出进度：0=完全缩回嘴里，1=完全伸出按住鼠标
        tt = max(0.0, min(1.0, getattr(self, "tongue_t", 1.0)))
        if tt < 0.04:
            return
        w, h = self._content_width(), self.height()
        bw = self.body_pm.width() if self.body_pm else w
        root_uv=tc.get("head_root_uv")
        if root_uv and self.head_pm is not None:
            sx,sy,thsc=self._head_map(root_uv[0]*self.head_pm.width(),root_uv[1]*self.head_pm.height())
        else:
            sx, sy, thsc = self._head_map(tc.get("anchor_x", .5)*w,(tc.get("anchor_y", .345)+self.mouth_cfg.get("y_offset",.012))*(self.body_h or h))
        # 嘴锚点按人物缩放（舌头画在未缩放空间，尺寸不受影响）
        sx_h, sy_h = sx, sy
        sx, sy = self._scale_pt_win(sx, sy)
        mx = pos["x"] * w
        my = pos["y"] * h + (2 if self.frame_data and self.frame_data.get("buttons") else 0)
        mw, mh = self.mouse_prop_size
        if not mw:
            mw, mh = w * 0.19, h * 0.15
        # 分叉点：鼠标上方；两个尖落在左右键上
        fy = my - mh * (tc.get("fork_lift", 0.34))
        pin = (mx + mw * tc.get("sprite_pin_dx", 0.0), fy)
        # 按伸出进度把舌尖从嘴的位置推到鼠标上
        split = (sx + (pin[0] - sx) * tt, sy + (pin[1] - sy) * tt)
        tips = [(mx - mw * tc.get("key_dx", 0.24), my - mh * tc.get("key_dy", 0.16)),
                (mx + mw * tc.get("key_dx", 0.24), my - mh * tc.get("key_dy", 0.16))]

        if tc.get("mode", "sprite") == "geo":
            self._draw_tongue_geo(p, (sx_h, sy_h),
                                  self._inv_scale_pt(pin[0], pin[1]), tt)
            return

        if tc.get("mode", "sprite") == "bone" and tc.get("dual_contact",False):
            sp=getattr(self,"tongue_flat_pm",None)
            if sp is None or sp.isNull(): return
            mc=self.props_cfg.get("mouse",{}); bc=tc.get("bone",{})
            targets=rig.mouse_contacts((mx,my),(mw,mh),mc.get("rotation",0),tc.get("button_uv",[[.23,.68],[.63,.66]]))
            mouth=np.array([sx,sy]); targets=mouth+(np.asarray(targets)-mouth)*tt
            direction=targets.mean(axis=0)-mouth; length=np.linalg.norm(direction)
            if length<3.: return
            root=mouth-direction/length*bc.get("root_inset",1.5)*self.scale
            src,_=self._texture(sp,"tongue")
            result=rig.tongue_contact_texture(src,root,targets,bc.get("thick",9.5)*self.scale,self.cfg.get("rig",{}).get("skin_quality",2),tt*self.scale)
            if result is not None:
                out,rect=result; im=self._rig_image(out)
                p.save(); p.setTransform(QTransform(),False); p.drawImage(QRectF(*rect),im,QRectF(im.rect())); p.restore()
            return

        if tc.get("mode", "sprite") == "bone":
            # 舌根要对准嘴巴中央凹缝；为了保持观感，只允许极小幅度地缩进，
            # 避免鼠标在左侧时舌根被推到凹缝右边。
            ins = float(tc.get("bone", {}).get("root_inset", 0.0))
            ddx, ddy = split[0] - sx, split[1] - sy
            dl = math.hypot(ddx, ddy) or 1.0
            root = (sx + ddx / dl * ins, sy + ddy / dl * ins)
            self._draw_tongue_bone(p, root, split)
            return

        # 有画师素材就贴图：把素材的「舌根」对到嘴、把「分叉点」对到鼠标上方
        sp = getattr(self, "tongue_pm", None)
        if sp is not None and not sp.isNull():
            # 舌根略微插进嘴里，让嘴把根部边缘盖住
            inset = tc.get("sprite_root_inset", 0.5) * self.mouth_cfg.get("h", 0.058) * (self.body_h or h)
            dxs = tc.get("sprite_shift_x", 0.0) * w
            # 画在窗口坐标（setTransform 覆盖 person_scale）：嘴和分叉点都用窗口坐标
            mouth_sp = (sx, sy - inset)
            split_sp = (split[0] + dxs, split[1])
            # 舌根由后画的嘴洞（粉色）和上唇贴图盖住，不用 clip 蒙版
            # （clip 与 _draw_tongue_sprite 内的 setTransform 冲突，会把嘴下的舌身一起裁掉）
            self._draw_tongue_sprite(p, sp, tc, mouth_sp, split_sp)
            return

        col = QColor(tc.get("color", "#F26D86"))
        edge = QColor(tc.get("edge", "#D84A63"))
        half = max(2.0, tc.get("width", 13) * 0.5)
        ex, ey = split
        c1x = (sx + ex) / 2 + 10
        c1y = (sy + ey) / 2 - 22

        def bez(t):
            u = 1 - t
            return (u * u * sx + 2 * u * t * c1x + t * t * ex,
                    u * u * sy + 2 * u * t * c1y + t * t * ey)

        left, right = [], []
        n = 26
        for i in range(n + 1):
            t = i / n
            bx, by = bez(t)
            dx = 2 * (1 - t) * (c1x - sx) + 2 * t * (ex - c1x)
            dy = 2 * (1 - t) * (c1y - sy) + 2 * t * (ey - c1y)
            ln = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / ln, dx / ln
            # 根部粗、中段收腰、靠近分叉略展
            hw = half * (1.0 - 0.38 * math.sin(math.pi * t)) * (1.0 - 0.10 * t)
            left.append(QPointF(bx + nx * hw, by + ny * hw))
            right.append(QPointF(bx - nx * hw, by - ny * hw))

        body = QPolygonF(left + right[::-1])
        pen = QPen(edge)
        pen.setWidthF(1.8)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(col)
        p.drawPolygon(body)
        # 两条舌信：根部粗、末端收成锐尖，分别按到鼠标左右键
        w0 = max(2.4, half * 0.74)
        tipw = max(1.0, w0 * 0.16)
        edge_pen = QPen(edge)
        edge_pen.setJoinStyle(Qt.RoundJoin)
        edge_pen.setWidthF(1.3)
        for tip in tips:
            ax = ex + (tip[0] - ex) * 0.5
            ay = ey + (tip[1] - ey) * 0.42
            lefts, rights = [], []
            n = 20
            for i in range(n + 1):
                t = i / n
                u = 1 - t
                bx = u * u * ex + 2 * u * t * ax + t * t * tip[0]
                by = u * u * ey + 2 * u * t * ay + t * t * tip[1]
                dx = 2 * u * (ax - ex) + 2 * t * (tip[0] - ax)
                dy = 2 * u * (ay - ey) + 2 * t * (tip[1] - ay)
                ln = math.hypot(dx, dy) or 1.0
                nx, ny = -dy / ln, dx / ln
                hw = tipw + (w0 - tipw) * (u ** 1.25)
                lefts.append(QPointF(bx + nx * hw, by + ny * hw))
                rights.append(QPointF(bx - nx * hw, by - ny * hw))
            p.setPen(edge_pen)
            p.setBrush(col)
            p.drawPolygon(QPolygonF(lefts + rights[::-1]))
        # 根部圆头压在分叉处，盖住描边交叉的暗角
        pp = QPen(edge)
        pp.setWidthF(1.6)
        p.setPen(pp)
        p.setBrush(col)
        p.drawEllipse(QPointF(ex, ey), half * 0.80, half * 0.80)
        p.setBrush(Qt.NoBrush)

    def _draw_hands(self, p):
        """直接贴画师手素材（圆润三指小爪），左右各一张；记录贴图位置给手臂接驳用。"""
        hc = self.hands_cfg
        if not hc.get("enabled", False):
            return
        # 同手臂：用窗口坐标，否则会被 person_scale 二次压缩
        p.save()
        p.setTransform(QTransform(), False)
        w, h = self._content_width(), self.height()
        bh = self.body_h or h
        # 手掌高度按窗口高换算（与 config 的 height 语义一致），用 body_h 会把手缩成一小团
        hh = max(14.0, hc.get("height", 0.140) * h)
        arm_frac = hc.get("arm_frac", 0.0)
        depth = hc.get("press_depth", 12)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        self._hand_draw = {}
        for side in ("left", "right"):
            opacity=self._sign_arm_opacity(side)
            if opacity<=0.:continue
            p.setOpacity(opacity)
            pm = self.hand_pm.get(side)
            if pm is None or pm.isNull():
                continue
            hp = self.hand_pos.get(side) or self.hands_cfg.get("base", {}).get(side) \
                or {"x": 0.5, "y": 0.735}
            press = self.hand_press.get(side, 0.0)
            sp = pm.scaledToHeight(int(round(hh)), Qt.SmoothTransformation)
            cx = hp["x"] * w
            # hp.y 指的是「手掌顶部」，素材上部那段手臂往上推出去
            top = hp["y"] * h + press * depth * h / 320.0 - sp.height() * arm_frac
            # 身体歪斜时手要跟着走，否则会停在原处压在肚皮上
            cx, top = self._lean_map(cx, top)
            ang = float((hc.get("rotate") or {}).get(side, 0.0))
            if abs(ang) > 0.01:
                # 绕手掌中心旋转，让拇指压向键帽而不是朝外翘
                ccx, ccy = cx, top + sp.height() * 0.5
                p.save()
                p.translate(ccx, ccy)
                p.rotate(ang)
                p.drawPixmap(int(round(-sp.width() / 2.0)), int(round(-sp.height() / 2.0)), sp)
                p.restore()
            else:
                ccx, ccy = cx, top + sp.height() * 0.5
                p.drawPixmap(int(round(cx - sp.width() / 2.0)), int(round(top)), sp)
            # 手掌素材的腕口不在图片正中，回报时给出真实腕口 x，手臂按它对位
            wu = (hc.get("wrist_u") or {}).get(side)
            if wu is None:
                wu = self._anchor("hands", side, "wrist_x", default=0.5)
            lx = -sp.width() * 0.5 + sp.width() * wu
            ly = -sp.height() * 0.5
            if abs(ang) > 0.01:
                rr = math.radians(ang)
                lx, ly = (lx * math.cos(rr) - ly * math.sin(rr),
                          lx * math.sin(rr) + ly * math.cos(rr))
            self._hand_draw[side] = (ccx + lx, ccy + ly, sp.width(), sp.height())
        p.setBrush(Qt.NoBrush)
        p.restore()

    def _skin_at(self, x, y, fallback):
        """从身体图上取该点的肤色；若落在透明处则沿垂直方向找回最近的实心像素。"""
        img = self._body_img
        if img is None:
            return fallback
        xi = max(0, min(img.width() - 1, int(x)))
        step = 1 if y > img.height() * 0.5 else -1
        yi = max(0, min(img.height() - 1, int(y)))
        for _ in range(40):
            c = img.pixelColor(xi, yi)
            if c.alpha() > 200:
                return c
            yi += step
            if yi < 0 or yi >= img.height():
                break
        return fallback

    def _draw_eyes(self, p):
        """程序化眼球：盖掉原图眼球，重画眼白+瞳孔；瞳孔跟随光标，眼睑做专注/懒散/眨眼。"""
        ec = self.eyes_cfg
        if not ec.get("enabled", False):
            return
        w = self._content_width()
        bh = self.body_h or self.height()
        body_w = self.body_pm.width() if self.body_pm else w
        skin = QColor(ec.get("skin", "#77CF6E"))
        line = QColor(ec.get("line", "#123D1A"))
        pupil_col = QColor(ec.get("pupil", "#171512"))
        now = time.time()
        signing = self.sign_state != "hidden"
        eye_mode = "squint" if signing else self.eye_mode
        blinking = not signing and now < self.eye_blink_until
        squint = sr.squint_weight(self.sign_state,self.sign_t)
        if blinking:
            # 听音乐陶醉闭眼时盖得更满，避免眼白弧边露出来
            cover, tilt = (1.26 if self.music_t > 0.1 else 1.06), 0.0
        elif eye_mode == "focus":
            cover, tilt = ec.get("focus_cover", 0.26), ec.get("focus_tilt", 30.0)
        elif eye_mode == "lid":
            cover, tilt = ec.get("idle_cover", 0.16), 0.0   # 偶尔半眯：水平横线
        elif eye_mode == "doze":
            cover, tilt = ec.get("doze_cover", 0.54), 0.0   # 打瞌睡：上下眼皮合拢
        elif eye_mode == "squint":
            cover, tilt = ec.get("squint_top", 0.42)*squint, 0.0   # 上下眼皮平滑合拢
        else:
            cover, tilt = 0.0, 0.0             # 大部分时候没有眼皮
        show_lid = cover > 0.005

        # 眼球朝向：两眼中心 -> 光标（窗口坐标），平滑跟随
        lc, rc = ec.get("left"), ec.get("right")
        if not lc or not rc:
            return
        ex = (lc["cx"] + rc["cx"]) * 0.5 * body_w
        ey = (lc["cy"] + rc["cy"]) * 0.5 * bh
        fr = self.frame_data
        gp = QCursor.pos()
        if fr:
            gx = gp.x() - self.x()
            gy = gp.y() - self.y()
        else:
            gx, gy = ex, ey
        vx, vy = gx - ex, gy - ey
        dist = math.hypot(vx, vy)
        if dist < 1e-3:
            tx, ty, reach = 0.0, 0.0, 0.0
        else:
            reach = min(ec.get("gaze_max", 0.8), dist / max(1.0, bh * 1.1))
            tx, ty = vx / dist * reach, vy / dist * reach
        if self.idle_action in ("look","curious"):
            tx,ty=self._idle_gaze
        elif self.sign_state!="hidden":
            tx,ty=0.,0.
        k = ec.get("track_speed", 0.3)
        self.gaze["x"] += (tx - self.gaze["x"]) * k
        self.gaze["y"] += (ty - self.gaze["y"]) * k

        p.setRenderHint(QPainter.Antialiasing, True)
        p.save()
        for idx, c in enumerate((lc, rc)):
            cx0 = c["cx"] * body_w
            cy0 = c["cy"] * bh
            cx, cy, hsc = self._head_map(cx0, cy0)
            rx = c["w"] * body_w / 2 * hsc
            ry = c["h"] * bh / 2 * hsc

            # 1) 抹掉原图眼球（用身体图上下方真实肤色做渐变，避免色差）
            # 用眼窝处的单色肤色盖住原图眼球，颜色与周围一致，不留色环
            base_col = self._skin_at(cx, cy, skin)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(base_col))
            p.drawEllipse(QPointF(cx, cy), rx * 1.13, ry * 1.17)

            # 2) 一圈干净的深色描边：宽度足够盖住原图眼球边缘
            erx, ery = rx * 1.17, ry * 1.21
            pen = QPen(QColor(ec.get("rim", "#2E3827")))
            pen.setWidthF(ec.get("outline", 5.0))
            p.setPen(pen)
            p.setBrush(QColor("#FFFDFA"))
            p.drawEllipse(QPointF(cx, cy), erx, ery)

            eye_path = QPainterPath()
            eye_path.addEllipse(QPointF(cx, cy), erx - 0.8, ery - 0.8)

            # 3) 瞳孔（跟随光标，限制在眼白内）
            pr = min(erx, ery) * ec.get("pupil_ratio", 0.42)
            px = cx + self.gaze["x"] * (erx - pr - 1.2)
            py = cy + self.gaze["y"] * (ery - pr - 1.2)
            p.save()
            p.setClipPath(eye_path)
            p.setPen(Qt.NoPen)
            p.setBrush(pupil_col)
            p.drawEllipse(QPointF(px, py), pr, pr)
            # 高光
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawEllipse(QPointF(px - pr * 0.34, py - pr * 0.36), pr * 0.30, pr * 0.30)
            p.restore()

            # 4) 眼睑覆盖：把线以上部分盖成肤色（水平线 / 斜 30°）
            if show_lid:
                ly = cy - ery + 2 * ery * cover
                a = math.radians(tilt) * (1.0 if idx == 0 else -1.0)  # 内侧高 = 皱眉盯人
                ca, sa = math.cos(a), math.sin(a)
                L = erx * 2.6
                x1, y1 = cx - ca * L, ly - sa * L
                x2, y2 = cx + ca * L, ly + sa * L
                poly = QPolygonF([QPointF(x1, y1), QPointF(x2, y2),
                                  QPointF(x2, y2 - 4 * ery), QPointF(x1, y1 - 4 * ery)])
                # 眼皮色采样：优先额头正上方（一定在脸上，不会采到眼白或肚皮）
                cands = [self._skin_at(cx, cy - ery * 1.75, skin),
                         self._skin_at(cx, cy - ery * 2.15, skin),
                         self._skin_at(cx - erx * 1.75, cy - ery * 0.60, skin)]
                lid_col = cands[0] if cands[0].alpha() > 200 else cands[1]
                # 打瞌睡：下眼皮也抬起来，上下合拢
                lyb = None
                if eye_mode in ("doze", "squint") and not blinking:
                    bot = ec.get("doze_bot", 0.44) if eye_mode == "doze" \
                        else ec.get("squint_bot", 0.42)*squint
                    lyb = cy + ery - 2 * ery * bot
                p.save()
                p.setClipPath(eye_path)
                p.setPen(Qt.NoPen)
                p.setBrush(lid_col)
                p.drawPolygon(poly)
                if lyb is not None:
                    poly2 = QPolygonF([QPointF(cx - erx * 2.4, lyb),
                                       QPointF(cx + erx * 2.4, lyb),
                                       QPointF(cx + erx * 2.4, cy + ery * 2.4),
                                       QPointF(cx - erx * 2.4, cy + ery * 2.4)])
                    p.drawPolygon(poly2)

                # 5) 眼睑线：沿眼睑方向的一条直线，两端落在眼球边缘
                pen2 = QPen(line)
                pen2.setWidthF(max(1.8, ery * ec.get("lid_width", 0.13)))
                pen2.setCapStyle(Qt.RoundCap)
                p.setPen(pen2)
                p.setBrush(Qt.NoBrush)
                if lyb is not None:
                    # 眯眼只留眼皮夹出的缝，不画中线；打瞌睡才画一条闭合线
                    if eye_mode != "squint":
                        mid = (ly + lyb) * 0.5
                        p.drawLine(QPointF(cx - erx * 0.90, mid),
                                   QPointF(cx + erx * 0.90, mid))
                elif blinking:
                    # 闭眼：画一条向下弯的弧线，像眼皮合上
                    arc = QPainterPath(QPointF(cx - erx * 0.94, cy - ery * 0.10))
                    arc.quadTo(QPointF(cx, cy + ery * 0.40),
                               QPointF(cx + erx * 0.94, cy - ery * 0.10))
                    p.drawPath(arc)
                else:
                    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
                p.restore()
        p.restore()
        p.setBrush(Qt.NoBrush)

    def _tick_sign(self, now):
        if self._sign_texture is None:return
        mono=time.monotonic()
        self.sign_state,self.sign_t=self._sign_cycle.sample(mono)
        settings=self.cfg.get('agent_notifications',{})
        if self.sign_state=='hidden' and self._task_active:
            self._task_active=False;self._task_pixmap=None;self._task_index=-1;self._task_frames={};self._task_event=None
        if self._task_active and self.sign_state=='hold':
            if getattr(self,'_task_hold_at',None) is None:self._task_hold_at=mono
            event=getattr(self,'_task_event',None) or {}
            seconds=0 if event.get('verify_agent') else settings.get('hold_seconds',0) # test sign remains until acknowledged
            if seconds and mono-self._task_hold_at>=seconds:self._ack_task()
            elif settings.get('voice',True) and self._task_paths and str(self._task_paths[0]) not in getattr(self,'_task_spoken',set()) and not self._chat_focus() and not getattr(self,'_ai_open',False):
                self._start_task_voice(settings)
        if mono>=self._task_poll_at:
            self._task_poll_at=mono+.35
            cur=getattr(self,'_task_event',None) or {}
            # 旧任务牌一直没点掉时，新通知会被压住看不到：停留超过 replace_after 秒就先收旧的。
            stale=(self._task_active and not cur.get('alarm') and not cur.get('verify_agent')
                   and getattr(self,'_task_hold_at',None) is not None
                   and mono-self._task_hold_at>=float(settings.get('replace_after',15) or 15)
                   and self._sign_cycle.released is None)
            if stale and task_notify.pending():
                self._ack_task();self._task_active=False;self._task_event=None
                self._task_pixmap=None;self._task_index=-1;self._task_frames={};self._task_hold_at=None
                self._sign_cycle.interrupt();self.sign_state='hidden'
            if not self._task_active and self.sign_state=='hidden' and not self._chat_focus() and not getattr(self,'_ai_open',False) and not self._queued_wake and getattr(getattr(self,"_shift",None),"start",None) is None and getattr(self,"_delete_pose",None) is None:
                for path in task_notify.pending():
                    event=task_notify.read(path)
                    if event and task_notify.accepted(event,settings) and self._sign_cycle.trigger(mono,persistent=True):
                        parts=task_notify.board_parts(event,settings)
                        self._task_paths=[path];self._task_event=event;self._task_text=parts['title'];self._task_head=parts['head'];self._task_sub=parts['sub'] or None;self._task_frames={};self._task_hold_at=None
                        self._task_active=True;self.sign_state='rise';self.sign_t=0.
                        task_notify.receipt(path.parent,'displayed',event)
                        break

    def _start_task_voice(self,settings):
        self._local_wake_retry_at=time.monotonic()+1.
        if not self._local_wake.pause(timeout=0.):return
        from language_policy import preferred_locale,base_language,localize
        import local_ai
        locale=preferred_locale(self.cfg);language=base_language(locale)
        text=localize(task_notify.speech_text(self._task_event,settings,language),language,locale)
        self._task_spoken.add(str(self._task_paths[0]));self._task_voice=True
        self._voice_caption_cancelled=False
        self._sentence_playback.reset();self._playback.reset()
        def runner(key,persona,voice,seconds,stop,events):local_ai.speak(text,stop,events)
        self._voice_session=VoiceSession(runner,None,local_ai.PERSONA,None,30)

    def _simulate_task(self, status='completed'):
        task_notify.publish(status=status,source='Test',title='測試通知')

    # ---------- 語音鬧鐘 / 定時提醒 ----------
    def _alarm_enabled(self):
        return bool(self.cfg.get('alarm_clock',{}).get('enabled',True))

    def _alarm_notice(self,text,seconds=4.):
        self._notice=str(text);self._notice_until=time.monotonic()+max(1.,float(seconds));self.update()

    def _alarm_log(self,event,**data):
        """鬧鐘除錯紀錄：到點、措辭、播放、關閉（便於事後核對循環次數）。"""
        try:
            import json as _json
            rec={'at':time.strftime('%Y-%m-%d %H:%M:%S'),'event':event}
            rec.update(data)
            with open(os.path.join(BASE_DIR,'alarm_debug.log'),'a',encoding='utf-8') as f:
                f.write(_json.dumps(rec,ensure_ascii=False)+'\n')
        except Exception:pass

    _CANCEL_YES=re.compile(r'^(?:对|對|队|兑|是的?|嗯+|好|好呀|好的|确认|確認|确定|確定|可以|行|取消吧?|删|刪|ok|yes|yeah)$')
    _CANCEL_NO=re.compile(r'^(?:不|不要|不用|别|別|算了|保留|留着|留著|不改|no)$')
    _CANCEL_SUBJECT=re.compile(r'取消|刪除|删除|不要了|不用了|拿掉|關掉|关掉|停止|撤')
    _NOT_ALARM=re.compile(r'音乐|音樂|播放|视频|視頻|网页|網頁|电脑|電腦|窗口|視窗|程序|程式|游戏|遊戲|任务|任務|进程|進程')

    def _alarm_short_ok(self,text):
        """取消待確認時，「對」「不要」這類單字短答要放進來，不能被靜音過濾掉。"""
        if not getattr(self,'_alarm_cancel_pending',None):return False
        t=re.sub(r'[^0-9a-zA-Z\u4e00-\u9fff]+','',str(text or '')).lower()
        if not t or len(t)>10:return False
        return bool(self._CANCEL_YES.match(t) or self._CANCEL_NO.match(t)
                    or re.search(r'对|對|是的|确认|確認|確定|确定|不要|不用|算了|取消吧',t))

    def _alarm_cancel_pending_check(self,now=None):
        """取消待確認是否仍有效（45 秒），過期就丟掉，避免下次說「對」被誤吃。"""
        pend=getattr(self,'_alarm_cancel_pending',None)
        if not pend:return None
        if (now or time.monotonic())-pend['at']>45.:
            self._alarm_cancel_pending=None;return None
        return pend

    def _voice_intent(self,text):
        """對話中的鬧鐘意圖（建立/查看/取消）。命中回傳要說的一句，未命中回 None 交給 AI。"""
        if not self._alarm_enabled():return None
        raw=str(text or '').strip()
        if not raw:return None
        t=re.sub(r'[^0-9a-zA-Z\u4e00-\u9fff]+','',raw).lower()
        # 0) 取消待確認：先複述過，這裡只等一句「對」；說「不要」就留著。
        pend=self._alarm_cancel_pending_check()
        if pend:
            if self._CANCEL_NO.match(t) or re.search(r'^(?:不|不要|不用|别|別|算了|保留|留着|留著)',t):
                self._alarm_cancel_pending=None
                return '好，那就不取消，留著。'
            # 改口說「取消喝水的提醒」：換對象，丟掉舊的待確認重新匹配。
            if re.search(r'取消|刪除|删除',t) and len(t)>4 and not self._CANCEL_YES.match(t):
                self._alarm_cancel_pending=None;pend=None
        if pend and (self._CANCEL_YES.match(t) or (len(t)<=10 and re.search(r'对|對|是的|确认|確認|確定|确定|可以|取消吧',t))):
            hit=self._alarms.cancel_ids(pend['ids'])
            self._alarm_cancel_pending=None
            if not hit:return '咦，这个提醒已经不在了。'
            self._alarm_log('cancel',labels=[a['label'] for a in hit],reason='voice_confirm')
            return '好，已经取消%s。'%'、'.join('「%s」'%a['label'] for a in hit[:3])
        if pend:
            # 沒聽懂就把複述再說一遍，別偷偷取消。
            labels=[a['label'] for a in self._alarms.pending() if a['id'] in pend['ids']]
            if labels:
                return '要取消%s吗？你说“对”我就取消，说“不要”就留着。'%('、'.join('「%s」'%x for x in labels[:3]))
            self._alarm_cancel_pending=None
        # 1) 取消：先複述要取消哪一個，等用戶確認後才真的刪。
        if self._CANCEL_SUBJECT.search(t) and not self._NOT_ALARM.search(t):
            items=self._alarms.match(raw)
            if not items:return '现在没有这个提醒哦。'
            if len(items)>1 and not re.search(r'全部|所有|都|全删|全刪|每個|每个',t):
                first=items[0]
                return '你有%d个提醒，最近的是%s「%s」。要取消哪一个？'%(
                    len(items),alarm_clock.describe_time(datetime.fromtimestamp(first['at'])),first['label'])
            self._alarm_cancel_pending={'ids':[a['id'] for a in items],'at':time.monotonic()}
            if len(items)==1:
                a=items[0]
                return '你是要取消「%s」这个提醒吗？说“对”我就取消。'%a['label']
            return '要把这%d个提醒都取消吗？说“对”我就都取消。'%len(items)
        # 純否定（「不要」「算了」）：安撫一句就留著，別丟給 LLM 亂答。
        if len(t)<=6 and self._CANCEL_NO.match(t) and self._alarms.pending() and not self._CANCEL_SUBJECT.search(t):
            return '好，那就不取消，留着。'
        if re.search(r'(有什么|有哪些|有几个|查看|查一下|還有|还有)\s*(闹钟|鬧鐘|提醒)|(闹钟|鬧鐘|提醒)(列表|清單|清单)',raw):
            items=self._alarms.pending()
            if not items:return '现在还没有提醒哦。'
            first=items[0]
            return '你有%d个提醒，最近的是%s提醒你「%s」。'%(len(items),alarm_clock.describe_time(datetime.fromtimestamp(first['at'])),first['label'])
        req=alarm_clock.parse_request(raw,cfg=self.cfg)
        if req:
            item=self._alarms.add(req['at'],req['label'],source='voice')
            self._alarm_log('create',label=item['label'],at=req['at_text'],spoken=raw)
            # 複述一遍確認，避免時間或事項聽錯；有誤可直接說「取消提醒」。
            return '好，我记好了：%s，提醒你「%s」。要取消就说「取消提醒」。'%(
                alarm_clock.describe_time(datetime.fromtimestamp(req['at'])),req['label'])
        return None

    def _alarm_request_phrase(self,label,attempt):
        """背景產生本次提醒措辭（LLM 隨機），完成後由 _tick_alarms 播放。"""
        self._alarm_phrase_busy=True
        cfg=self.cfg;last=self._alarm_last_phrase;q=self._alarm_phrase_q
        try:
            import local_ai
            model=local_ai.model_name(cfg)
        except Exception:
            model='qwen2.5:0.5b'
        def job():
            import alarm_clock as ac
            try:text=ac.phrase(label,attempt,cfg,model=model,last=last)
            except Exception:text=ac.fallback_phrase(label,attempt,last)
            q.put(text)
        threading.Thread(target=job,daemon=True,name='axi-alarm-phrase').start()

    def _alarm_voice_close(self,text):
        """響鈴期間只認關閉短語，命中就收牌，不開新對話。"""
        t=re.sub(r'[^0-9a-zA-Z\u4e00-\u9fff]+','',str(text or '')).lower()
        if not t or len(t)>14:return False
        # 「關閉電腦/網頁」是指令不是關鬧鐘，交給正常對話處理。
        if re.search(r'电脑|電腦|程序|程式|窗口|視窗|浏览器|瀏覽器|网页|網頁|游戏|遊戲',t):return False
        return bool(re.search(r'关闭|關閉|关掉|關掉|关一下|關一下|关了|關了|取消|停止|停下|停掉|安静|安靜|闭嘴|閉嘴|别吵|別吵|知道了|知道啦|好了|好喔|收到|不用了|不需要|退下|再见|再見|阿西',t))

    def _alarm_listen_once(self):
        """播報間隙開一個短監聽窗口，讓用戶能直接喊「關閉」。"""
        if self._alarm_listen_busy or not self._alarms.ringing:return
        if self._voice_session is not None or getattr(self,'_ai_open',False):return
        self._alarm_listen_busy=True
        stop=threading.Event();self._alarm_listen_stop=stop
        cfg=self.cfg
        wait=max(2.,min(8.,float(cfg.get('alarm_clock',{}).get('listen_seconds',5.))))
        thr=float(cfg.get('local_ai',{}).get('threshold',.004))
        def job():
            try:
                import local_ai
                audio,rate=local_ai.capture(stop,wait=wait,max_phrase=5.,threshold=thr)
                if audio is None or stop.is_set():return
                text=local_ai.transcribe(audio,rate,language='zh')
                if self._alarm_voice_close(text):
                    self._alarm_close_hit=True
                    self._alarm_log('voice_close',heard=text)
            except Exception as e:self._alarm_log('listen_err',err=type(e).__name__+':'+str(e)[:80])
            finally:self._alarm_listen_busy=False
        threading.Thread(target=job,daemon=True,name='axi-alarm-listen').start()

    def _alarm_close_ack(self):
        """語音關掉後回一句，讓用戶知道聽到了。"""
        if not self.cfg.get('alarm_clock',{}).get('ack_voice',True):return
        QTimer.singleShot(300,lambda:self._alarm_play('好，關掉囉。'))

    def _alarm_play(self,text):
        if self._voice_session is not None or getattr(self,'_ai_open',False):return False
        # 播報要獨佔麥克風：先關掉關閉詞監聽窗口，避免錄進自己的聲音。
        if self._alarm_listen_stop is not None:self._alarm_listen_stop.set()
        # 麥克風要在播報前確實釋放；timeout=0 時執行緒通常還沒退出，會一直判定失敗。
        if not self._local_wake.pause(timeout=1.5):
            self._alarm_log('play_wait_mic',text=text);return False
        import local_ai
        self._alarm_phrase_busy=False
        self._alarm_last_phrase=text
        self._alarm_voice=True
        self._alarm_log('play',text=text)
        self._voice_caption_cancelled=False
        self._sentence_playback.reset();self._playback.reset()
        self._alarm_notice(text,5.)
        def runner(key,persona,voice,seconds,stop,events):local_ai.speak(text,stop,events)
        self._voice_session=VoiceSession(runner,None,local_ai.PERSONA,None,max(8,min(30,len(text))))
        return True

    def _alarm_keep_sign(self):
        label=self._alarms.ringing_label
        if not label or self._sign_texture is None:return False
        event=getattr(self,'_task_event',None) or {}
        if self._task_active and self._task_paths and not event.get('alarm'):return False  # 不搶真實任務牌
        mono=time.monotonic()
        if self._sign_cycle.start is None:
            if not self._sign_cycle.trigger(mono,persistent=True):return False
            self._task_frames={}
        # 牌面三行：第一行事项（自适应字号），下面两行小字操作提示。
        text='⏰ %s'%label
        sub='用鼠標點我一下\n或叫「阿西阿西」關掉'
        if text!=getattr(self,'_task_text',None) or sub!=getattr(self,'_task_sub',None) or getattr(self,'_task_head',None):self._task_frames={}
        self._task_active=True;self._task_paths=[];self._task_event={'alarm':True,'label':label}
        self._task_text=text;self._task_head=None;self._task_sub=sub;self._task_pixmap=None;self._task_index=-1;self._task_hold_at=None
        if self.sign_state=='hidden':self.sign_state='rise';self.sign_t=0.
        self.update()
        return True

    def _tick_alarms(self,now):
        if not self._alarm_enabled():return
        # 響鈴時喊「關閉」被短監聽窗口捕獲：收牌並回一句。
        if self._alarm_close_hit:
            self._alarm_close_hit=False
            if self._alarms.ringing:
                if self._dismiss_alarm('voice'):
                    self._alarm_close_ack()
                    return
        if self._alarm_voice and self._voice_session is None:self._alarm_voice=False
        try:
            text=self._alarm_phrase_q.get_nowait()
            self._alarm_phrase_busy=False;self._alarm_pending_text=text
        except queue.Empty:text=None
        if self._alarm_pending_text and self._voice_session is None and not getattr(self,'_ai_open',False):
            if self._alarm_play(self._alarm_pending_text):self._alarm_pending_text=''
        if self._alarms.ringing:self._alarm_keep_sign()
        # 響鈴期間：播報結束後的間隙開麥，聽「關閉／停／知道了」。
        if self._alarms.ringing and self._voice_session is None and not self._alarm_phrase_busy \
                and not self._alarm_pending_text and not getattr(self,'_ai_open',False) and self.drag_pos is None:
            if now>=self._alarm_listen_at:self._alarm_listen_at=now+1.2;self._alarm_listen_once()
        # 對話中先讓對方說完；但到點超過 20 秒就讓鬧鐘優先，避免被長對話一直往後拖。
        if self._voice_session is not None and not self._alarm_voice:
            due=self._alarms._due(now)
            if due and now-float(due['at'])>20.:
                self._alarm_log('preempt',label=due['label'])
                try:self._voice_session.cancel()
                except Exception:pass
                self._voice_session=None
                self._local_wake_retry_at=time.monotonic()+1.
            return
        if getattr(self,'_ai_open',False) or self._voice_session is not None or self._queued_wake or self.drag_pos is not None:return
        act=self._alarms.tick(now)
        if not act:return
        self._alarm_log('ring',label=act['label'],spoken=act['spoken'],snooze=act['snooze'])
        self._alarm_keep_sign()
        if not self._alarm_phrase_busy:self._alarm_request_phrase(act['label'],act['spoken'])
        if act['spoken']==1:self._alarm_notice('⏰ %s'%act['label'],6.)

    def _dismiss_alarm(self,reason='click'):
        label=self._alarms.dismiss(reason)
        if not label:return False
        self._alarm_log('dismiss',label=label,reason=reason)
        if self._alarm_voice and self._voice_session is not None:self._voice_session.cancel()
        # 收掉監聽窗口，並讓常駐喚醒監聽在下一秒恢復。
        if self._alarm_listen_stop is not None:
            self._alarm_listen_stop.set();self._alarm_listen_stop=None
        self._alarm_close_hit=False;self._alarm_listen_at=0.
        self._local_wake_retry_at=time.monotonic()+1.
        self._alarm_voice=False;self._alarm_phrase_busy=False;self._alarm_pending_text=""
        self._task_active=False;self._task_paths=[];self._task_event=None;self._task_frames={}
        self._task_pixmap=None;self._task_index=-1;self._task_hold_at=None
        if self._sign_cycle.start is not None:self._sign_cycle.release(time.monotonic())
        self._wake_gate.reset()
        self._alarm_notice('好，鬧鐘關掉了。',4.)
        return True

    def _alarm_list(self):
        items=self._alarms.pending()
        if not items:self._alarm_notice('目前沒有鬧鐘',4.);return
        lines=['%s · %s'%(alarm_clock.describe_time(datetime.fromtimestamp(a['at'])),a['label']) for a in items[:8]]
        self._alarm_notice('；'.join(lines),6.)

    def _alarm_cancel_all(self):
        hit=self._alarms.cancel('')
        self._dismiss_alarm('cancel')
        self._alarm_notice('已取消 %d 個鬧鐘'%len(hit),4.)

    def _alarm_test(self):
        import time as _t
        self._alarms.add(_t.time()+30,'收衣服',source='test')
        self._alarm_notice('30 秒後測試提醒：收衣服',4.)

    def _ack_task(self):
        if self._alarms.ringing and (getattr(self,'_task_event',None) or {}).get('alarm'):
            return self._dismiss_alarm('click')
        if not self._task_active or self._sign_cycle.released is not None:return False
        if getattr(self,"_task_voice",False) and self._voice_session is not None:self._voice_session.cancel()
        task_notify.acknowledge(self._task_paths)
        for path in self._task_paths:self._task_spoken.discard(str(path))
        self._task_paths=[]
        self._sign_cycle.release(time.monotonic());self._wake_gate.reset();self.update();return True

    def _agent_settings(self):
        from agent_settings import edit
        result=edit(self)
        if result is not None:self.cfg['agent_notifications']=result;save_config(self.cfg)

    def register_character(self,key,name,renderer):
        """Register a trusted IP renderer implementing the shared scene contract."""
        self._characters.register(key,name,renderer)
        if self.tray:self.tray.setContextMenu(self._tray_menu())

    def _save_agent_setup(self):
        save_config(self.cfg)

    def _agent_connect(self,first=False):
        from agent_connect import show
        show(self,first)

    def _agent_autolink(self):
        from agent_autolink import show
        show(self)

    def _autolink_silent(self):
        """開機背景自癒：只修路徑，不彈視窗、不碰驗證狀態。失敗也靜默。"""
        try:
            import agent_autolink as al
            report = al.autolink(apply=True)
            changed = [r['name'] for r in report.values() if r.get('changed')]
            self.cfg.setdefault('agent_autolink', {})
            self.cfg['agent_autolink']['last_run'] = time.time()
            self.cfg['agent_autolink']['last_report'] = {
                k: {'status': r['status'], 'path': r['path']} for k, r in report.items()}
            # 已設定過就萬年不再彈首次精靈；啟動自癒本身即視為已設定。
            if self.cfg.get('agent_setup', {}).get('seen') or changed or al.healthy(report):
                self.cfg.setdefault('agent_setup', {})['seen'] = True
            self._save_agent_setup()
            if changed:
                print('AXI autolink: repaired ' + ', '.join(changed))
        except Exception as exc:
            print('AXI autolink skipped:', exc)

    def _agent_guide(self):
        from agent_guide import show
        show(self)

    def _agent_diagnostics(self):
        from agent_guide import show_diagnostics
        show_diagnostics(self)

    def _task_details(self):
        from PySide6.QtWidgets import QMessageBox
        event=getattr(self,'_task_event',None)
        if not event:QMessageBox.information(self,'任務通知','目前沒有正在顯示的通知。');return
        box=QMessageBox(self);box.setWindowTitle('任務通知');box.setTextFormat(Qt.PlainText)
        box.setText('來源：'+event['source']+'\n任務：'+event['title']+'\n狀態：'+event['status']+'\n'+event['summary']);box.exec()

    def _tick_music(self, now, dt):
        """检测音乐播放，驱动摇摆/陶醉闭眼/音符。只在不打扰用户操作时启用。"""
        cfg = self.cfg.get("music_dance", {})
        if self.music_detector is None:
            try:
                import music_mode
                self.music_detector = music_mode.MusicDetector(cfg)
            except Exception:
                self.music_detector = False
        if not self.music_detector:
            self.music_active = False
            self.music_t += (0.0 - self.music_t) * min(1.0, dt * 4.0)
            return
        test_flag = os.path.join(BASE_DIR, ".axi_music_test")
        if os.path.exists(test_flag):
            try:
                os.unlink(test_flag)
            except Exception:
                pass
            self._music_test_until = now + 12.
        force = now < self._music_test_until
        detected = bool(self.music_detector.update(time.monotonic())) or force
        quiet = (self.current in ("idle", "mouse") and self.drag_pos is None and self._head_press is None
                 and self.sign_state == "hidden" and not self._chat_focus()
                 and not self._queued_wake and not getattr(self, "_ai_open", False)
                 and getattr(self, "_delete_pose", None) is None
                 and getattr(getattr(self, "_shift", None), "start", None) is None
                 and self._playback.cue is None)
        active = force or (detected and quiet and bool(cfg.get("enabled", True))
                           and not self.settings.get("paused", False))
        diag = (active, bool(detected), self.current, bool(self._chat_focus()),
                self.sign_state, bool(self._playback.cue))
        if diag != getattr(self, "_music_diag", None):
            self._music_diag = diag
            try:
                with open(os.path.join(BASE_DIR, "music_detect.log"), "a", encoding="utf-8") as _f:
                    _f.write("%s active=%s detected=%s current=%s chat=%s sign=%s speech=%s reason=%s\n" %
                             (time.strftime("%H:%M:%S"), active, detected, self.current,
                              diag[3], diag[4], diag[5],
                              getattr(self.music_detector, "reason", "")))
            except Exception:
                pass
        if active and not self.music_active:
            self.music_since = now
            self.next_music_note = min(self.next_music_note, now + 0.35)
            self.next_music_blink = min(self.next_music_blink, now + 0.8)
        self.music_active = active
        target = 1.0 if active else 0.0
        self.music_t += (target - self.music_t) * min(1.0, dt * (4.0 if target else 3.0))
        if self.music_t < 0.004:
            self.music_t = 0.0
        if self.music_t <= 0.0:
            return
        self.music_phase += dt * (2.0 * math.pi / max(0.4, float(cfg.get("sway_seconds", 1.7))))
        # 固定周期只作为兜底；正常情况由下面检测到的拍点驱动点头。
        nod_period = float(cfg.get("nod_seconds", 0.9))
        self.music_nod_phase += dt * (2.0 * math.pi / max(0.3, nod_period))
        if self.beat_tracker is None:
            try:
                import music_mode
                self.beat_tracker = music_mode.BeatTracker(cfg)
            except Exception:
                self.beat_tracker = False
        if self.beat_tracker:
            mono_now = time.monotonic()
            if self.beat_tracker.sample(mono_now):
                self.nod_hit_at = mono_now
                self.nod_beat_interval = self.beat_tracker.interval(nod_period)
                if mono_now - self._beat_log_at > 5.0:
                    self._beat_log_at = mono_now
                    try:
                        with open(os.path.join(BASE_DIR, "music_detect.log"), "a", encoding="utf-8") as _f:
                            _f.write("%s beat bpm=%.0f peak=%.4f %s\n" % (
                                time.strftime("%H:%M:%S"), self.beat_tracker.bpm,
                                self.beat_tracker.last_peak, self.beat_tracker.reason))
                    except Exception:
                        pass
        if now >= self.next_music_blink:
            gap = random.uniform(*cfg.get("blink_interval", [2.2, 5.0]))
            self.next_music_blink = now + gap
            self.eye_blink_until = now + random.uniform(*cfg.get("blink_hold", [0.8, 1.6]))
        if now >= self.next_music_note:
            self.next_music_note = now + random.uniform(*cfg.get("note_interval", [3.5, 7.0]))
            self.music_note_until = now + float(cfg.get("note_hold", 2.4))
        # 听歌时不打瞌睡，眼睛保持清亮
        self.dozing = False

    def _tick_idle_actions(self):
        mono=time.monotonic()
        eligible=(self.current=="idle" and self.drag_pos is None and self._head_press is None
                  and not self._chat_focus() and not self._queued_wake and not getattr(self,"_ai_open",False)
                  and not self.settings.get("paused",False) and getattr(self,"_delete_pose",None) is None and getattr(getattr(self,"_shift",None),"start",None) is None)
        allow_sign=bool(self._sign_texture) and self.cfg.get("sign",{}).get("auto_idle",True)
        self.idle_action=self._idle_cycle.step(mono,eligible,self.sign_state!="hidden",allow_sign)
        if self.idle_action=="sign":
            self._trigger_sign_test()
            self.idle_action="rest"
        self._idle_gaze=self._idle_cycle.gaze(mono)
        self._curious_weight=self._idle_cycle.curious_weight(mono)
        target=float(eligible and self.sign_state=="hidden" and self.idle_action=="rest" and self.cfg.get("idle_actions",{}).get("prefer_folded_hands",True))
        self._rest_arm_weight=target  # no typing/rest crossfade

    def _draw_music_note(self, p):
        """头顶飘出的音符 ♪/♫，随摇摆轻浮动，淡入淡出。"""
        if self.music_t <= 0.01:
            return
        now = time.time()
        left = self.music_note_until - now
        if left <= 0.0:
            return
        mc = self.cfg.get("music_dance", {})
        hold = max(0.4, float(mc.get("note_hold", 2.4)))
        age = hold - left
        fade = min(1.0, age / 0.35) * min(1.0, left / 0.55) * self.music_t
        if fade <= 0.01:
            return
        w = self._content_width()
        h = self.body_h or self.height()
        x, y, _ = self._head_map(w * 0.60, h * 0.02)
        lift = min(1.0, age / 0.5) * h * 0.10
        x += math.sin(self.music_phase * 0.75) * w * 0.012
        y -= lift
        color = QColor(mc.get("note_color", "#2E3827"))
        color.setAlphaF(max(0.0, min(1.0, fade)) * 0.95)
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        font = QFont(mc.get("note_font", "Segoe UI Symbol"))
        size = max(16, int(h * float(mc.get("note_scale", 0.085))))
        font.setPixelSize(size)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QPen(color))
        p.setBrush(Qt.NoBrush)
        p.drawText(QRectF(x - size, y - size * 1.15, size * 2.3, size * 1.8),
                   Qt.AlignCenter, "♫")
        small = QFont(font)
        small.setPixelSize(max(11, int(size * 0.62)))
        p.setFont(small)
        p.drawText(QRectF(x + size * 0.75, y - size * 1.9, size * 1.5, size * 1.4),
                   Qt.AlignCenter, "♪")
        p.restore()

    def _draw_zzz(self, p):
        """睡眠 ZZZ 靠在头侧，位置跟随头部变形，短距离漂浮。"""
        if self.sign_state!="hidden" or not self.dozing or getattr(self, "doze_start", None) is None:
            return
        w,h=self._content_width(),self.height(); bh=self.body_h or h
        zc=self.cfg.get("zzz",{}); bw=self.head_pm.width() if self.head_pm is not None else w
        bx,by,_=self._head_map(bw*zc.get("head_x",.82),bh*zc.get("head_y",.21))
        anchor=self._scale_pt_win(bx,by)
        base=QColor(zc.get("color",self.eyes_cfg.get("zzz_color","#2E3827")))
        font=QFont("Arial"); font.setBold(True)
        p.save(); p.setTransform(QTransform(),False)
        p.setRenderHint(QPainter.Antialiasing,True)
        for x,y,ww,hh,size,alpha in rig.sleep_z_layout(anchor,(w,h),self.scale,max(0.,time.time()-self.doze_start),zc):
            if alpha<=.02: continue
            col=QColor(base); col.setAlphaF(alpha); font.setPixelSize(size)
            p.setFont(font); p.setPen(QPen(col)); p.setBrush(Qt.NoBrush)
            p.drawText(QRectF(x,y,ww,hh),Qt.AlignLeft | Qt.AlignVCenter,"Z")
        p.restore()

    def _draw_tiles(self, p):
        lc = self.letters_cfg
        height = lc.get("height", 25)
        pad_x = lc.get("pad_x", 18)
        min_w = lc.get("min_width", 28)
        radius = lc.get("radius", 8)
        rise = lc.get("rise_px", 65)
        swing = lc.get("swing", 9)
        life = lc.get("life", 1.15)
        life_wheel = lc.get("life_wheel", 1.0)
        fade_in = lc.get("fade_in", 10)
        fade_out = lc.get("fade_out", 3)

        bg = QColor(lc.get("bg", "#fffdf6"))
        border = QColor(lc.get("border", "#b0aaab"))
        text = QColor(lc.get("text", "#302d32"))
        font = QFont()
        font.setPixelSize(lc.get("font_size", 14))
        font.setBold(True)
        p.setFont(font)
        fm = p.fontMetrics()

        for t in self.tiles:
            age = t["age"]
            span = life_wheel if t["code"].startswith("Wheel") else life
            # 淡入 age*fade_in / 淡出 (span-age)*fade_out
            alpha = min(age * fade_in, 1.0)
            alpha = min(alpha, max(0.0, (span - age) * fade_out))
            if alpha <= 0:
                continue

            text_w = fm.horizontalAdvance(t["ch"])
            tw = max(min_w, text_w + pad_x)
            x = t["x"] + math.sin(t["id"] * 2.4) * age * swing
            y = t["y"] - rise * age
            rect = QRectF(x - tw / 2, y - height / 2, tw, height)
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)

            a = int(255 * max(0.0, min(1.0, alpha)))
            bg.setAlpha(a)
            border.setAlpha(a)
            text.setAlpha(a)
            p.fillPath(path, bg)
            pen = QPen(border)
            pen.setWidth(1)
            p.setPen(pen)
            p.drawPath(path)

            p.setPen(text)
            p.drawText(rect, Qt.AlignCenter, t["ch"])

    # ---------- 初始位置 ----------
    def _place_initial(self):
        saved=self.cfg.get("window_position")
        if isinstance(saved,list) and len(saved)==2 and all(isinstance(n,int) for n in saved):
            point=QPoint(*saved)
            if any(screen.availableGeometry().contains(point) for screen in QApplication.screens()):self.move(point);return
        mode = self.cfg.get("initial_position", "bottom-right")
        screen = QApplication.primaryScreen().availableGeometry()
        if mode == "bottom-right":
            self.move(screen.right() - self.width() - 24,
                      screen.bottom() - self.height() - 24)
        elif mode == "bottom-left":
            self.move(24, screen.bottom() - self.height() - 24)
        else:
            self.move(screen.center().x() - self._content_width() // 2, screen.center().y() - self.height() // 2)

    # ---------- 测试触发 ----------
    def _trigger_sign_test(self):
        if self._sign_texture is None or getattr(self,"_ai_open",False) or self._voice_session is not None:return
        self._wake_gate.reset();self._notice_until=0.
        if self._sign_cycle.trigger(time.monotonic()):
            self._idle_cycle.reset(time.monotonic());self.idle_action="rest";self._idle_gaze=(0.,0.)
            self.sign_state="rise";self.sign_t=0.;self.update()

    # ---------- 头部唤醒与字幕 ----------
    def _chat_focus(self):
        return self._voice_session is not None or self._queued_wake or self._wake_gate.pending(time.monotonic())

    def _quiet_pose(self, now):
        # Clear stale global input; head and pupils ease toward the screen.
        self.frame_data=None;self.current="idle";self._typing_active=False;self._mouse_active=False
        self.tongue_until=0.;self.grab_until=0.;self.tiles.clear()
        self.last_active_time=now;self.idle_accum=0.;self.dozing=False;self.doze_start=None
        self.lid_until=0.

    def _notice_chat(self,text,seconds=3.):
        self._notice=text;self._notice_until=time.monotonic()+seconds
        if self.tray is not None:
            self.tray.showMessage(VERSION_LABEL,str(text),QSystemTrayIcon.Information,int(seconds*1000))
        self.update()

    def _head_hit(self, pos):
        # Invert exactly the render's person scale, body translation and head warp.
        pm=self.head_pm
        if pm is None or pm.isNull():return False
        x,y=self._inv_scale_pt(pos.x(),pos.y());dx,dy=self._body_delta()
        pt=QPointF(x-dx,y-dy)
        tr=getattr(self,"_head_tr",None)
        if tr is not None:
            inv,ok=tr.inverted()
            if not ok:return False
            pt=inv.map(pt)
        x,y=int(math.floor(pt.x())),int(math.floor(pt.y()))
        if not (0<=x<pm.width() and 0<=y<pm.height()):return False
        # The head texture occupies only its upper alpha silhouette, not full body.
        im=pm.toImage()
        return im.pixelColor(x,y).alpha()>32

    def _toggle_local_wake(self, checked):
        self.cfg.setdefault("local_wake",{})["enabled"]=bool(checked)
        self._local_wake_failed=False;self._local_wake_retry_at=0.;self._queued_wake=False;self._wake_gate.reset()
        if not checked:
            if self._voice_session is not None:self._voice_session.cancel()
            self._local_wake.pause()
            if self.tray is not None:self.tray.setToolTip(VERSION_LABEL+" · 本地语音唤醒已关闭")
        save_config(self.cfg)
        if self.tray is not None:self.tray.setContextMenu(self._tray_menu())

    def _dismiss_to_background(self,spoken=''):
        """语音退下指令：关闭语音监听、取消当前对话、隐藏窗口到系统托盘。"""
        try:
            self.cfg.setdefault("local_wake",{})["enabled"]=False
            self._local_wake_failed=False;self._local_wake_retry_at=0.;self._queued_wake=False
            try:self._wake_gate.reset()
            except Exception:pass
            if self._voice_session is not None:self._voice_session.cancel()
            try:self._local_wake.pause()
            except Exception:pass
            save_config(self.cfg)
            self._voice_status="";self._voice_caption_cancelled=True
            if self.tray is not None:
                try:self.tray.setToolTip(VERSION_LABEL+" · 已退下（語音監聽已關閉，雙擊圖示喚回）")
                except Exception:pass
                try:self.tray.setContextMenu(self._tray_menu())
                except Exception:pass
                try:self.tray.showMessage(VERSION_LABEL,"已退下，語音監聽已關閉。雙擊托盤圖示可喚回。",QSystemTrayIcon.Information,4000)
                except Exception:pass
            self.hide()
            try:
                import voice_actions
                voice_actions._log("dismiss",raw=spoken)
            except Exception:pass
        except Exception as exc:
            try:
                import voice_actions
                voice_actions._log("dismiss_error",raw=spoken,error=repr(exc))
            except Exception:pass

    def _voice_action(self,text):
        """语音识别文本 → 白名单本机操作；未命中返回 None，交回 AI 正常回答。"""
        if not self.cfg.get("voice_actions",{}).get("enabled",True):
            try:voice_actions._log("callback_disabled",raw=text)
            except Exception:pass
            return None
        import voice_actions
        try:
            voice_actions._log("callback",raw=text)
            result=voice_actions.execute(text,self.cfg)
            voice_actions._log("callback_result",raw=text,result=result)
            return result if result[1] else None
        except Exception as exc:
            try:voice_actions._log("callback_error",raw=text,error=repr(exc))
            except Exception:pass
            return None

    def _toggle_voice_actions(self,checked):
        self.cfg.setdefault("voice_actions",{})["enabled"]=bool(checked)
        save_config(self.cfg)
        self._notice_chat("語音本機操作已開啟" if checked else "語音本機操作已關閉",3.)
        if self.tray is not None:self.tray.setContextMenu(self._tray_menu())

    def _show_voice_actions_help(self):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self,"語音本機操作",
            "已開啟。先說「阿西阿西」喚醒，再直接說：\n\n"
            "• 打开计算器 / 打开记事本 / 打开任务管理器 / 打开设置\n"
            "• 打开百度 / 打开B站 / 打开GitHub / 打开网页\n"
            "• 打开微信 / 打开 Chrome（可在 voice_actions.apps 增加程序）\n\n"
            "关机、重启、删除、结束进程等危险操作会被拒绝。")

    def _toggle_music_dance(self,checked):
        """听音乐动画总开关。"""
        self.cfg.setdefault("music_dance",{})["enabled"]=bool(checked)
        save_config(self.cfg)
        if self.music_detector:
            try:self.music_detector.enabled=bool(checked)
            except Exception:pass
        if not checked:
            self._music_test_until=0.
        self._notice_chat("聽音樂動畫已開啟" if checked else "聽音樂動畫已關閉",3.)
        if self.tray is not None:self.tray.setContextMenu(self._tray_menu())

    def _test_music_dance(self):
        """手动预览 12 秒，不需要真的放音乐。"""
        self._music_test_until=time.time()+12.
        self._notice_chat("聽音樂動畫預覽 12 秒",3.)

    def _toggle_asr_precision(self,checked):
        """高精度 fp32（更准、多占约 700MB）/ 快速 int8（省内存）。下次对话生效。"""
        import local_ai
        self.cfg.setdefault("local_ai",{})["asr_model"]="auto" if checked else "int8"
        save_config(self.cfg)
        try:local_ai.recognizer.cache_clear()
        except Exception:pass
        label="高精度語音辨識（更準）" if checked else "快速語音辨識（省記憶體）"
        if self.tray is not None:
            try:self.tray.showMessage(VERSION_LABEL,label+" · 下次對話生效",QSystemTrayIcon.Information,3000)
            except Exception:pass
            self.tray.setContextMenu(self._tray_menu())

    def _show_asr_status(self):
        from PySide6.QtWidgets import QMessageBox
        import local_ai
        label=local_ai.asr_label()
        desc={"fp32":"高精度（非量化，約 900MB，中文最準）",
              "int8":"快速（int8 量化，較省記憶體）",
              "none":"未安裝"}.get(label,label)
        pref=self.cfg.get("local_ai",{}).get("asr_model","auto")
        want={"auto":"自動（優先高精度）","int8":"快速（int8）"}.get(pref,str(pref))
        QMessageBox.information(self,VERSION_LABEL+" · 語音辨識模型",
            "目前使用："+desc+"\n偏好設定："+want+"\n\n"
            "在高精度模式下，若模型尚未安裝，下次啟動會自動下載（約 900MB）。\n"
            "辨识不清時可先噴「阿西阿西」喚醒，靠近麥克風、減低環境噪音後再說一次。")

    def _show_local_wake_status(self):
        from PySide6.QtWidgets import QMessageBox
        if not self.cfg.get("local_wake",{}).get("enabled",True):
            state="已关闭。请先勾选本地语音唤醒。"
        elif self._voice_session is not None or getattr(self,"_ai_open",False):
            state="对话或设置期间暂停离线监听；本地对话采用轮流说话，可点击头部停止。"
        else:
            local=self._local_wake
            state=(getattr(self,"_last_local_error", "")+"\n" if getattr(self,"_last_local_error", "") else "")+local.status+"\n麦克风："+local.device_name+"\n最近命中："+local.last_hit+"\n本次监听收到的最大音量："+str(round(local.peak*100,1))+"%（相对满幅 RMS）"
        state+="\n唤醒来源："+self._local_wake.last_source+"\n同音后备："+self._local_wake.fallback_status+"\n诊断："+self._local_wake.diagnostic+"\n对话交接："+("等待麦克风释放" if self._queued_wake else (self._voice_status or "待机"))
        from language_policy import preferred_locale
        state+="\n默认语种："+str(preferred_locale(self.cfg))+" · 当前会话："+str(getattr(self,"_voice_language","") or "未开始")+" · 待确认："+str(getattr(self,"_pending_language",None) or "无")
        state+="\n最近一次对话识别："+(getattr(self,"_last_heard","") or "尚无")+"\n键鼠动画监听："+("运行中" if self.monitor.running else "未运行")
        QMessageBox.information(self,VERSION_LABEL+" · 语音状态",VERSION_LABEL+"\n运行目录："+BASE_DIR+"\n\n"+state+"\n\n可关闭桌宠后运行 test_wake_microphone.py，单独测试麦克风和关键词。")

    def _tick_local_wake(self):
        local=self._local_wake;now=time.monotonic()
        if self._voice_session is not None or getattr(self,"_ai_open",False):return
        if self._queued_wake:
            self._start_head_voice()
            return
        if not self.cfg.get("local_wake",{}).get("enabled",True):return
        while True:
            try:kind,value=local.events.get_nowait()
            except queue.Empty:break
            if kind=="error":
                first=not self._local_wake_failed
                self._local_wake_failed=True;self._local_wake_retry_at=now+20.
                self._last_local_error=str(value)
                if self.tray is not None:self.tray.setToolTip(VERSION_LABEL+" · 离线唤醒不可用，20秒后重试")
                if first:self._notice_chat(value,5.)
                return
            if kind=="ready":
                self._local_wake_failed=False;self._last_local_error=""
                if self.tray is not None:self.tray.setToolTip(VERSION_LABEL+" · 麦克风监听中（离线）")
                continue
            if kind not in ("single","double"):continue
            # 鬧鐘響鈴中：叫「阿西阿西」就是關掉鬧鐘（單聲阿西容易誤觸，不關）。
            if self._alarms.ringing and (kind=="double" or self.cfg.get("local_wake",{}).get("single_phrase",False)):
                self._dismiss_alarm('wake:'+kind)
                self._notice_until=0.
                return
            # 任務牌舉著時：叫「阿西阿西」只是把牌子收好，不進對話。
            if (kind=="double" or self.cfg.get("local_wake",{}).get("single_phrase",False)) and getattr(self,'_task_active',False) and not (getattr(self,'_task_event',None) or {}).get('alarm'):
                if self._ack_task():
                    self._notice='好，收起來了。';self._notice_until=time.monotonic()+2.
                self._wake_gate.reset();self.update();return
            # The microphone worker alone decides double wake using audio time.
            # The GUI gate is only a visible prompt / manual head-click shortcut.
            if kind=="double" or self.cfg.get("local_wake",{}).get("single_phrase",False):
                self._wake_gate.reset()
                self._interrupt_sign_for_voice()
                self._start_head_voice();return
            self._wake_gate.reset();self._wake_gate.click(now)
            self._notice_until=0.;self._sentence_playback.reset();self._playback.reset();self.eye_blink_until=0.;self.update()
        # 響鈴期間麥克風交給「關閉詞」監聽窗口，常駐喚醒先不搶。
        if not self._queued_wake and not self._alarms.ringing and (not local.thread or not local.thread.is_alive()) and now>=self._local_wake_retry_at:
            if self.tray is not None:self.tray.setToolTip(VERSION_LABEL+" · 正在启动麦克风监听…")
            local.start()

    def _interrupt_sign_for_voice(self):
        if self.sign_state=="hidden":return
        # Do not acknowledge task files: the same notification is shown again
        # after the conversation. A promotional sign can simply be interrupted.
        self._sign_cycle.interrupt()
        self.sign_state="hidden";self.sign_t=0.
        self._task_active=False;self._task_paths=[];self._task_pixmap=None;self._task_index=-1;self._task_frames={};self._task_event=None
        self.update()

    def _direct_voice(self):
        if getattr(self,"_task_voice",False) and self._voice_session is not None:
            self._voice_session.cancel();self._interrupt_sign_for_voice();self._queued_wake=True;return
        if self._voice_session is not None or getattr(self,"_ai_open",False):return
        self._wake_gate.reset()
        self._interrupt_sign_for_voice()
        self._start_head_voice()

    def _head_click(self):
        if getattr(self,"_ai_open",False) or self.sign_state!="hidden":return
        if self._voice_session is not None:
            self._voice_caption_cancelled=True;self._wake_greeting_text="";self._voice_session.cancel();self._sentence_playback.reset();self._playback.reset();self._reset_voice_mouth();self._voice_status="正在结束对话…";self._greeting_until=0.
        elif self._wake_gate.click(time.monotonic())=="start":
            self._start_head_voice()
        else:
            self._notice_until=0.;self.eye_blink_until=0.
        self.update()

    def _set_voice_level(self,level):
        self._ai_voice_level=float(level)
        self._speech_mouth.feed(level,time.monotonic())

    def _reset_voice_mouth(self):
        self._ai_voice_level=0.
        self._speech_mouth.reset()

    def _start_head_voice(self):
        import local_ai
        if not self._local_wake.pause(timeout=0.):
            self._queued_wake=True
            if self.tray is not None:self.tray.setToolTip(VERSION_LABEL+" · 正在交接麦克风…")
            return
        self._queued_wake=False;self._wake_gate.reset()
        self._reset_voice_mouth()
        self._sentence_playback.reset()
        self._playback.reset()
        self._voice_caption_cancelled=False
        self._last_local_error=""
        self._last_heard=""
        self._voice_language="";self._pending_language=None
        self._voice_status="正在准备本地 AI…"
        if self.tray is not None:self.tray.setToolTip(VERSION_LABEL+" · 正在准备本地语音对话…")
        self._greeting_until=0.
        self._notice_until=0.
        seconds=int(self.cfg.get("head_chat",{}).get("voice_seconds",60))
        from language_policy import preferred_locale,base_language,localize
        language_locale=preferred_locale(self.cfg)
        greeting=choose_greeting(getattr(self,"_last_wake_greeting",None)) if base_language(language_locale)=="zh" else "Hi, I am here!"
        greeting=localize(greeting,base_language(language_locale),language_locale)
        self._voice_language=base_language(language_locale)
        self._last_wake_greeting=greeting
        self._wake_greeting_text=greeting
        self._voice_session=VoiceSession(partial(local_ai.live_run,model=local_ai.model_name(self.cfg),idle_seconds=self.cfg.get("local_wake",{}).get("idle_seconds",20),greeting=greeting,threshold=self.cfg.get("local_ai",{}).get("threshold",.006),lookup_settings=dict(self.cfg.get("daily_lookup",{})),language_locale=language_locale,action_callback=self._voice_action,intent_callback=self._voice_intent,accept_short=self._alarm_short_ok),None,local_ai.PERSONA,None,max(1,min(300,seconds)))

    def _tick_head_chat(self):
        self._wake_gate.pending(time.monotonic())
        session=self._voice_session
        if session is None:return
        for kind,value in session.drain():
            if kind=="status":
                status=str(value)
                if not session.stop.is_set():
                    self._voice_status="正在聆听…" if "聆聽" in status or "聆听" in status else status
                    if self.tray is not None:self.tray.setToolTip(VERSION_LABEL+" · "+self._voice_status)
            elif kind=="web_clear":
                self._last_web_sources=[]
            elif kind=="web_sources":
                self._last_web_sources=list(value)
            elif kind=="language":
                self._voice_language,self._pending_language=value
            elif kind=="voice_action":
                ok,message,spoken=value
                self._sentence_playback.reset();self._playback.reset()
                if message:self._notice_chat(message,4.)
                self._voice_status=message or self._voice_status
                self.last_active_time=time.time()
            elif kind=="voice_verified":
                self._voice_status="音色已确认"
            elif kind=="dismiss":
                # 语音说「退下/拜拜/再见/关闭」：隐藏到托盘并关闭监听。
                self._dismiss_to_background(str(value or ''))
            elif kind=="greeting_error":
                self._notice_chat(str(value),5.)
            elif kind in ("transcript","line","subtitle","subtitle_user","reply_clear"):
                if not getattr(self,"_voice_caption_cancelled",False):self._feed_reply_caption(kind,value)
                if kind in ("transcript","line") and value[0]=="你":
                    self._last_heard=str(value[-1])
                    self._voice_status="正在思考…"
            elif kind=="speech_start":
                if not session.stop.is_set() and not self._voice_caption_cancelled:
                    self._wake_greeting_text="";self._sentence_playback.reset();self._playback.start(value)
                    self._voice_status="正在回答…"
            elif kind=="speech_end":
                self._playback.finish(time.monotonic(),bool(value) or self._voice_caption_cancelled)
                self._reset_voice_mouth()
            elif kind=="level":
                self._set_voice_level(0. if session.stop.is_set() else value)
                if self._ai_voice_level>.035 and not session.stop.is_set():self._voice_status="正在回答…"
                elif self._voice_status=="正在回答…":self._voice_status="正在聆听…"
            elif kind=="error":
                self._last_local_error=str(value);self._wake_greeting_text=""
                print(VERSION_LABEL+" · "+str(value),flush=True)
                self._sentence_playback.reset();self._playback.reset();self._reset_voice_mouth();self._notice_chat(str(value),5.);self._greeting_until=0.
            elif kind=="worker_done":
                if getattr(self,"_task_voice",False):self._playback.reset();self._sentence_playback.reset()
                self._voice_session=None;self._task_voice=False;self._wake_greeting_text="";self._local_wake_retry_at=time.monotonic()+1.;self._reset_voice_mouth();self._greeting_until=0.
                self._voice_status="";self._voice_language="";self._pending_language=None
                if self.tray is not None:self.tray.setToolTip(VERSION_LABEL+" · "+("正在恢复离线监听…" if self.cfg.get("local_wake",{}).get("enabled",True) else "本地语音唤醒已关闭"))
                self._subtitle_until=max(self._subtitle_until,time.monotonic()+4.)
                self.last_active_time=time.time()
                break

    def _show_web_sources(self):
        from PySide6.QtWidgets import QDialog,QTextBrowser,QVBoxLayout
        from html import escape
        hits=getattr(self,"_last_web_sources",[])
        box=QDialog(self);box.setWindowTitle("最近網路搜尋來源");box.resize(520,380)
        layout=QVBoxLayout(box);browser=QTextBrowser(box);browser.setOpenExternalLinks(True);layout.addWidget(browser)
        browser.setHtml("<br><br>".join('<a href="'+escape(h.url,quote=True)+'">'+escape(h.title)+'</a><br>'+escape(h.snippet[:300]) for h in hits) if hits else "尚未有網路搜尋結果。試試：幫我上網查最新科技消息。")
        box.exec()

    def _feed_reply_caption(self,kind,value):
        # The same strict output-only route is used by head wake and settings voice.
        now=time.monotonic()
        if kind=="reply_clear":
            self._sentence_playback.reset()
            if hasattr(self,"_playback"):self._playback.reset()
        elif kind=="transcript":
            who,mode,txt=value
            if who=="阿蜥":self._sentence_playback.feed(who,mode,txt,now)
        elif kind=="line":
            who,txt=value
            if who=="阿蜥":self._sentence_playback.feed(who,"done",txt,now)
        elif kind=="subtitle":self._sentence_playback.feed("阿蜥","partial",value,now)

    def _sync_chat_caption(self):
        now=time.monotonic()
        text=self._sentence_playback.sample(now,self._ai_voice_level>.035)
        if hasattr(self,"_playback"):
            spoken,_=self._playback.sample(now)
            if self._playback.cue is not None or spoken:text=spoken
        if getattr(self,"_wake_greeting_text","") and self._voice_session is not None and not text:
            text=self._wake_greeting_text
        if self.sign_state != "hidden":
            if self._wake_gate.pending(now):self._caption_window.sync("？");return
            if getattr(self,"_task_active",False):self._caption_window.sync("");return
            promo=sr.sign_caption(self.sign_state,self.cfg.get("sign",{}))
            if promo:self._caption_window.sync(promo, fixed_lines=True)
            else:self._caption_window.sync("？" if self._wake_gate.pending(now) else "")
            return
        # Only the deliberate first-click prompt is allowed besides replies.
        if getattr(self,"_queued_wake",False):
            text="我在！"
        elif self._voice_session is None and self._wake_gate.pending(now):
            text="？"
        elif now<self._notice_until and getattr(self,"_last_local_error",""):
            # Make local startup failures visible even without system tray notifications.
            text=self._last_local_error
        self._caption_window.sync(text)

    def _shutdown_head_voice(self):
        self._local_wake.pause()
        self._caption_window.hide()
        if self._voice_session is not None:
            self._voice_session.cancel()
            self._voice_session.thread.join(timeout=6.)
        self.monitor.stop()

    # ---------- 点击与拖拽 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if getattr(self,"_task_active",False):
                self._task_press=e.globalPosition().toPoint();self.drag_pos=self._task_press-self.frameGeometry().topLeft();self._head_press=None;e.accept();return
            lp=e.position();kb_rect=self.keyboard_prop_rect
            self._idle_cycle.reset(time.monotonic());self.idle_action="rest";self._idle_gaze=(0.,0.)
            self._wf_pause_until=time.time()+4.
            if kb_rect is not None and kb_rect.contains(lp):
                self._head_press=None;self.drag_pos=None
                self._trigger_sign_test();e.accept();return
            if self._head_hit(lp):
                self._head_press=e.globalPosition().toPoint()
                self.drag_pos=None;e.accept();return
            self.drag_pos=e.globalPosition().toPoint()-self.frameGeometry().topLeft()
        elif e.button() == Qt.RightButton:
            self.show_menu(e.globalPosition().toPoint())

    def mouseDoubleClickEvent(self,e):
        # Qt sends this INSTEAD of the second press for fast double-clicks.
        self.mousePressEvent(e)

    def mouseMoveEvent(self,e):
        if self._head_press is not None and e.buttons() & Qt.LeftButton:
            if (e.globalPosition().toPoint()-self._head_press).manhattanLength()>=QApplication.startDragDistance():
                self.drag_pos=self._head_press-self.frameGeometry().topLeft();self._head_press=None
        if self.drag_pos is not None and e.buttons() & Qt.LeftButton:
            if getattr(self,"_task_press",None) is not None and (e.globalPosition().toPoint()-self._task_press).manhattanLength()<QApplication.startDragDistance():return
            self.move(e.globalPosition().toPoint()-self.drag_pos)

    def mouseReleaseEvent(self,e):
        if e.button()!=Qt.LeftButton:return
        if getattr(self,"_task_press",None) is not None:
            press=self._task_press;self._task_press=None
            if (e.globalPosition().toPoint()-press).manhattanLength()<QApplication.startDragDistance():self._ack_task();self.drag_pos=None;e.accept();return
        if self._head_press is not None:
            if (e.globalPosition().toPoint()-self._head_press).manhattanLength()<QApplication.startDragDistance() and self._head_hit(e.position()):
                self._head_click()
            self._head_press=None
        if self.drag_pos is not None and hasattr(self,"cfg"):self.cfg["window_position"]=[self.x(),self.y()];save_config(self.cfg)
        self.drag_pos=None;self._wf_pause_until=time.time()+4.;e.accept()

    # ---------- Ctrl + 滚轮 调大小 ----------
    def wheelEvent(self, e):
        if not (e.modifiers() & Qt.ControlModifier):
            e.ignore()
            return
        delta = e.angleDelta().y()
        if delta == 0:
            return
        self._resize_display(14 if delta > 0 else -14)
        e.accept()

    def _resize_display(self, step):
        cur = int(self.cfg.get("display_size", 320))
        new = cur + step
        new = max(150, min(900, new))
        if new == cur:
            return
        self.cfg["display_size"] = new
        geo = self.geometry()
        cx, by = geo.x() + self._content_width() // 2, geo.bottom()
        self.show_pose(self.current)
        self.move(cx - self._content_width() // 2, by - self.height())
        self.update()
        self.cfg["window_position"]=[self.x(),self.y()]
        save_config(self.cfg)

    def open_ai_settings(self):
        if getattr(self,"_ai_open",False): return
        if self._voice_session is not None:
            self._notice_chat("请先点击头部结束对话");return
        self._wake_gate.reset();self._queued_wake=False
        from local_dialog import LocalDialog
        previous=self.auto_follow
        self._ai_open=True
        if not self._local_wake.pause():
            self._ai_open=False;self._notice_chat("本地麦克风未释放，请稍后重试",5.);return
        listeners=(self.monitor._kb,self.monitor._ms)
        self.toggle_follow(False)
        self.tiles.clear()
        try:
            # Stop global input hooks while chatting in the text dialog.
            for listener in listeners:
                if listener is not None and listener.is_alive(): listener.join(timeout=1.)
            if any(listener is not None and listener.is_alive() for listener in listeners):
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self,"AI 设置","全局监听尚未停止，暂不打开对话窗口。请退出重启后再试。")
                return
            self.monitor.stop()
            dialog=LocalDialog(self)
            dialog.exec()
        finally:
            self._ai_open=False
            self._local_wake_retry_at=time.monotonic()+1.
            self.tiles.clear()
            self.toggle_follow(previous)

    # ---------- 菜单 ----------
    def show_menu(self,pos):
        menu=self._common_menu(self);menu.exec(pos)

    def _common_menu(self,parent=None):
        menu=QMenu(parent)
        def action(container,label,fn):
            a=container.addAction(label);a.triggered.connect(lambda checked=False:fn());return a
        def toggle(label,value,fn):
            a=menu.addAction(label);a.setCheckable(True);a.setChecked(value);a.toggled.connect(fn)
        action(menu,'顯示阿蜥（喚回）',self._restore_from_tray)
        menu.addSeparator()
        toggle('開機自動啟動',bool(self.cfg.get('autostart',{}).get('enabled',True)),self.set_autostart)
        toggle('隨機待機舉牌（小遊戲）',bool(self.cfg.get('sign',{}).get('auto_idle',False)),self.set_idle_sign)
        toggle('自動語音喚醒（阿西阿西）',bool(self.cfg.get('local_wake',{}).get('enabled',True)),self._toggle_local_wake)
        toggle('語音控制本機（開網頁/程式）',bool(self.cfg.get('voice_actions',{}).get('enabled',True)),self._toggle_voice_actions)
        action(menu,'立即語音對話',self._direct_voice)
        menu.addSeparator()
        action(menu,'放大（Ctrl＋滾輪向上）',partial(self._resize_display,14))
        action(menu,'縮小（Ctrl＋滾輪向下）',partial(self._resize_display,-14))
        menu.addSeparator();agent=menu.addMenu('AI Agent 任務連動')
        action(agent,'多 Agent 永久連動（推薦）',self._agent_autolink)
        action(agent,'一鍵連動 / 修復配置',self._agent_connect)
        action(agent,'連動設定 / 自訂牌面文字',self._agent_settings)
        action(agent,'連動教學 / 複製配置',self._agent_guide)
        action(agent,'查看目前任務詳情',self._task_details)
        action(agent,'通知收件診斷 / 複製紀錄',self._agent_diagnostics)
        tests=agent.addMenu('測試通知')
        for status,label in task_notify.DEFAULTS.items():action(tests,label,partial(self._simulate_task,status))
        alarm=menu.addMenu('語音鬧鐘 / 定時提醒')
        action(alarm,'查看鬧鐘',self._alarm_list)
        action(alarm,'取消所有鬧鐘',self._alarm_cancel_all)
        action(alarm,'30 秒後測試提醒（收衣服）',self._alarm_test)
        alarm.addSeparator();alarm.addAction('說「阿西阿西…下午三點提醒我收衣服」').setEnabled(False)
        ip=menu.addMenu('角色 IP / 換班')
        for key,(name,_) in self._characters.entries.items():
            a=action(ip,name,partial(self._shift.request,key,self._characters));a.setCheckable(True);a.setChecked(key==self._shift.current)
        if len(self._characters.entries)==1:ip.addAction('其他 IP 尚未加入').setEnabled(False)
        settings=menu.addMenu('設定')
        action(settings,'本地 AI 對話 / 設定',self.open_ai_settings)
        asr=settings.addMenu('語音辨識精度')
        a=asr.addAction('高精度（更準，約多用 700MB 記憶體）');a.setCheckable(True)
        a.setChecked(self.cfg.get('local_ai',{}).get('asr_model','auto')!='int8')
        a.toggled.connect(self._toggle_asr_precision)
        action(asr,'目前使用哪個模型？',self._show_asr_status)
        action(settings,'語音喚醒狀態 / 麥克風檢查',self._show_local_wake_status)
        action(settings,'語音操作指令說明',self._show_voice_actions_help)
        a=action(settings,'聽音樂時搖擺 / 閉眼 / 音符',self._toggle_music_dance);a.setCheckable(True)
        a.setChecked(bool(self.cfg.get('music_dance',{}).get('enabled',True)))
        action(settings,'測試聽音樂動畫（12 秒）',self._test_music_dance)
        action(settings,'最近網路搜尋來源',self._show_web_sources)
        menu.addSeparator();version=menu.addAction(VERSION_LABEL);version.setEnabled(False)
        action(menu,'退出',self._quit_graceful);return menu

    def _quit_graceful(self):
        """用户主动退出：写停止标记，常驻看门狗据此不再拉起。"""
        try:
            with open(os.path.join(BASE_DIR, ".axi_stop"), "w", encoding="utf-8") as f:
                f.write(str(int(time.time())))
        except Exception:
            pass
        QApplication.quit()

    def zoom(self, factor):
        self.scale = max(0.3, min(3.0, self.scale * factor))
        self.show_pose(self.current)

    def set_autostart(self, checked):
        """开关开机自启：写入用户配置 + 同步系统自启项（Windows 注册表 / macOS LaunchAgent）。"""
        want=bool(checked)
        self.cfg.setdefault("autostart",{})["enabled"]=want
        save_config(self.cfg)
        ok,msg=autostart.sync(want)
        if self.tray is not None:
            text=('已開啟開機自動啟動' if want else '已關閉開機自動啟動')
            if not ok:text+='（失敗：%s）'%msg
            try:self.tray.showMessage(VERSION_LABEL,text,QSystemTrayIcon.Information,3000)
            except Exception:pass
            self.tray.setContextMenu(self._tray_menu())

    def set_idle_sign(self, checked):
        self.cfg.setdefault("sign",{})["auto_idle"]=bool(checked)
        save_config(self.cfg)
        if self.tray is not None:self.tray.setContextMenu(self._tray_menu())

    def toggle_follow(self, checked):
        self.auto_follow = checked
        if checked:
            self.monitor.start()
        else:
            self.monitor.stop()
            self.frame_data=None; self._typing_active=False; self._mouse_active=False
            self.tongue_until=0.; self.tongue_t=0.; self.current="idle"
            self.hand_pos={"left":None,"right":None}
            self.hand_press={"left":0.,"right":0.}
            self.finger_press={"left":[0.]*4,"right":[0.]*4}
            self._hand_channels={s:ha.HandChannel(s) for s in ("left","right")}

    # ---------- 托盘 ----------
    def _build_tray(self):
        self.tray = QSystemTrayIcon(self)
        self.tray.setToolTip(VERSION_LABEL)
        self.tray.setContextMenu(self._tray_menu())
        try:self.tray.activated.connect(self._on_tray_activated)
        except Exception:pass

    def _on_tray_activated(self,reason):
        """双击托盘图标唤回已隐藏的阿蜥。"""
        if reason==QSystemTrayIcon.DoubleClick:
            self._restore_from_tray()

    def _restore_from_tray(self):
        """从后台唤回：显示窗口并置于桌面。监听是否恢复由用户自行从菜单开启。"""
        try:
            self.show()
            self.raise_()
            self.activateWindow()
            if self.tray is not None:
                self.tray.setToolTip(VERSION_LABEL+" · 已唤回（語音監聽仍關閉，可從選單開啟）")
        except Exception:
            pass

    def _tray_menu(self):
        return self._common_menu()


def _diag_log(event, detail=""):
    """把退出/异常事件追加到诊断日志，供看门狗与人工排查。"""
    try:
        line = "[%s] %s pid=%s %s\n" % (
            time.strftime("%Y-%m-%d %H:%M:%S"), event, os.getpid(), detail)
        with open(os.path.join(BASE_DIR, "axi_exit_diag.log"), "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def _install_exit_diag():
    """注册退出与未捕获异常钩子：让每次进程消失都留下原因。"""
    def _on_exit():
        _diag_log("EXIT", "正常退出路径")
    atexit.register(_on_exit)

    def _excepthook(exc_type, exc, tb):
        msg = "".join(traceback.format_exception(exc_type, exc, tb)).replace("\n", " | ")
        _diag_log("UNCAUGHT_EXCEPTION", msg[:800])
        try:
            sys.__excepthook__(exc_type, exc, tb)
        except Exception:
            pass
    sys.excepthook = _excepthook


def main():
    _install_exit_diag()
    _diag_log("START", VERSION_LABEL)
    cfg = load_config()
    print(VERSION_LABEL+"\n运行目录："+BASE_DIR,flush=True)
    # 默认开机自启；只有用户在托盘菜单关掉才会关闭。失败不影响主程序运行。
    try:
        ok,msg=autostart.sync(bool(cfg.get('autostart',{}).get('enabled',True)))
        print('开机自启：%s（%s）'%('开启' if ok else '关闭',msg),flush=True)
    except Exception as exc:
        print('开机自启设置失败（不影响运行）：%s'%exc,flush=True)
    app = QApplication(sys.argv)
    app.setApplicationName(VERSION_LABEL)
    app.setApplicationVersion("2.6.17")
    app.setQuitOnLastWindowClosed(False)
    win = PetWindow(cfg)
    win.setWindowTitle(VERSION_LABEL)
    win.show()
    app.aboutToQuit.connect(win._shutdown_head_voice)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
