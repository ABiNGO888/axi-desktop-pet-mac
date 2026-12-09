"""对齐校验：渲染一帧，把「手臂末端」和「手掌腕口」标出来，直接读逻辑腕点误差（不等于实际贴图接缝）。

以后改手臂/手只跑这一个脚本，坐标误差应为 0；仍需配合按压截图检查实际腕口。
"""
import sys
import time

import numpy as np
from PIL import Image
from PySide6.QtWidgets import QApplication

import main as M

cfg = M.load_config()
cfg["auto_follow"] = False
cfg["debug"] = False
app = QApplication(sys.argv)
w = M.PetWindow(cfg)
w.show()
app.processEvents()

w.current = "mouse"
w.tongue_t = 1.0
w.mouse_prop_pos = {"x": cfg["props"]["mouse"]["x"], "y": cfg["props"]["mouse"]["y"]}
for _ in range(3):
    w.repaint()

w.grab().save("q_align_base.png")
base = Image.open("q_align_base.png").convert("RGBA")
flat = Image.new("RGBA", base.size, (255, 140, 0, 255))
flat.alpha_composite(base)
flat = flat.convert("RGB")

hand = getattr(w, "_hand_draw", {})
arm = getattr(w, "_arm_end", {})

print("--- 接合误差（像素）---")
for side in ("left", "right"):
    hd = hand.get(side)
    ae = arm.get(side)
    if not hd or not ae:
        print(side, "缺失", bool(hd), bool(ae))
        continue
    dx = ae[0] - hd[0]
    dy = ae[1] - (hd[1])
    print(f"{side:5s} arm_end=({ae[0]:.1f},{ae[1]:.1f})  wrist=({hd[0]:.1f},{hd[1]:.1f})  "
          f"dx={dx:+.1f}px dy={dy:+.1f}px  |err|={abs(dx) + abs(dy):.1f}px")

# 叠加标记：绿十字=手掌腕口，红叉=手臂末端，黄线=两者连线
px = flat.load()
for side in ("left", "right"):
    hd = hand.get(side)
    ae = arm.get(side)
    if not hd or not ae:
        continue
    wx, wy = int(round(hd[0])), int(round(hd[1]))
    ax, ay = int(round(ae[0])), int(round(ae[1]))
    for d in range(-6, 7):
        for (x, y) in ((wx + d, wy), (wx, wy + d)):
            if 0 <= x < flat.width and 0 <= y < flat.height:
                px[x, y] = (0, 255, 0)
    for d in range(-5, 6):
        for (x, y) in ((ax + d, ay + d), (ax + d, ay - d)):
            if 0 <= x < flat.width and 0 <= y < flat.height:
                px[x, y] = (255, 0, 0)
    n = max(abs(wx - ax), abs(wy - ay))
    for i in range(n + 1):
        x = int(round(ax + (wx - ax) * i / max(1, n)))
        y = int(round(ay + (wy - ay) * i / max(1, n)))
        if 0 <= x < flat.width and 0 <= y < flat.height:
            px[x, y] = (255, 255, 0)

flat.resize((flat.width * 2, flat.height * 2), Image.LANCZOS).save("q_align.png")
print("saved q_align.png")
