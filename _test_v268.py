"""Agent queue, stdio protocol, board geometry, menu policy and optional real Qt render."""
import ast,json,subprocess,sys,tempfile,unittest,shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import task_notify as t, sign_text as st, sign_animation as sr, agent_mcp as m
ROOT=Path(__file__).resolve().parent
M=json.loads((ROOT/'assets/props/claw_sign/manifest.json').read_text())
METHODS={n.name:n for n in next(n for n in ast.parse((ROOT/'main.py').read_text()).body if isinstance(n,ast.ClassDef) and n.name=='PetWindow').body if isinstance(n,ast.FunctionDef)}
class Tests(unittest.TestCase):
    def test_queue_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp);t.publish(r,status='failed',source='WorkBuddy',text='超長文字'*50);t.publish(r,status='needs_confirmation',source='Codex');t.publish(r,status='completed')
            paths=t.pending(r);self.assertEqual(len(paths),3);e=t.read(paths[0]);self.assertEqual(e['status'],'failed');self.assertEqual(len(e['text']),120);self.assertFalse(t.accepted(e,{'sources':{'workbuddy':False}}));self.assertTrue(t.accepted(e,{}));self.assertEqual(t.board_text(t.read(paths[1]),{'labels':{'needs_confirmation':'請確認'}}),'請確認')
            t.acknowledge(paths[:1]);self.assertEqual(t.pending(r),paths[1:]);(r/'bad.done').write_text('oops');self.assertEqual(t.pending(r),paths[1:]);(r/'old.done').write_text('completed\n');self.assertEqual(len(t.pending(r)),3)
            with self.assertRaises(ValueError):t.publish(r,status='unknown')
    def test_mcp_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp)
            for n in ['agent_mcp.py','task_notify.py']:shutil.copy(ROOT/n,r/n)
            reqs=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25'}},{'jsonrpc':'2.0','method':'notifications/initialized'},{'jsonrpc':'2.0','id':2,'method':'tools/list'},{'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'axi_notify','arguments':{'status':'completed','source':'WorkBuddy','text':'報告完成！'}}},{'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'axi_notify','arguments':{'status':'unknown'}}}]
            proc=subprocess.run([sys.executable,str(r/'agent_mcp.py')],input='\n'.join(json.dumps(x,ensure_ascii=False) for x in reqs)+'\n',encoding='utf-8',capture_output=True,check=True);out=[json.loads(x) for x in proc.stdout.splitlines()];self.assertEqual([x['id'] for x in out],[1,2,3,4]);self.assertEqual(out[1]['result']['tools'][0]['name'],'axi_notify');self.assertFalse(out[2]['result']['isError']);self.assertTrue(out[3]['result']['isError']);self.assertEqual(t.read(t.pending(r/'task_notifications')[0])['text'],'報告完成！')
    def test_board_fit_and_geometry(self):
        samples=['完成！','報告已完成，請檢查結果！','A'*120,'很長的中文任務文字'*15,'\n'.join(['文字']*60),'ABC 混合中文 123 😀']
        for i in range(len(M['frames'])):
            face,safe,rad=st.rectangles(M,i);x,y,w,h=safe;fx,fy,fw,fh=face
            self.assertGreater(x,fx);self.assertGreater(y,fy);self.assertLess(x+w,fx+fw);self.assertLess(y+h,fy+fh)
            # deterministic synthetic metrics; real platform font measurements optional below
            for text in samples:
                def metrics(size):return lambda s:len(s)*size, size*1.3
                size,lines,lh=st.fit(text,w-6,h-6,metrics);self.assertLessEqual(len(lines)*lh,h-6)
                # V2.6.16: a single indivisible Latin word stays whole and is drawn
                # horizontally scaled instead of being broken or clipped mid-word.
                for line in lines:
                    if metrics(size)[0](line)>w-6:
                        self.assertEqual(len([k for k in st._tokens(line) if not k.isspace()]),1)
                        self.assertLess(st.horizontal_scale(line,w-6,metrics(size)[0]),1.0)
    def test_real_qt_render(self):
        try:
            import os;os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
            from PySide6.QtWidgets import QApplication
            from PySide6.QtGui import QPixmap
        except ImportError:self.skipTest('PySide6 not installed; actual Qt render not tested')
        app=QApplication.instance() or QApplication([])
        for i in (0,5,18,36):
            src=QPixmap(str(ROOT/'assets/props/claw_sign'/M['frames'][i]));dst=st.render(src,M,i,'測試中文 ABC '+('長文字'*30));self.assertEqual(src.size(),dst.size());a=src.toImage();b=dst.toImage();
            for x,y in [(0,0),(100,100),(600,200),(500,450)]:self.assertEqual(a.pixelColor(x,y).alpha(),b.pixelColor(x,y).alpha())
    def test_menu_and_core(self):
        menu=ast.unparse(METHODS['_common_menu']);self.assertNotIn('姿态',menu);self.assertIn('放大（Ctrl＋滾輪向上）',menu);self.assertIn('縮小（Ctrl＋滾輪向下）',menu);self.assertIn('self._resize_display',ast.unparse(METHODS['wheelEvent']));self.assertNotIn('按键字符',menu);self.assertNotIn('置顶',menu);self.assertIn('自訂牌面文字',menu);self.assertIn('self._common_menu()',ast.unparse(METHODS['_tray_menu']));self.assertIn('show_bub = True',ast.unparse(METHODS['_tick']));self.assertNotIn('self._quiet_pose',ast.unparse(METHODS['_tick']));self.assertNotIn('sign_state',ast.unparse(METHODS['_poll_state']))
    def test_gui_queue_ack_and_timeout(self):
        clock=[100.];ns={'time':SimpleNamespace(monotonic=lambda:clock[0]),'task_notify':t};names=['_tick_sign','_ack_task','_interrupt_sign_for_voice'];exec(compile(ast.Module(body=[METHODS[n] for n in names],type_ignores=[]),'main.py','exec'),ns)
        class Pet:pass
        for n in names:setattr(Pet,n,ns[n])
        p=Pet();p._sign_texture=True;p._sign_cycle=sr.SignCycle();p._task_active=False;p._task_poll_at=0;p._queued_wake=False;p._chat_focus=lambda:False;p.cfg={'agent_notifications':{'voice':False,'hold_seconds':0}};p._task_spoken=set();p._wake_gate=SimpleNamespace(reset=lambda:None);p.update=lambda:None
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp);t.publish(r,status='completed',text='第一張');t.publish(r,status='failed',text='第二張');paths=t.pending(r)
            with patch.object(t,'pending',side_effect=lambda:sorted(r.glob('*.done'))):
                p._tick_sign(100);self.assertEqual(p._task_text,'第一張');self.assertEqual(p._task_paths,paths[:1]);p._interrupt_sign_for_voice();self.assertTrue(paths[0].exists());clock[0]=101;p._tick_sign(101);self.assertEqual(p._task_text,'第一張');clock[0]=102;p._tick_sign(102);p._ack_task();self.assertFalse(paths[0].exists());self.assertTrue(paths[1].exists());clock[0]=104;p._tick_sign(104);self.assertEqual(p._task_text,'第二張');p.cfg['agent_notifications']['hold_seconds']=10;clock[0]=105;p._tick_sign(105);clock[0]=115;p._tick_sign(115);self.assertFalse(paths[1].exists())
if __name__=='__main__':unittest.main(verbosity=2)
