import unittest, tempfile, queue, sys, time, threading
from unittest.mock import patch
from types import SimpleNamespace
from datetime import datetime
from pathlib import Path
import numpy as np
from wake_phonetics import name_count, WakeSequence, fallback_count
import local_ai, daily_lookup as d, local_wake
class Tests(unittest.TestCase):
    def test_names(self):
        for text in ('阿西','阿蜥','阿C','阿希','阿溪','阿嘻','AXI','阿 xi','啊熙'):
            self.assertEqual(name_count(text),1,text)
        for text in ('阿西阿西','阿C阿蜥','阿希，阿溪！','AXI AXI'):
            self.assertEqual(name_count(text),2,text)
        for text in ('西','我叫阿西','阿西你好','東西','阿東','C'):
            self.assertEqual(name_count(text),0,text)
        self.assertEqual(fallback_count('阿C',1),0)
        self.assertEqual(fallback_count('阿C阿西',1),2)
        self.assertEqual(fallback_count('阿溪',0),1)
    def test_sequence(self):
        g=WakeSequence();self.assertEqual(g.hit(1,0),'single');self.assertEqual(g.hit(1,3),'double');self.assertEqual(g.hit(2,4),'double');self.assertEqual(g.hit(1,5),'single');self.assertEqual(g.hit(1,8.01),'single');self.assertEqual(g.hit(1,9),'double')
    def test_worker_double_fallback(self):
        # Simulated microphone frames with a first KWS hit and two-name ASR result.
        class Spot:
            def __init__(self,**kw):self.single='single.txt' in kw['keywords_file']
            def create_stream(self):return SimpleNamespace(n=0,ready=False,accept_waveform=lambda *args:None)
            def is_ready(self,s):return not s.ready
            def decode_stream(self,s):s.n+=1;s.ready=True
            def get_result(self,s):return '阿西' if self.single and s.n==1 else ''
            def reset_stream(self,s):pass
        class Stream:
            def __init__(self,**kw):self.cb=kw['callback']
            def __enter__(self):
                for level in ([.02]*20+[0.]*15):self.cb(np.full((640,1),level,np.float32),640,None,None)
                return self
            def __exit__(self,*args):pass
        sd=SimpleNamespace(InputStream=Stream,check_input_settings=lambda **k:None,query_devices=lambda **k:{'name':'mock'})
        with tempfile.TemporaryDirectory() as temp, patch.object(local_wake,'model_files',side_effect=lambda root:(Path(temp)/'tokens.txt',Path('e'),Path('d'),Path('j'))),patch.dict(sys.modules,{'sounddevice':sd,'sherpa_onnx':SimpleNamespace(KeywordSpotter=Spot)}),patch.object(local_ai,'recognizer'),patch.object(local_ai,'transcribe',return_value='阿西阿C'):
            (Path(temp)/'tokens.txt').write_text('ā 1\nx 2\nī 3\n',encoding='utf-8')
            w=local_wake.LocalWake('.');w.start();w.thread.join(3);self.assertFalse(w.thread.is_alive());self.assertEqual([k for k,v in list(w.events.queue)],['ready','single','double'])
    def test_clock_no_network_or_llm(self):
        with patch.object(d,'fetch',side_effect=AssertionError('network')),patch.object(local_ai,'request',side_effect=AssertionError('LLM')):
            self.assertEqual(d.reply('阿C，現在幾點？',now=datetime(2026,12,3,16,29)),'現在是16點29分。')
            self.assertIn('星期四',d.reply('今天星期幾',now=datetime(2026,12,3)))
            self.assertIn('現在是',local_ai.chat([],'現在幾點'))
    def test_weather_followup(self):
        h=[]
        with patch.object(d,'weather',return_value='台北晴天') as weather,patch.object(local_ai,'request',side_effect=AssertionError('LLM')):
            self.assertIn('哪個城市',local_ai.chat(h,'明天天氣如何'));self.assertEqual(local_ai.chat(h,'台北'),'台北晴天');weather.assert_called_once_with('台北',1)
        with patch.object(d,'weather',return_value='晴天') as weather:
            self.assertEqual(d.reply('今天天氣',settings={'city':'Chicago'}),'晴天');weather.assert_called_once_with('Chicago',0)
    def test_weather_data(self):
        g={'results':[{'name':'芝加哥','admin1':'Illinois','country':'美國','latitude':41.8,'longitude':-87.6}]}
        w={'current':{'weather_code':0,'temperature_2m':8},'daily':{'weather_code':[0,3],'temperature_2m_max':[10,9],'temperature_2m_min':[2,1],'precipitation_probability_max':[0,20]}}
        with patch.object(d,'get_json',side_effect=[g,w]):self.assertIn('攝氏8度',d.reply('芝加哥天氣'))
        with patch.object(d,'get_json',side_effect=[g,w]):self.assertIn('最高降雨機率20%',d.reply('芝加哥明天天氣'))
    def test_news_search(self):
        rss=b'<rss><channel><item><title>Test - AP</title><source>AP</source><pubDate>Thu, 03 Dec 2026 13:00:00 GMT</pubDate></item></channel></rss>'
        with patch.object(d,'fetch',return_value=rss) as f:self.assertIn('AP',d.reply('查一下科技新聞'));self.assertEqual(f.call_args.args[1]['q'],'科技 when:2d')
        with patch.object(d.web_lookup,'search',side_effect=d.web_lookup.SearchUnavailable),patch.object(d,'get_json',return_value={'query':{'search':[{'title':'變色龍','snippet':'<b>爬行動物</b>'}]}}):self.assertIn('爬行動物',d.reply('搜尋一下變色龍'))
    def test_offline_and_optout(self):
        with patch.object(d,'fetch',side_effect=OSError('offline')),patch.object(local_ai,'request',side_effect=AssertionError('no invented result')):
            for text in ('台北天氣','今天新聞','搜尋一下變色龍'):self.assertIn('暫時',local_ai.chat([],text))
        with patch.object(d,'fetch',side_effect=AssertionError('disabled')):
            for text in ('台北天氣','今天新聞','搜尋一下變色龍'):self.assertIn('已關閉',d.reply(text,settings={'enabled':False}))
if __name__=='__main__':unittest.main(verbosity=2)
