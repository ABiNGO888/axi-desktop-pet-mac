"""把手部素材进一步拆成「手掌 + 各手指」，让手指能独立弯（键盘打字逐指）。

输出：
  assets/props/palm_{side}.png          掌部（含指根）
  assets/props/finger_{side}_{i}.png    单指指尖
  assets/props/hand_joints.json         每指的贴图偏移与旋转轴
"""
import io
import json
import os

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(ROOT, "assets", "props")
meta = json.load(io.open(os.path.join(P, "arm_sprite.json"), encoding="utf-8"))
joints = {}

PAD = 4

for side in ("left", "right"):
    im = Image.open(os.path.join(P, f"hand_sprite_{side}.png")).convert("RGBA")
    W, H = im.size
    cut = int(H * 0.68)
    a = np.array(im)[:, :, 3]

    def segs_at(r):
        row = a[r] > 60
        out, s = [], None
        for i, v in enumerate(row):
            if v and s is None:
                s = i
            elif not v and s is not None:
                out.append((s, i - 1))
                s = None
        if s is not None:
            out.append((s, W - 1))
        return [g for g in out if g[1] - g[0] > 8]

    cut = None
    for r in range(int(H * 0.55), int(H * 0.92)):
        if len(segs_at(r)) >= 3:
            cut = r
            break
    if cut is None:
        cut = int(H * 0.75)
        print(side, "warning: no 3-segment row, fallback", cut)
    segs = segs_at(cut)[:3]

    palm = im.crop((0, 0, W, max(PAD, cut - PAD)))
    # 掌部「底边」渐隐：这一刀正好横切手指，会留一条黑描边，按压时露在腕口像撕裂
    pa = np.array(palm).astype(np.float32)
    botr = np.clip((palm.height - np.arange(palm.height, dtype=np.float32)) / 8.0, 0.0, 1.0)[:, None]
    pa[:, :, 3] *= botr
    palm = Image.fromarray(pa.astype(np.uint8))
    palm.save(os.path.join(P, f"palm_{side}.png"))

    fingers = []
    for i, (x0, x1) in enumerate(segs):
        box = (max(0, x0 - PAD), cut - PAD, min(W, x1 + 1 + PAD), H)
        fr = im.crop(box)
        fa = np.array(fr).astype(np.float32)
        fr_ramp = np.clip(np.arange(fr.height, dtype=np.float32) / 4.0, 0.0, 1.0)[:, None]
        fa[:, :, 3] *= fr_ramp
        fr = Image.fromarray(fa.astype(np.uint8))
        fn = f"finger_{side}_{i}.png"
        fr.save(os.path.join(P, fn))
        fingers.append({
            "file": f"assets/props/{fn}",
            "x": box[0],
            "y": box[1],
            "w": fr.width,
            "h": fr.height,
            "amp": [1.0, 0.72, 0.86][i] if i < 3 else 0.8,
        })
    joints[side] = {
        "palm": f"assets/props/palm_{side}.png",
        "palm_w": palm.width,
        "palm_h": palm.height,
        "fingers": fingers,
    }
    print(side, "palm", palm.size, "fingers", [(f["x"], f["y"], f["w"], f["h"]) for f in fingers])

json.dump(joints, io.open(os.path.join(P, "hand_joints.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print("done")
