import json, shutil, sys, tempfile, unittest
from pathlib import Path
import agent_connect as ac
import agent_guide as guide

BASE=Path(__file__).resolve().parent

class V2615WizardTests(unittest.TestCase):
    def test_agent_bound_local_probe_exposes_verify(self):
        with tempfile.TemporaryDirectory(prefix='AXI MCP wizard 中文 ') as tmp:
            root=Path(tmp)
            for name in ('agent_mcp.py','task_notify.py'):
                shutil.copy(BASE/name,root/name)
            self.assertTrue(guide.probe(sys.executable,root,agent='workbuddy'))
            self.assertTrue(guide.probe(sys.executable,root,agent='claude'))
            self.assertTrue(guide.probe(sys.executable,root))
            with self.assertRaises(ValueError):guide.probe(sys.executable,root,agent='missing')

    def test_recovery_prompt_is_dynamic_and_actionable(self):
        prompt=ac.recovery_prompt('workbuddy')
        self.assertIn('3/3',prompt)
        self.assertIn('全新會話',prompt)
        self.assertIn('agent_mcp.py',prompt)
        self.assertIn('--agent',prompt)
        self.assertIn('workbuddy',prompt)
        codex=ac.recovery_prompt('codex')
        self.assertIn('[mcp_servers.axi]',codex)
        self.assertIn(str(BASE).replace('\\','\\\\'),prompt)

    def test_wizard_ui_guides_exact_actions_and_progress(self):
        src=(BASE/'agent_connect.py').read_text(encoding='utf-8')
        for phrase in ('目前完成 %d/4 步','本機 MCP 服務自檢','Agent 真實回執','紅燈：180 秒內沒收到回執','bar.setValue(done)','guide.probe(agent=key)','notify.verification_state(key)'):
            self.assertIn(phrase,src)

    def test_server_probe_is_not_claimed_as_external_connection(self):
        src=(BASE/'agent_guide.py').read_text(encoding='utf-8')
        self.assertIn('not an external Agent connection',src)
        self.assertIn('V2.6.17',src)

    def test_file_delete_requires_authorization_and_success(self):
        mcp=(BASE/'agent_mcp.py').read_text(encoding='utf-8')
        self.assertIn('\"required\":[\"target_type\",\"success\",\"user_authorized\"]',mcp)
        self.assertIn("args.get('user_authorized') is not True",mcp)
        self.assertIn('Backspace/Delete',mcp)

if __name__=='__main__':unittest.main(verbosity=2)
