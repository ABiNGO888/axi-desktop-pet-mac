"""Explicit offline microphone diagnostic. No recording, no network or API key."""
import queue,time,json
from pathlib import Path
from local_wake import LocalWake,MODEL_NAME
base=Path(__file__).resolve().parent
config=json.loads((base/'config.json').read_text(encoding='utf-8'));cfg=config.get('local_wake',{})
w=LocalWake(base/'models'/MODEL_NAME,cfg.get('threshold',.16),seconds=config.get('head_chat',{}).get('wake_seconds',3.),energy_floor=cfg.get('energy_floor',.0025))
print('请先退出桌宠，避免麦克风冲突。等待“监听中”，再喊阿西或阿西阿西。')
w.start(); deadline=time.monotonic()+40; ready=False
try:
    while time.monotonic()<deadline:
        try:k,v=w.events.get(timeout=1)
        except queue.Empty:
            print('状态：',w.status,'当前/最大音量：',round(w.level*100,1),round(w.peak*100,1),'%',w.diagnostic,w.fallback_status)
            continue
        if k=='error':print(v);raise SystemExit(1)
        if k=='ready':ready=True;print('监听中（离线）；请说阿西。')
        if k=='single':
            if cfg.get('single_phrase',False):print('成功：命中阿西。不连接API。');raise SystemExit(0)
            print('命中一次阿西，请在3秒内再说一次。')
        if k=='double':print('成功：命中双次唤醒。不连接API。来源：',w.last_source);raise SystemExit(0)
    print('未命中唤醒词。最大音量：',round(w.peak*100,1),'%；请检查默认麦克风、权限及发音。')
    raise SystemExit(1)
finally:w.pause()
