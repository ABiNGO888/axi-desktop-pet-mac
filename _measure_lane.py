"""测出「身体外轮廓」与「肚皮」之间的绿色通道（用实际绘制的 headless_pm）。"""
import os
import sys

import numpy as np
from PySide6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import main as M

cfg = M.load_config()
cfg["auto_follow"] = False
cfg["debug"] = False
app = QApplication(sys.argv)
w = M.PetWindow(cfg)

pm = w.headless_pm if w.headless_pm is not None else w.body_pm
from PIL import Image as PILImage

img = pm.toImage()
img.save("tmp_body.png")
_arr = np.array(PILImage.open("tmp_body.png").convert("RGBA"))
os.remove("tmp_body.png")
H, W = _arr.shape[0], _arr.shape[1]

a = _arr.astype(int)
alpha, r, g, b = a[:, :, 3], a[:, :, 0], a[:, :, 1], a[:, :, 2]
solid = alpha > 120
belly = solid & (r > 195) & (g > 175) & (b < 165) & (r - b > 50)

ps = float(cfg.get("person_scale", 0.6))
bw, bh = w.width(), w.height()
disp_w, disp_h = W * ps, H * ps
off_x = (bw - disp_w) * 0.5
off_bottom = bh            # 身体底贴窗口底

print(f"pm={W}x{H} ps={ps} off_x={off_x:.1f} disp={disp_w:.1f}x{disp_h:.1f}")


def wx(px):
    return (off_x + px * ps) / bw


def wy(py):
    return ((off_bottom - disp_h) + py * ps) / bh


print("row%  win_y%   green lane (window x%) : left[L..R]  right[L..R]   lane_px")
for fr in (0.30, 0.38, 0.46, 0.54, 0.62, 0.70, 0.76, 0.82):
    y = int(H * fr)
    s = np.nonzero(solid[y])[0]
    bl = np.nonzero(belly[y])[0]
    if not len(s):
        continue
    sL, sR = s[0], s[-1]
    if len(bl) > 20:
        bL, bR = bl[0], bl[-1]
        lw = (bL - sL) * ps
        rw = (sR - bR) * ps
        print(f"{fr:.2f}  {wy(y):.3f}   L[{wx(sL):.3f}..{wx(bL):.3f}]  R[{wx(bR):.3f}..{wx(sR):.3f}]  "
              f"lane {lw:.1f}px / {rw:.1f}px")
    else:
        print(f"{fr:.2f}  {wy(y):.3f}   solid[{wx(sL):.3f}..{wx(sR):.3f}]  belly none")
