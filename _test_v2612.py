import json,os,shutil,subprocess,sys,tempfile,time,tomllib,unittest
from pathlib import Path
from unittest.mock import patch
import agent_connect as a,agent_guide as g,task_notify as t
from pet_actions import DeleteAction,deletion_pose,CharacterRegistry,ShiftChange
BASE=Path(__file__).resolve().parent
class Test(unittest.TestCase):
    def test_dynamic_merge_preserves_and_repairs(self):
        with tempfile.TemporaryDirectory(prefix='AXI 中文 ') as tmp:
            h=Path(tmp);f=h/'.cursor/mcp.json';f.parent.mkdir();f.write_text(json.dumps({'mcpServers':{'keep':{'command':'keep'}} ,'other':1}));e=a.server(h/'new IP',sys.executable)
            self.assertTrue(a.merge_json(f,e));d=json.loads(f.read_text());self.assertEqual(d['mcpServers']['axi'],e);self.assertEqual(d['mcpServers']['keep']['command'],'keep');self.assertEqual(d['other'],1);self.assertFalse(a.merge_json(f,e));self.assertEqual(len(list(f.parent.glob('*.axi-backup-*'))),1)
            d['mcpServers']['axi']['env']={'X':'keep'};f.write_text(json.dumps(d));e2=a.server(h/'newer',sys.executable);a.merge_json(f,e2);self.assertEqual(json.loads(f.read_text())['mcpServers']['axi']['env'],{'X':'keep'})
            d['mcpServers']['axi']={'command':'unrelated'};f.write_text(json.dumps(d));before=f.read_bytes();self.assertRaises(ValueError,a.merge_json,f,e);self.assertEqual(f.read_bytes(),before)
    def test_rule_and_codebuddy_priority(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'CODEBUDDY_CONFIG_DIR':str(Path(tmp)/'.codebuddy')}):
            h=Path(tmp);p=h/'.codebuddy/mcp.json';p.parent.mkdir();p.write_text('{"mcpServers":{}}');self.assertEqual(a.locations(h)['codebuddy'][0],p)
            rule=p.parent/'CODEBUDDY.md';rule.write_text('original');a.merge_rule(rule,'one');a.merge_rule(rule,'two');self.assertEqual(rule.read_text().count(a.BEGIN),1);self.assertIn('original',rule.read_text());self.assertIn('two',rule.read_text());self.assertNotIn('one',rule.read_text())
            a.install('codebuddy',h,BASE,sys.executable);self.assertIn('axi_deleted',rule.read_text());self.assertIn('axi',json.loads(p.read_text())['mcpServers']);self.assertFalse((p.parent/'.mcp.json').exists())
    def test_codex_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'config.toml';p.write_text('model = "abc"\n[mcp_servers.axi]\ncommand = "old"\nargs = ["/old/agent_mcp.py"]\nenabled = true\n[mcp_servers.keep]\ncommand = "keep"\n');e=a.server(Path(tmp)/'new IP',sys.executable);a.repair_codex(p,e);d=tomllib.loads(p.read_text());self.assertEqual(d['model'],'abc');self.assertTrue(d['mcp_servers']['axi']['enabled']);self.assertEqual(d['mcp_servers']['axi']['args'],e['args']);self.assertEqual(d['mcp_servers']['keep']['command'],'keep')
    def test_workbuddy_manual_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn('客戶端確認',a.install('workbuddy',tmp));self.assertEqual(list(Path(tmp).iterdir()),[])
    def test_delete_state_geometry(self):
        d=DeleteAction();d.request(1);self.assertIsNone(d.step(1,False));self.assertIsNotNone(d.step(2,True));d.request(2.1);self.assertFalse(d.pending);self.assertIsNone(d.step(3.36,True));self.assertTrue(deletion_pose(.25)['paper_visible']);self.assertFalse(deletion_pose(1.1)['paper_visible']);self.assertAlmostEqual(deletion_pose(1.35)['bin_alpha'],0);self.assertEqual(deletion_pose(.55)['paper'],(.845,.535));
        for i in range(135):
            pose=deletion_pose(i/100);self.assertTrue(all(0<=x<=1 for x in pose['paper']));self.assertTrue(0<=pose['bin_alpha']<=1)
        d.request(4);self.assertIsNotNone(d.step(4,True));self.assertIsNone(d.step(4.1,False))
    def test_mcp_file_delete_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp)
            for n in ('agent_mcp.py','task_notify.py'):shutil.copy(BASE/n,r/n)
            req=lambda id,args:{'jsonrpc':'2.0','id':id,'method':'tools/call','params':{'name':'axi_deleted','arguments':args}}
            p=subprocess.run([sys.executable,str(r/'agent_mcp.py')],input='\n'.join(json.dumps(x) for x in [req(1,{'target_type':'file','success':True,'user_authorized':True}),req(2,{'target_type':'text','success':True,'user_authorized':True}),req(3,{'target_type':'file','success':True})])+'\n',encoding='utf-8',capture_output=True,check=True);o=[json.loads(x) for x in p.stdout.splitlines()];self.assertFalse(o[0]['result']['isError']);self.assertTrue(o[1]['result']['isError']);self.assertTrue(o[2]['result']['isError']);mail=r/'task_notifications';self.assertTrue(t.consume_deletions(mail));self.assertFalse(t.consume_deletions(mail));self.assertFalse(t.pending(mail))
    def test_shift(self):
        r=CharacterRegistry();s=ShiftChange();self.assertFalse(s.request('new',r));r.register('new','New',lambda p,q:None);self.assertTrue(s.request('new',r));s.step(1,False);self.assertIsNone(s.start);s.step(2,True);self.assertEqual(s.current,'axi');self.assertLess(s.offset(2.3,300),0);s.step(2.56,False);self.assertEqual(s.current,'new');self.assertGreater(s.offset(2.56,300),0);s.step(3.11,True);self.assertEqual(s.offset(3.11,300),0);self.assertTrue(s.request('axi',r));s.step(4,True);s.step(5.11,True);self.assertEqual(s.current,'axi')
    def test_first_run_and_menu_wiring(self):
        src=(BASE/'main.py').read_text();self.assertIn('QTimer.singleShot(900,lambda:self._agent_connect(first=True))',src);self.assertIn('一鍵連動 / 修復配置',src);self.assertNotIn('預覽文件刪除動畫',src);self.assertIn('register_character',src);self.assertIn('self._draw_tiles(p);p.end()',src);self.assertTrue(g.probe())
if __name__=='__main__':unittest.main(verbosity=2)
