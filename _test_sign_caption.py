import json, ast
from pathlib import Path
from sign_animation import SignCycle,sign_caption
cfg=json.loads(Path('config.json').read_text());sc=cfg['sign'];c=SignCycle(sc['rise_seconds'],sc['hold_seconds'],sc['fall_seconds']);c.trigger(0.)
assert sign_caption(c.sample(0.)[0],sc)==''
assert sign_caption(c.sample(sc['rise_seconds']+.01)[0],sc)=='无聊可以扫码\n玩玩我的小游戏'
assert sign_caption(c.sample(sc['rise_seconds']+6.99)[0],sc)==sc['caption']
assert sign_caption(c.sample(sc['rise_seconds']+7.01)[0],sc)==''
assert sign_caption(c.sample(100.)[0],sc)==''
assert sign_caption('hold',{'caption':''})==''
src=Path('main.py').read_text();tree=ast.parse(src);methods={f.name:ast.get_source_segment(src,f) for f in ast.walk(tree) if isinstance(f,ast.FunctionDef)}
assert 'sr.sign_caption' in methods['_sync_chat_caption'] and 'fixed_lines=True' in methods['_sync_chat_caption']
assert 'self._trigger_sign_test()' in methods['_tick_idle_actions'] and 'self._trigger_sign_test()' in methods['mousePressEvent']
print('PASS: local sign caption, entire seven-second hold, no caption during rise/fall, common trigger path')

assert sign_caption("hold", {"caption":"无聊可以扫码/玩玩我的小游戏"})=="无聊可以扫码\n玩玩我的小游戏"
