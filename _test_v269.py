"""Agent guide configuration, subprocess handshake and local script tests."""
import ast,json,shlex,subprocess,sys,tempfile,unittest,shutil
from pathlib import Path
import agent_guide as g,task_notify as t
BASE=Path(__file__).resolve().parent

class GuideTests(unittest.TestCase):
    def test_json_paths(self):
        for root,py in [(Path('/tmp/阿蜥 space'),'/tmp/py space/python'),(Path('C:/阿蜥 space'),'C:\\Program Files\\Python\\python.exe')]:
            for agent in ('workbuddy','other'):
                entry=json.loads(g.configuration(agent,py,root))['mcpServers']['axi']
                self.assertEqual(entry['command'],py);self.assertEqual(entry['args'],[str(root/'agent_mcp.py'),'--agent',agent])
    def test_shell_commands(self):
        root=Path('/tmp/阿蜥 space');py='/tmp/py space/python'
        for agent,prefix in [('claude',['claude','mcp','add','--transport','stdio','--scope','user','axi','--']),('codex',['codex','mcp','add','axi','--'])]:
            self.assertEqual(shlex.split(g.configuration(agent,py,root,False)),prefix+[py,str(root/'agent_mcp.py'),'--agent',agent])
            win=g.configuration(agent,"C:/O'Brien/Python 3/python.exe",root,True)
            self.assertTrue(win.startswith("& '"+agent+"'"));self.assertIn("'C:/O''Brien/Python 3/python.exe'",win)
        self.assertIn('--source',shlex.split(g.script_command('workbuddy',py,root,False)))
    def test_local_probe_and_script(self):
        with tempfile.TemporaryDirectory(prefix='axi guide ') as tmp:
            root=Path(tmp)
            for n in ('agent_mcp.py','task_notify.py'):shutil.copy(BASE/n,root/n)
            self.assertTrue(g.probe(sys.executable,root));self.assertFalse((root/'task_notifications').exists())
            cmd=g.script_command('claude',sys.executable,root,False)
            subprocess.run(shlex.split(cmd),check=True,capture_output=True)
            event=t.read(t.pending(root/'task_notifications')[0]);self.assertEqual(event['source'],'Claude Code');self.assertEqual(event['text'],'本機通知測試')
    def test_ui_entry_and_prompts(self):
        main=(BASE/'main.py').read_text();settings=(BASE/'agent_settings.py').read_text()
        self.assertIn("'連動教學 / 複製配置',self._agent_guide",main);self.assertIn('show_guide(parent)',settings)
        for a in g.AGENTS:
            self.assertIn('axi_notify',g.test_prompt(a));self.assertIn(g.AGENTS[a],g.test_prompt(a));self.assertIn('needs_confirmation',g.routine_prompt(a));self.assertIn('failed',g.routine_prompt(a))
    def test_optional_qt_dialog(self):
        try:
            import os;os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
            from PySide6.QtWidgets import QApplication,QWidget,QDialog,QComboBox,QPushButton,QPlainTextEdit
            from PySide6.QtCore import QTimer
        except ImportError:self.skipTest('PySide6 unavailable; dialog display not tested')
        app=QApplication.instance() or QApplication([]);p=QWidget();p.cfg={};errors=[]
        def exercise():
            try:
                d=app.activeModalWidget();self.assertIsInstance(d,QDialog);combo=d.findChild(QComboBox)
                self.assertEqual(combo.count(),len(g.AGENTS))
                self.assertIn('豆包工作',[combo.itemText(i) for i in range(combo.count())])
                b=next(b for b in d.findChildren(QPushButton) if b.text()=='本機 MCP 自檢');b.click()
            except Exception as e:errors.append(e)
            finally:
                d=app.activeModalWidget()
                if d:d.reject()
        QTimer.singleShot(50,exercise);g.show(p)
        if errors:raise errors[0]

if __name__=='__main__':unittest.main(verbosity=2)
