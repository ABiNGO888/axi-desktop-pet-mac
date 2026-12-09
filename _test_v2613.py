import json,shutil,subprocess,sys,tempfile,time,unittest
from pathlib import Path
import task_notify as t,agent_connect as a,agent_guide as g,sign_text as st
BASE=Path(__file__).resolve().parent
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='AXI 中文 新位置 ');self.addCleanup(self.tmp.cleanup);self.base=Path(self.tmp.name).resolve();self.root=self.base/'task_notifications'
        for n in ('agent_mcp.py','task_notify.py'):shutil.copy(BASE/n,self.base/n)
    def call(self,key,token,base=None):
        entry=a.server(base or self.base,sys.executable,key)
        req={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'axi_verify','arguments':{'token':token}}}
        p=subprocess.run([entry['command'],*entry['args']],input=json.dumps(req)+'\n',capture_output=True,encoding='utf-8',check=True)
        return json.loads(p.stdout)['result']
    def test_separate_names_and_render_receipts(self):
        for key,name in t.AGENT_NAMES.items():
            r=t.start_verification(key,self.root);self.assertEqual(t.verification_state(key,self.root),'等待 Agent 實際呼叫')
            self.assertFalse(self.call(key,r['token'])['isError']);self.assertEqual(t.verification_state(key,self.root),'已收到回執，等待舉牌')
            path=t.pending(self.root)[0];event=t.read(path);self.assertEqual(event['source'],name);self.assertEqual(t.board_text(event,{}),'與\n'+name+'\n連動成功！');self.assertIn(name,t.speech_text(event,{}));self.assertTrue(t.accepted(event,{'statuses':{'completed':False}}));self.assertTrue(t.mark_verification_painted(self.root,event));self.assertEqual(t.verification_state(key,self.root),'已驗證：阿蜥已舉牌');t.acknowledge([path]);self.assertFalse(t.pending(self.root));self.assertTrue(self.call(key,r['token'])['isError'])
    def test_wrong_agent_token_and_path(self):
        r=t.start_verification('workbuddy',self.root);t.start_verification('codebuddy',self.root)
        self.assertTrue(self.call('codebuddy',r['token'])['isError']);self.assertTrue(self.call('workbuddy','0'*32)['isError']);self.assertTrue(self.call(None,r['token'])['isError'])
        other=self.base/'old';other.mkdir()
        for n in ('agent_mcp.py','task_notify.py'):shutil.copy(BASE/n,other/n)
        self.assertTrue(self.call('workbuddy',r['token'],other)['isError']);self.assertFalse(t.pending(self.root))
    def test_expiry_retry_and_local_test(self):
        r=t.start_verification('codex',self.root);r['created']=time.time()-t.VERIFY_TTL-10;t._atomic_json(t._verify_file(self.root,'codex'),r)
        self.assertTrue(self.call('codex',r['token'])['isError']);self.assertIn('逾時',t.verification_state('codex',self.root));r2=t.start_verification('codex',self.root);self.assertNotEqual(r['token'],r2['token']);t.publish(self.root,source='Codex',title='test',text='連動成功！');event=t.read(t.pending(self.root)[0]);self.assertFalse(t.mark_verification_painted(self.root,event));self.assertEqual(t.verification_state('codex',self.root),'等待 Agent 實際呼叫');self.assertFalse(self.call('codex',r2['token'])['isError'])
    def test_configuration_and_bounds(self):
        for key in t.AGENT_NAMES:
            self.assertEqual(a.server(self.base,sys.executable,key)['args'],[str(self.base/'agent_mcp.py'),'--agent',key]);r=t.start_verification(key,self.root);self.assertIn(r['token'],a.verification_prompt(key,r))
            m=json.loads((BASE/'assets/props/claw_sign/manifest.json').read_text());_,(_,_,w,h),_=st.rectangles(m,len(m['frames'])-1);text=t.board_text({'verify_agent':key},{});size,lines,lh=st.fit(text,w-6,h-6,lambda s:(lambda x:len(x)*s,s*1.3));self.assertEqual(''.join(lines).replace(' ',''),text.replace('\n','').replace(' ',''));self.assertLessEqual(len(lines)*lh,h-6)
    def test_custom_name(self):
        r=t.start_verification('other',self.root,name='Gemini CLI');self.assertFalse(self.call('other',r['token'])['isError']);e=t.read(t.pending(self.root)[0]);self.assertEqual(t.board_text(e,{}),'與\nGemini CLI\n連動成功！');self.assertIn('Gemini CLI',t.speech_text(e,{}))
    def test_render_wiring(self):
        s=(BASE/'main.py').read_text();self.assertIn("self.sign_state=='hold' and self._task_paths",s);self.assertIn('task_notify.mark_verification_painted',s);self.assertIn("seconds=0 if event.get('verify_agent')",s)
if __name__=='__main__':unittest.main(verbosity=2)
