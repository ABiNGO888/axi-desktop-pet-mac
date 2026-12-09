import json,shutil,subprocess,sys,tempfile,unittest,shlex
from pathlib import Path
import agent_guide as g,task_notify as t,agent_hook as h,sign_text as st
BASE=Path(__file__).resolve().parent
class Tests(unittest.TestCase):
    def test_named_board_and_voice(self):
        for status,label in t.DEFAULTS.items():
            e={'source':'WorkBuddy','status':status,'title':'整理11月銷售報告','text':'搞定啦！'}
            self.assertIn(label,t.board_text(e,{}).replace('\n',''));self.assertIn(e['title'],t.board_text(e,{}));self.assertIn(e['title'],t.speech_text(e,{}));self.assertIn(e['title'],t.speech_text(e,{},'en'))
            e['title']='長任務名稱'*40;txt=t.board_text(e,{})
            self.assertLessEqual(len(txt),120);self.assertIn('…',txt)
        self.assertFalse(t.accepted({'source':'WorkBody','status':'completed'},{'sources':{'workbuddy':False}}))
    def test_moved_installation_and_receipts(self):
        with tempfile.TemporaryDirectory(prefix='阿蜥 新位置 ') as tmp:
            root=Path(tmp).resolve()
            for n in ('task_notify.py','agent_mcp.py','agent_hook.py','agent_guide.py'):shutil.copy(BASE/n,root/n)
            cfg=json.loads(g.configuration('workbuddy',sys.executable,root))['mcpServers']['axi']
            req={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'axi_notify','arguments':{'status':'completed','source':'WorkBuddy','title':'完成測試報告'}}}
            p=subprocess.run([cfg['command'],*cfg['args']],input=json.dumps(req)+'\n',encoding='utf-8',capture_output=True,check=True,cwd=tempfile.gettempdir());r=json.loads(p.stdout)['result'];self.assertFalse(r['isError']);mail=root/'task_notifications';self.assertIn(str(mail),r['content'][0]['text']);self.assertIn('完成測試報告',r['content'][0]['text']);self.assertIn('not observed',r['content'][0]['text'])
            path=t.pending(mail)[0];event=t.read(path);self.assertIn('完成測試報告',t.board_text(event,{}));self.assertIn('最近收件',t.diagnostics({},mail));self.assertIn('完成測試報告',t.diagnostics({},mail));t.receipt(mail,'displayed',event);t.acknowledge([path]);self.assertFalse(t.pending(mail));self.assertIn(event['id'],t.diagnostics({},mail));self.assertTrue((mail/'last_displayed.json').exists());self.assertTrue((mail/'last_acknowledged.json').exists())
            cmd=json.loads(g.hook_configuration(sys.executable,root))['hooks']['TaskCompleted'][0]['hooks'][0]['command'];subprocess.run(shlex.split(cmd),input=json.dumps({'hook_event_name':'TaskCompleted','task_subject':'測試報告整理'}),encoding='utf-8',check=True);self.assertEqual(t.read(t.pending(mail)[0])['title'],'測試報告整理')
    def test_desktop_heartbeat(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.assertFalse(t.desktop_active(a));t.heartbeat(a)
            self.assertTrue(t.desktop_active(a));self.assertFalse(t.desktop_active(b))
            self.assertIn('active',t.desktop_status(a));self.assertIn('not observed',t.desktop_status(b))
            self.assertFalse(t.desktop_active(a,now=__import__('time').time()+20))
            self.assertFalse(t.desktop_active(a,now=0))
    def test_hook_ignores_non_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            for e in [{'hook_event_name':'Stop','task_subject':'普通回答'},{'hook_event_name':'TaskCompleted'},{}]:self.assertIsNone(h.forward(e,tmp))
            self.assertFalse(t.pending(tmp))
    def test_long_board_bounds(self):
        m=json.loads((BASE/'assets/props/claw_sign/manifest.json').read_text());e={'title':'很長的任務名稱'*25,'status':'completed','text':'自訂補充'*40};txt=t.board_text(e,{})
        for i in range(len(m['frames'])):
            _,(_,_,w,h),_=st.rectangles(m,i);size,lines,lh=st.fit(txt,w-6,h-6,lambda size:(lambda s:len(s)*size,size*1.3));self.assertLessEqual(len(lines)*lh,h-6);self.assertTrue(all(len(s)*size<=w-6 for s in lines))
if __name__=='__main__':unittest.main(verbosity=2)
