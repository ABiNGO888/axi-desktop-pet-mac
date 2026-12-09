"""「双手素材.png」本身已带透明通道，直接按 alpha 切左右两块，导出独立 PNG 并记录锚点。"""
import io
import argparse
import json
import os

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
parser = argparse.ArgumentParser(description="从画师双手透明源图切分左右手臂")
parser.add_argument("source", help="双手素材.png 的实际路径（只读）")
SRC = parser.parse_args().source
OUT_DIR = os.path.join(ROOT, "assets", "props")
os.makedirs(OUT_DIR, exist_ok=True)

im = Image.open(SRC).convert("RGBA")
al = np.array(im)[:, :, 3]
cols = np.nonzero(al.max(axis=0) > 40)[0]
blocks = []
s = prev = cols[0]
for c in cols[1:]:
    if c - prev > 20:
        blocks.append((int(s), int(prev)))
        s = c
    prev = c
blocks.append((int(s), int(prev)))

info = {}
for side, (x0, x1) in zip(("left", "right"), blocks):
    sub = im.crop((x0, 0, x1 + 1, im.height))
    sa = np.array(sub)[:, :, 3]
    rows = np.nonzero(sa.max(axis=1) > 40)[0]
    sub = sub.crop((0, int(rows[0]), sub.width, int(rows[-1]) + 1))

    # 肩端圆头：原素材顶部是 alpha 40~235 的淡边（阴影），二值化拉实，保住圆头形状而不是一刀切平
    arr = np.array(sub).astype(np.float32)
    al = arr[:, :, 3]
    arr[:, :, 3] = np.clip((al - 40.0) / 55.0, 0.0, 1.0) * 255.0

    # 淡边像素的 RGB 是和白底混出来的浅色，拉实后会留一圈白边 —— 用「非白」像素的均值填掉
    rgb = arr[:, :, :3]
    whiteish = (rgb.min(axis=2) > 185) & (rgb.max(axis=2) - rgb.min(axis=2) < 45)
    keep = (al > 235) & (~whiteish)
    if keep.any():
        mean_rgb = rgb[keep].mean(axis=0)
        rgb[whiteish] = mean_rgb
    arr[:, :, :3] = rgb

    sub = Image.fromarray(arr.astype(np.uint8))
    sub.save(os.path.join(OUT_DIR, f"arm_sprite_{side}.png"))
    sa = np.array(sub)[:, :, 3]
    h = sa.shape[0]

    def band_center(y0, y1):
        band = sa[int(h * y0): max(int(h * y0) + 1, int(h * y1))]
        _, bx = np.nonzero(band > 40)
        return float(bx.mean() / sub.width) if len(bx) else 0.5

    fn = f"arm_sprite_{side}.png"
    info[side] = {
        "file": f"assets/props/{fn}",
        "w": sub.width,
        "h": sub.height,
        "top_x": round(band_center(0.0, 0.05), 4),
        "mid_x": round(band_center(0.45, 0.55), 4),
        "bottom_x": round(band_center(0.90, 1.0), 4),
        "top_w": int((sa[: max(1, int(h * 0.05))].max(axis=0) > 40).sum()),
        "bottom_w": int((sa[-max(1, int(h * 0.10)):].max(axis=0) > 40).sum()),
    }
    print(side, info[side])

with io.open(os.path.join(OUT_DIR, "arm_sprite.json"), "w", encoding="utf-8") as f:
    f.write(json.dumps(info, ensure_ascii=False, indent=2))
print("done")
