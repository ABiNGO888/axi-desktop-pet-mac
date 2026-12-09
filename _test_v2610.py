import ast, unittest, time, math, random, types
from pathlib import Path
import numpy as np
import hand_animation as ha, animation_rig as rig, agent_guide as g

class Tests(unittest.TestCase):
    def test_guide(self):
        for a in g.AGENTS:
            self.assertIn(g.configuration(a),g.assistance_prompt(a))
            self.assertIn(g.routine_prompt(a),g.assistance_prompt(a))
            self.assertIn(g.test_prompt(a),g.assistance_prompt(a))
            self.assertIn('儲存',g.persistence_instructions(a))
    def test_hand_state(self):
        tree=ast.parse(Path('main.py').read_text()); node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='_update_hand_targets')
        ns=dict(time=time,math=math,random=random,np=np,ha=ha,rig=rig);exec(compile(ast.Module(body=[node],type_ignores=[]),'main.py','exec'),ns)
        pet=types.SimpleNamespace(arm_cfg={},cfg={},props_cfg={},scale=1.,_hand_clock=time.monotonic(),arm_sprite_info={},finger_press={s:[0.]*4 for s in ('left','right')},hand_pos={s:None for s in ('left','right')},hand_target={},hand_press={},dozing=False,_content_width=lambda:100,height=lambda:100,_arm_body_anchor=lambda side,kind:(40,45) if kind=='rest_uv' else (40,20),_key_pos=lambda code:{'x':.5,'y':.9})
        old=ha.contact_wrist;ha.contact_wrist=lambda *args:(50,90)
        try:
            f=ns['_update_hand_targets'];now=time.time();f(pet,'type',{'keys':['KeyA']},now)
            side=ha.hand_for('KeyA',{});self.assertEqual(pet.hand_pos[side],{'x':.5,'y':.9})
            pet._hand_channels[side].queue=['KeyA'];f(pet,'idle',{},now+.7)
            self.assertEqual(pet.hand_pos[side],pet.hand_target[side]);self.assertIsNone(pet._hand_channels[side].code);self.assertFalse(pet._hand_channels[side].queue);self.assertEqual(pet.hand_press[side],0.)
        finally:ha.contact_wrist=old
    def test_folded_pose_no_fade(self):
        self.assertIn('self._rest_arm_weight=target',Path('main.py').read_text())
if __name__=='__main__':unittest.main(verbosity=2)
