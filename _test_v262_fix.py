"""Regression tests for the v2.6.2 launch and visible wake prompt (mocked)."""
import ast, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import launch
from pet_interaction import WakeGate

class FixTests(unittest.TestCase):
    def test_launch_setup_failure_does_not_start_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);env=root/'.venv';py=env/('Scripts/python.exe' if __import__('os').name=='nt' else 'bin/python');py.parent.mkdir(parents=True);py.touch()
            req=root/'requirements.txt';req.write_text('')
            (env/'.axi-requirements').write_text(launch.hashlib.sha256(req.read_bytes()).hexdigest())
            with patch.object(launch,'BASE',root),patch.object(launch.sys,'version_info',(3,11)),patch.object(launch.subprocess,'run',return_value=SimpleNamespace(returncode=1)),patch.object(launch.subprocess,'call') as call:
                self.assertEqual(launch.main(),1);call.assert_not_called()
    def test_question_only(self):
        src=Path('main.py').read_text(encoding='utf-8');tree=ast.parse(src)
        f=next(x for x in ast.walk(tree) if isinstance(x,ast.FunctionDef) and x.name=='_sync_chat_caption');ns={'time':SimpleNamespace(monotonic=lambda:100.)}
        exec(compile(ast.Module(body=[f],type_ignores=[]),'main.py','exec'),ns)
        gate=WakeGate();gate.click(100.);result=[]
        p=SimpleNamespace(_sentence_playback=SimpleNamespace(sample=lambda *a:'旧字幕'),_ai_voice_level=0.,sign_state='hidden',_voice_session=None,_wake_gate=gate,_caption_window=SimpleNamespace(sync=lambda text:result.append(text)))
        ns['_sync_chat_caption'](p);self.assertEqual(result,['？'])
    def test_local_only(self):
        c=json.loads(Path('config.json').read_text(encoding='utf-8'));self.assertFalse(c['local_wake']['single_phrase']);self.assertTrue(c['local_wake']['enabled'])
        src=Path('main.py').read_text(encoding='utf-8');self.assertIn('partial(local_ai.live_run',src);self.assertIn('V2.6.17',src)
        self.assertFalse(Path('moss_service.py').exists());self.assertNotIn('moss_service',src)
if __name__=='__main__':unittest.main(verbosity=2)
