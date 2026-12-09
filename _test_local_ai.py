"""Simulated local backend tests; no downloaded models, network or audio hardware."""
import json, queue, threading, unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
import tempfile
import numpy as np
import local_ai as ai
import local_setup as setup
from pet_interaction import VoiceSession

class LocalTests(unittest.TestCase):
    def test_local_chat(self):
        history=[]
        with patch.object(ai,'request',return_value={'message':{'content':'嘿嘿，走吧！'}}) as req:
            for _ in range(6):self.assertEqual(ai.chat(history,'请解释桌宠的运行机制'), '嘿嘿，走吧！')
            self.assertEqual(len(history),6)
            args=req.call_args.args; self.assertEqual(args[0],'/api/chat'); self.assertEqual(args[1]['model'],'qwen2.5:0.5b');self.assertEqual(args[1]['options']['num_gpu'],0)
            self.assertIn('阿蜥',args[1]['messages'][0]['content'])
            with self.assertRaises(ai.LocalError):ai.chat(history,'hi','cloud-model')
    def test_loopback(self):
        with patch.object(ai.http.client,'HTTPConnection') as conn:
            r=conn.return_value.getresponse.return_value;r.status=200;r.read.return_value=b'{"models": []}'
            self.assertEqual(ai.installed_models(),set());conn.assert_called_once_with('127.0.0.1',11434,timeout=3)
    def test_voice_turns(self):
        events=queue.Queue();stop=threading.Event();spoken=[]
        def speak(t,s,e):spoken.append(t);e.put(('line',('阿蜥',t)));e.put(('level',.2))
        with patch.object(ai,'installed_models',return_value={ai.MODELS[0]}),patch.object(ai,'recognizer'),patch.object(ai,'synthesizer'),patch.object(ai,'speak',side_effect=speak),patch.object(ai,'capture',side_effect=[(np.ones(1600),16000),(None,16000)]),patch.object(ai,'transcribe',return_value='你好'),patch.object(ai,'chat',return_value='我是阿蜥'):
            ai.live_run(None,None,None,60,stop,events,greeting='找我吗？')
        self.assertEqual(spoken,['找我吗？','我是阿蜥']);self.assertIn(('line',('你','你好')),list(events.queue));self.assertEqual(list(events.queue)[-1],('level',0.))
    def test_quick_no_llm(self):
        with patch.object(ai,'request',side_effect=AssertionError('must not call Ollama')):
            self.assertIn(ai.chat([],'阿西，你真可愛！'),('嘿嘿，我早就知道啦！','被你发现啦！'))
    def test_model_missing_fallback(self):
        events=queue.Queue();stop=threading.Event();spoken=[]
        with patch.object(ai,'recognizer'),patch.object(ai,'synthesizer'),patch.object(ai,'speak',side_effect=lambda t,*a:spoken.append(t)),patch.object(ai,'capture',side_effect=[(np.ones(1600),16000),(None,16000)]),patch.object(ai,'transcribe',return_value='你会分析天文学吗'),patch.object(ai,'request',side_effect=ai.LocalError('offline')):
            ai.live_run(None,None,None,60,stop,events)
        self.assertEqual(spoken[-1],'这个我还不太懂呀，换个话题陪我玩吧！')
    def test_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);self.assertFalse(setup.ready(ai.ASR_NAME,p));(p/'model.int8.onnx').write_bytes(b'x');(p/'tokens.txt').write_text('a');self.assertTrue(setup.ready(ai.ASR_NAME,p))
    def test_setup_download_skipped(self):
        with patch.object(setup,'ready',return_value=True),patch.object(setup.urllib.request,'urlopen') as url:
            setup.download('asr-models',ai.ASR_NAME);url.assert_not_called()
    def test_config_defaults(self):
        c=json.loads((ai.BASE/'config.json').read_text());self.assertTrue(c['local_wake']['enabled']);self.assertFalse(c['local_wake']['single_phrase']);self.assertEqual(ai.model_name(c),ai.MODELS[1]);self.assertNotIn('text_api',c)
    def test_greeting(self):
        from wake_greeting import choose_greeting,GREETINGS
        for old in GREETINGS:self.assertNotEqual(choose_greeting(old),old)

if __name__=='__main__':unittest.main(verbosity=2)
