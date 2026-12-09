"""离线渲染打字态：检查键盘朝向（flip_v）与双手落点。"""
import sys
from PIL import Image
import main as M
from PySide6.QtWidgets import QApplication

cfg = M.load_config()
cfg["auto_follow"] = False
cfg["debug"] = False
app = QApplication(sys.argv)
w = M.PetWindow(cfg)
w.show()
app.processEvents()
w.current = "type"
w.eye_mode = "normal"

# 模拟按 A（左手）和 L（右手），看手落在键区哪里
for code in ("KeyA", "KeyL"):
    kp = w._key_pos(code)
    print("key", code, "->", {k: round(v, 3) for k, v in kp.items()} if kp else None)

import time
now = time.time()
fb = {"pulses": [{"code": "KeyA", "atMs": now * 1000}, {"code": "KeyL", "atMs": now * 1000}],
      "keys": set(), "buttons": 0}
w.frame_data = fb
for _ in range(40):
    w._update_hand_targets("type", fb, time.time())
    w.repaint()

# 造几个字母方块（模拟按 A/S/D/L），验证是否贴在键盘上淡出
w.tiles = []
for i, (ch, code) in enumerate(zip("ASDLW", ("KeyA", "KeyS", "KeyD", "KeyL", "KeyW"))):
    w._spawn_tile(ch, i, now * 1000, code)
for t, age in zip(w.tiles, (0.05, 0.18, 0.32, 0.5, 0.7)):
    t["age"] = age
for _ in range(2):
    w.repaint()

w.grab().save("q_type_kb.png")
im = Image.open("q_type_kb.png").convert("RGBA")
ww, hh = im.size
c = Image.new("RGBA", (ww, hh), (255, 140, 0, 255))
c.alpha_composite(im)
c.convert("RGB").resize((ww * 3, hh * 3), Image.LANCZOS).save("q_type_kb.png")
print("ok")
