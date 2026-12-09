import ast,json,queue,sys,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from PIL import Image
from animation_rig import premultiply
from speech_mouth import MouthMotion,deform
from playback_sync import PlaybackState,audio_cue
from caption_animation import ReplyCaption
import local_ai

class Fix(unittest.TestCase):
    def test_audio_clock(self):
        rate=16000; samples=np.r_[np.zeros(400),np.full(400,.02),np.full(400,.08),np.zeros(400)].astype(np.float32)
        cue=audio_cue('你好！',samples,rate,10.)
        p=PlaybackState();p.start(cue)
        self.assertEqual(p.sample(9.99),('',0.));self.assertEqual(p.sample(10.01),('你好！',0.));self.assertGreater(p.sample(10.06)[1],.5)
        self.assertEqual(p.sample(10.101),('你好！',0.));p.finish(10.11);self.assertEqual(p.sample(10.2),('你好！',0.));self.assertEqual(p.sample(12.),('',0.))
        p.start(audio_cue('下一句',samples,rate,13));self.assertEqual(p.sample(12.99),('',0.));p.finish(13.02,True);self.assertEqual(p.sample(13.03),('',0.))
    def test_exact_segment_and_audio_output(self):
        audio=np.array([.03,.12,-.05,.07],dtype=np.float32);ev=queue.Queue();stop=threading.Event();written=[];tts=[]
        class End(Exception):pass
        class Abort(Exception):pass
        class Stream:
            def __init__(self,**kwargs):self.kw=kwargs
            def __enter__(self):
                out=np.empty((6,1),np.float32)
                try:self.kw['callback'](out,6,SimpleNamespace(outputBufferDacTime=1.05,currentTime=1.),None)
                except End:pass
                written.append(out[:,0].copy());self.kw['finished_callback']();return self
            def __exit__(self,*args):pass
        sd=SimpleNamespace(OutputStream=Stream,CallbackStop=End,CallbackAbort=Abort,check_output_settings=lambda **k:None)
        def synth(t):tts.append(t);return audio,16000
        with patch.dict(sys.modules,{'sounddevice':sd}),patch.object(local_ai,'short_audio',side_effect=synth):local_ai.speak('你好！一起玩吧？',stop,ev)
        self.assertEqual(tts,['你好！','一起玩吧？']);items=list(ev.queue)
        self.assertEqual([k for k,v in items],['speech_start','speech_end','speech_start','speech_end'])
        self.assertEqual([v.text for k,v in items if k=='speech_start'],tts)
        for a in written:np.testing.assert_array_equal(a[:4],audio);self.assertEqual(list(a[4:]),[0.,0.])
    def test_caption_and_mouth(self):
        p=ReplyCaption();p.feed('阿蜥','done','第一句。第二句。',1.);self.assertEqual(p.sample(1.1),'第一句。第二句。')
        m=MouthMotion();m.feed(.85,0.);m.step(.03,.03);self.assertGreater(m.opening,.2)
        im=Image.open('assets/body/head.png').convert('RGBA');src=premultiply(np.asarray(im.resize((231,276),Image.Resampling.LANCZOS)))
        a=deform(src,1.,1.57);b=deform(src,1.,4.71);self.assertFalse(np.array_equal(a,b));np.testing.assert_array_equal(a[:,:,3],src[:,:,3]);np.testing.assert_array_equal(b[:,:,3],src[:,:,3])
    def test_follow_defaults_and_model(self):
        c=json.loads(Path('config.json').read_text());self.assertTrue(c['auto_follow']);self.assertTrue(c['tongue']['enabled']);self.assertTrue(c['arms']['enabled']);self.assertEqual(c['local_ai']['model'],local_ai.MODELS[1]);self.assertTrue(c['mac_auto_follow'])
        self.assertTrue(Path('START_AXI_2617_LIGHT_WINDOWS.bat').is_file());self.assertTrue(Path('START_AXI_2617_MAC.command').is_file())
        with patch.object(local_ai,'request',side_effect=AssertionError('no AI for common speech')):self.assertTrue(local_ai.chat([],'你聽見了嗎？'))
        with patch.object(local_ai,'request',return_value={'message':{'content':'阿蜥：你好！（笑）一起玩吧。第三句。'}}) as req:
            self.assertEqual(local_ai.chat([],'想去哪里旅行',local_ai.MODELS[1]),'你好！一起玩吧。')
            self.assertEqual(req.call_args.args[1]['model'],local_ai.MODELS[1])
    def test_assets_unchanged(self):
        import hashlib
        manifest_path=Path('PACKAGE_MANIFEST.json')
        if not manifest_path.is_file():self.skipTest('Release manifest unavailable')
        files=json.loads(manifest_path.read_text(encoding='utf-8'))['files']
        assets={n:h for n,h in files.items() if n.startswith(('assets/','reference/'))}
        self.assertEqual(len(assets),151)
        for name,expected in assets.items():
            self.assertEqual(hashlib.sha256(Path(name).read_bytes()).hexdigest(),expected,name)
if __name__=='__main__':unittest.main(verbosity=2)
