"""Regression for concurrent inputs, language confirmation, web routing and voice DSP."""
import ast,queue,threading,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
import local_ai as ai, daily_lookup as d, web_lookup as w
from language_policy import LanguageSession,valid_reply,base_language
from voice_style import brighten
from playback_sync import audio_cue

class V267(unittest.TestCase):
    def test_language(self):
        p=LanguageSession('zh_TW');self.assertEqual(p.active,'zh')
        self.assertIsNone(p.handle('你好','ja'));self.assertIsNone(p.handle('OK','en'))
        self.assertIn('英文',p.handle('我們用英文聊天','zh'));self.assertEqual(p.active,'zh')
        p.handle('取消','zh');self.assertEqual(p.active,'zh')
        self.assertIn('英文',p.handle('How are you today','en'));p.handle('確認','zh');self.assertEqual(p.active,'en')
        self.assertIn('Japanese',p.handle('switch to Japanese','en'));p.handle('yes','en');self.assertEqual(p.active,'en')
        self.assertEqual(base_language('ja_JP'),'zh');self.assertFalse(valid_reply('こんにちは','zh'));self.assertFalse(valid_reply('안녕하세요','zh'))
    def test_llm_language(self):
        with patch.object(ai,'request',return_value={'message':{'content':'こんにちは'}}):self.assertTrue(valid_reply(ai.chat([],'給我講故事'),'zh'))
        with patch.object(ai,'request',return_value={'message':{'content':'你好'}}):self.assertTrue(valid_reply(ai.chat([],'tell me a story',language='en'),'en'))
    def test_web_provider_fallback(self):
        rss=b'<rss><channel><item><title>Example</title><description>Fresh result</description><link>https://example.org/a</link></item></channel></rss>'
        with patch.object(w,'ddg',side_effect=OSError):self.assertEqual(w.search(lambda *a:rss,'query','en_US')[0].url,'https://example.org/a')
        html=b'<a class="result__a" href="https://example.org/a">Title</a><a class="result__snippet">A <b>fresh</b> result</a>'
        self.assertEqual(w.search(lambda *a:html,'query')[0].snippet,'A fresh result')
        self.assertEqual(w.safe_url('javascript:alert(1)'),'')
    def test_explicit_fresh_no_llm(self):
        hits=[w.Hit('新聞','示例最新資訊','https://example.org/a')];sources=[]
        with patch.object(w,'search',return_value=hits) as search,patch.object(ai,'request',side_effect=AssertionError):
            self.assertIn('example.org',ai.chat([],'幫我上網查台積電',lookup_settings={'sources_callback':sources.extend}));self.assertEqual(sources,hits)
            self.assertIn('搜尋摘要',ai.chat([],'現在美國總統是誰'));self.assertEqual(search.call_count,2)
            self.assertIn('已關閉',ai.chat([],'搜尋一下變色龍',lookup_settings={'enabled':False}))
        with patch.object(w,'search',return_value=[w.Hit('Result','The result is a test.','https://example.org/a')]),patch.object(ai,'request',side_effect=AssertionError):self.assertIn('example.org',ai.chat([],'search the web for frogs',language='en',language_locale='en_US'))
    def test_refusal_routes_to_web_and_failure(self):
        with patch.object(ai,'request',return_value={'message':{'content':'對不起，我沒有能力直接訪問互聯網或查詢實時數據。'}}),patch.object(w,'search',return_value=[w.Hit('示例','這是示例資訊','https://example.org')]):self.assertIn('搜尋摘要',ai.chat([],'美國總統是誰'))
        with patch.object(w,'search',side_effect=w.SearchUnavailable),patch.object(d,'search',side_effect=AssertionError):self.assertIn('暫時',ai.chat([],'現在美國總統是誰'))
    def test_dsp(self):
        rate=16000;t=np.arange(rate)/rate;x=(.08*np.sin(2*np.pi*220*t)).astype(np.float32);y=brighten(x,rate)
        freq=np.argmax(np.abs(np.fft.rfft(y)))*rate/len(y);self.assertTrue(242<freq<252);self.assertTrue(np.max(np.abs(y))<=.85);self.assertTrue(np.isfinite(y).all());self.assertAlmostEqual(audio_cue('你好',y,rate,0.).duration,len(y)/rate);self.assertLess(len(y),len(x))
    def test_voice_input_poll_independent(self):
        c=next(n for n in ast.parse(Path('main.py').read_text()).body if isinstance(n,ast.ClassDef) and n.name=='PetWindow');methods={n.name:n for n in c.body if isinstance(n,ast.FunctionDef)}
        ns={'time':SimpleNamespace(time=lambda:100.)};exec(compile(ast.Module(body=[methods['_poll_state']],type_ignores=[]),'main.py','exec'),ns)
        p=SimpleNamespace(auto_follow=True,_ai_open=False,sign_state='hidden',_voice_session=object(),monitor=SimpleNamespace(frame=lambda:{'pulses':[{'code':'KeyA','atMs':99999}], 'keys':['KeyA'],'buttons':['MouseLeft'],'cursor':{'x':20,'y':20}}),TYPE_RECENT=500,MOUSE_RECENT=500,GRAB_HOLD=200,TONGUE_HOLD=200,_last_cursor=(0,0),grab_until=0,poses={'type':1},current='type',_update_hand_targets=lambda *a:None,_update_mouse_prop=lambda *a:None,_last_debug=100,cfg={})
        ns['_poll_state'](p);self.assertTrue(p._typing_active);self.assertTrue(p._mouse_active);self.assertGreater(p.tongue_until,100000)
        # No follow disable on voice start or voice completion; frame quieting only for signs.
        for name in ('_start_head_voice','_tick_head_chat'):self.assertNotIn('toggle_follow',ast.unparse(methods[name]))
        self.assertNotIn('self._quiet_pose',ast.unparse(methods['_tick']))

if __name__=='__main__':unittest.main(verbosity=2)
