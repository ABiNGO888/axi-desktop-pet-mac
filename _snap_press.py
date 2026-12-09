"""离线渲染手部按压三档，绕开定时器（整窗 render）。"""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import main as M

cfg = M.load_config()
cfg["auto_follow"] = False
cfg["debug"] = False
app = QApplication(sys.argv)
w = M.PetWindow(cfg)
w.current = "type"
w.eye_mode = "normal"
for name in ("fx_timer", "poll_timer"):
    t = getattr(w, name, None)
    if t is not None:
        t.stop()

tiles = []
for lp in (0.0, 0.5, 1.0):
    w.hand_press = {"left": lp, "right": 0.0}
    img = QImage(w.width(), w.height(), QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    w.render(p, w.rect().topLeft())
    p.end()
    img.save("q_press_tmp.png")
    a = Image.open("q_press_tmp.png").convert("RGBA")
    bg = Image.new("RGBA", a.size, (255, 140, 0, 255))
    bg.alpha_composite(a)
    tiles.append(bg.convert("RGB").crop((40, 250, 195, 350)).resize((465, 300), Image.LANCZOS))

out = Image.new("RGB", (465 * 3 + 20, 300), (255, 140, 0))
for i, t in enumerate(tiles):
    out.paste(t, (i * (465 + 10), 0))
out.save("q_press.png")
os.remove("q_press_tmp.png")
print("saved")
