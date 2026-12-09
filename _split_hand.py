"""把手臂素材拆成「上臂段」+「手部」两个图层，供关节动画使用。"""
import io
import json
import os

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(ROOT, "assets", "props")
meta = json.load(io.open(os.path.join(P, "arm_sprite.json"), encoding="utf-8"))

for side in ("left", "right"):
    f = os.path.join(P, f"arm_sprite_{side}.png")
    im = Image.open(f).convert("RGBA")
    a = np.array(im)[:, :, 3]
    H, W = a.shape
    w = (a > 60).sum(axis=1)
    arm_w = int(np.median(w[: int(H * 0.5)]))
    idx = np.nonzero(w > arm_w * 1.35)[0]
    cut = int(idx[0])
    # 手部：从 cut 到末尾（往上多留 4px 做重叠，避免接缝）
    hand = im.crop((0, max(0, cut - 4), W, H))
    hand.save(os.path.join(P, f"hand_sprite_{side}.png"))
    # 上臂：0 到 cut+6
    upper = im.crop((0, 0, W, min(H, cut + 6)))
    # 顶端只做 10px 短羽化（保留素材自带的圆肩），内侧 20px 渐隐吃掉描边，手臂才像「长在身上」
    ua = np.array(upper).astype(np.float32)
    fade = 3
    ramp = np.clip(np.arange(upper.height, dtype=np.float32) / fade, 0.0, 1.0)[:, None]
    ua[:, :, 3] *= ramp
    # 底边 14px 渐隐：切面正好横过手掌，会留一条描边横线，按压时被看见
    bot = np.clip((upper.height - np.arange(upper.height, dtype=np.float32)) / 14.0, 0.0, 1.0)[:, None]
    ua[:, :, 3] *= bot
    aw = ua[:, :, 3].copy()
    H2, W2 = aw.shape
    inner = 10
    for y in range(H2):
        cols = np.nonzero(aw[y] > 20)[0]
        if not len(cols):
            continue
        if side == "left":          # 左边那块的内侧在右
            edge = cols[-1]
            x0 = max(0, edge - inner)
            ua[y, x0:edge + 1, 3] *= np.linspace(0.0, 1.0, edge - x0 + 1)
        else:                        # 右边那块的内侧在左
            edge = cols[0]
            x1 = min(W2, edge + inner + 1)
            ua[y, edge:x1, 3] *= np.linspace(1.0, 0.0, x1 - edge)
    upper = Image.fromarray(ua.astype(np.uint8))
    upper.save(os.path.join(P, f"arm_upper_{side}.png"))

    ha = np.array(hand)[:, :, 3]
    top = ha[: max(1, int(ha.shape[0] * 0.15))]
    _, tx = np.nonzero(top > 60)
    m = meta[side]
    m.update({
        "upper_file": f"assets/props/arm_upper_{side}.png",
        "upper_w": upper.width,
        "upper_h": upper.height,
        "hand_file": f"assets/props/hand_sprite_{side}.png",
        "hand_w": hand.width,
        "hand_h": hand.height,
        "hand_top_x": round(float(tx.mean() / hand.width), 4),
        "hand_cut": cut,
    })
    print(side, "cut", cut, "upper", upper.size, "hand", hand.size)

json.dump(meta, io.open(os.path.join(P, "arm_sprite.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print("done")
