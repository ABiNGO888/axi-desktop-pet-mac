"""一次性测量所有部件的接合锚点，写入 assets/_anchors.json。

规则：
- 手掌：取顶部 12% 行 alpha 的中心 = 腕口中心（手臂应该对准这里）
- 身体：取最宽那一行，左右轮廓内缩 4% 作为肩点
- 尾根：身体最宽行往下 55% 处，右侧轮廓内缩 10%

之后 main.py 直接读这个文件，不再靠 config 里手填的归一数字去猜。
"""
import io
import json
import os

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "assets", "_anchors.json")


def alpha(path):
    return np.array(Image.open(os.path.join(ROOT, path)).convert("RGBA"))[:, :, 3]


def palm_anchor(path):
    a = alpha(path)
    H, W = a.shape
    band = a[: max(1, int(H * 0.12))]
    ys, xs = np.nonzero(band > 40)
    wrist_x = float(xs.mean() / W) if len(xs) else 0.5
    rows = np.nonzero(a.max(axis=1) > 40)[0]
    return {
        "wrist_x": round(wrist_x, 4),
        "top": round(float(rows[0]) / H, 4),
        "bottom": round(float(rows[-1]) / H, 4),
        "width": W,
        "height": H,
    }


def body_anchor(path):
    a = alpha(path)
    H, W = a.shape
    solid = a > 100
    widths = solid.sum(axis=1)
    band = np.arange(int(H * 0.30), int(H * 0.75))
    y = int(band[np.argmax(widths[band])])
    xs = np.nonzero(solid[y])[0]
    L, R = int(xs.min()), int(xs.max())
    inset = (R - L) * 0.04
    return {
        "widest_y": round(y / H, 4),
        "shoulder_left": round((L + inset) / W, 4),
        "shoulder_right": round((R - inset) / W, 4),
        "low_y": round((y + (H - y) * 0.55) / H, 4),
        "hip_right": round((R - (R - L) * 0.10) / W, 4),
        "L": L,
        "R": R,
        "W": W,
        "H": H,
    }


anchors = {
    "hands": {
        "left": palm_anchor("assets/props/palm_left.png"),
        "right": palm_anchor("assets/props/palm_right.png"),
    },
    "body": body_anchor("assets/body/body_headless.png"),
    "note": "自动测量，勿手改；改了素材图重跑 _measure_assets.py",
}

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with io.open(OUT, "w", encoding="utf-8") as f:
    f.write(json.dumps(anchors, ensure_ascii=False, indent=2))

print(json.dumps(anchors, ensure_ascii=False, indent=2))
