import tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
import local_ai,task_notify,sign_animation,local_setup
from quick_reply import reply_for
class Tests(unittest.TestCase):
    def test_fast(self):
        for t in ('你好','阿西，你在幹嘛？','你真可愛','你聽得到我嗎','我喜歡你','晚安'):
            self.assertTrue(reply_for(t),t)
        self.assertIsNone(reply_for('你真可愛，但是請解釋物理學'))
        with patch.object(local_ai,'request',side_effect=AssertionError()):self.assertTrue(local_ai.chat([],'你好'))
    def test_hold(self):
        c=sign_animation.SignCycle();self.assertTrue(c.trigger(1,persistent=True));self.assertEqual(c.sample(99999),('hold',1.));c.release(100000);self.assertEqual(c.sample(100002),('hidden',0.))
        c.trigger(100003,persistent=True);c.release(100003.2);self.assertEqual(c.sample(100004),('hidden',0.))
    def test_mailbox(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);task_notify.publish(p);old=task_notify.pending(p);self.assertEqual(len(old),1);task_notify.publish(p);task_notify.acknowledge(old);self.assertEqual(len(task_notify.pending(p)),1)
    def test_model_reuse(self):
        with tempfile.TemporaryDirectory() as t:
            parent=Path(t);old=parent/'阿蜥2.6.2'/'axi_v262'/'models'/local_ai.ASR_NAME;old.mkdir(parents=True);(old/'model.int8.onnx').write_bytes(b'fake');(old/'tokens.txt').write_text('fake')
            base=parent/'阿蜥2.6.3'/'axi_v263';base.mkdir(parents=True)
            with patch.object(local_setup,'BASE',base),patch.object(local_setup,'ROOT',base/'models'):
                local_setup.reuse_nearby_models()
                self.assertTrue(local_setup.ready(local_ai.ASR_NAME,base/'models'/local_ai.ASR_NAME))
                self.assertTrue(old.exists())
    def test_original_alpha(self):
        m=json.loads(Path('assets/props/claw_sign/manifest.json').read_text());
        for n in m['frames']:
            a=np.array(Image.open('assets/props/claw_sign/'+n));b=np.array(Image.open('assets/props/task_sign/'+n));self.assertTrue(np.array_equal(a[:,:,3],b[:,:,3]))
        self.assertFalse(np.array_equal(a,b))
if __name__=='__main__':unittest.main(verbosity=2)
