"""Windows/macOS startup, using an isolated environment; setup only if needed."""
from pathlib import Path
import hashlib, os, subprocess, sys, venv, json
BASE=Path(__file__).resolve().parent

def main():
    print("阿蜥 V2.6.17 | LOCAL AI + WEB + AGENT | WAKE / WEB / AGENT NOTIFICATIONS",flush=True)
    os.environ.setdefault("PIP_DEFAULT_TIMEOUT", "180")
    os.environ.setdefault("PIP_RETRIES", "5")
    print("启动目录 / Folder: "+str(BASE),flush=True)
    if sys.version_info[:2] != (3,11):
        print('Please install Python 3.11 (64-bit): https://www.python.org/downloads/');return 1
    if '--light' in sys.argv:
        config=BASE/'config.json';cfg=json.loads(config.read_text(encoding='utf-8'));cfg.setdefault('local_ai',{})['model']='qwen2.5:0.5b';config.write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding='utf-8')
    env=BASE/'.venv';py=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not py.exists():venv.EnvBuilder(with_pip=True).create(env)
    req=BASE/'requirements.txt';digest=hashlib.sha256(req.read_bytes()).hexdigest();marker=env/'.axi-requirements'
    if not marker.exists() or marker.read_text()!=digest:
        subprocess.run([str(py),'-m','pip','install','--prefer-binary','-r',str(req)],check=True);marker.write_text(digest)
    res=subprocess.run([str(py),str(BASE/'local_setup.py')],cwd=BASE)
    if res.returncode:
        print('本地 AI 安装未完成，暂不打开桌宠。请查看上方错误，修复后重新启动。',flush=True)
        return res.returncode
    return subprocess.call([str(py),str(BASE/'main.py')],cwd=BASE)
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as e:print('Startup failed:',e);sys.exit(1)
