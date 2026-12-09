"""Check the actual default render gate independently of Qt."""
import ast,json
from pathlib import Path
from types import SimpleNamespace as NS
src=ast.parse(Path('main.py').read_text())
cls=next(x for x in src.body if isinstance(x,ast.ClassDef) and x.name=='PetWindow')
funcs=[x for x in cls.body if isinstance(x,ast.FunctionDef) and x.name in ('_curious_amount','_idle_tip_visible')]
ns={};exec(compile(ast.Module(body=funcs,type_ignores=[]),'main.py','exec'),ns)
class Pet:
    _curious_amount=ns['_curious_amount'];_idle_tip_visible=ns['_idle_tip_visible']
    def _chat_focus(self):return False
    def _tongue_visible(self):return False
p=Pet();p.current='idle';p.idle_action='rest';p.sign_state='hidden';p.drag_pos=p._head_press=None;p.settings={};p._speech_mouth=NS(opening=0.);p._rest_arm_weight=1.;p._curious_weight=.8;p._idle_tongue_pm=NS(isNull=lambda:False)
assert json.loads(Path('config.json').read_text())['idle_actions']['prefer_folded_hands']
assert p._curious_amount()==1. and not p._idle_tip_visible()
p.current='type';assert p._curious_amount()==0.;p.current='mouse';assert p._curious_amount()==0.;p.current='idle'
p.sign_state='hold';assert p._curious_amount()==0.;p.sign_state='hidden'
p.idle_action='curious';assert p._curious_amount()==.8 and p._idle_tip_visible()
p.idle_action='sleep';assert p._curious_amount()==0.
print('PASS default folded-hands rest, typing/mouse/sign exclusion, separate curious tongue, sleep fallback')
