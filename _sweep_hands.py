"""手掌尺寸扫描：一次渲染多个候选，拼成对比图，直接选一个，不用反复重启试。"""
import copy
import sys

from PIL import Image
from PySide6.QtWidgets import QApplication

import main as M

BASE = M.load_config()
app = QApplication(sys.argv)

CANDS = [0.080, 0.095, 0.110, 0.125]
shots = []

for hh in CANDS:
    cfg = copy.deepcopy(BASE)
    cfg["hands"]["height"] = hh
    cfg["hands"]["base"] = {"left": {"x": 0.318, "y": 0.940 - hh},
                            "right": {"x": 0.682, "y": 0.940 - hh}}
    w = M.PetWindow(cfg)
    w.show()
    app.processEvents()
    w.current = "mouse"
    w.tongue_t = 1.0
    w.mouse_prop_pos = {"x": cfg["props"]["mouse"]["x"], "y": cfg["props"]["mouse"]["y"]}
    for _ in range(3):
        w.repaint()
    w.grab().save("_sw_tmp.png")
    im = Image.open("_sw_tmp.png").convert("RGBA")
    flat = Image.new("RGBA", im.size, (255, 140, 0, 255))
    flat.alpha_composite(im)
    shots.append((hh, flat.convert("RGB").crop((30, 200, 205, 345))))
    w.close()

cw, ch = shots[0][1].size
sheet = Image.new("RGB", (cw * len(shots), ch + 24), (255, 255, 255))
from PIL import ImageDraw
d = ImageDraw.Draw(sheet)
for i, (hh, im) in enumerate(shots):
    sheet.paste(im, (i * cw, 24))
    d.text((i * cw + 6, 6), f"height={hh}", fill=(0, 0, 0))
sheet = sheet.resize((sheet.width * 3, sheet.height * 3), Image.LANCZOS)
sheet.save("q_sweep_hands.png")
print("saved q_sweep_hands.png", CANDS)
