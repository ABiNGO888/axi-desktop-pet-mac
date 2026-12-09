"""打印身体/手臂/手的实际几何，用于对齐计算。"""
import sys
import main as M
from PySide6.QtWidgets import QApplication

cfg = M.load_config()
cfg["auto_follow"] = False
cfg["debug"] = False
app = QApplication(sys.argv)
w = M.PetWindow(cfg)
w.show()
app.processEvents()

print("window", w.width(), w.height())
print("body_h", w.body_h, "person_scale", w.person_scale)
print("body_pm", w.body_pm.width(), w.body_pm.height())
print("shown body h", w.body_h * w.person_scale)
print("body bottom in win", w.height())

ac = cfg["arms"]
bh = w.body_h
for s in ("left", "right"):
    sh = ac["shoulder"][s]
    print(s, "shoulder cfg", sh, "=> raw px", round(sh["x"] * w.width(), 1), round(sh["y"] * bh, 1))
hc = cfg["hands"]
for s in ("left", "right"):
    hp = hc["base"][s]
    print(s, "hand cfg", hp, "=> px", round(hp["x"] * w.width(), 1), round(hp["y"] * w.height(), 1))
print("keyboard", cfg["props"]["keyboard"]["x"], cfg["props"]["keyboard"]["y"],
      cfg["props"]["keyboard"]["scale_w"], cfg["props"]["keyboard"]["scale_h"])
