"""Explicit first-run setup only. No runtime model downloads; daily lookups are separate."""
import json, os, shutil, subprocess, sys, tarfile, tempfile, time, urllib.request
from pathlib import Path
from local_ai import ASR_NAME,ASR_FP32_NAME,TTS_NAME,BASE,model_name,installed_models
from local_wake import MODEL_NAME,model_files
ROOT=BASE/'models'
URL='https://github.com/k2-fsa/sherpa-onnx/releases/download/'
PACKAGES=[('kws-models',MODEL_NAME),('asr-models',ASR_NAME),('tts-models',TTS_NAME)]
# 非量化 SenseVoice：可选增强包，下载失败不影响安装（运行时自动回退 int8）。
ASR_FP32_PACKAGE=('asr-models',ASR_FP32_NAME)
FP32_FILES=('model.onnx','tokens.txt')

def ready(name,root):
    try:
        if name==MODEL_NAME:model_files(root);return True
        if name==ASR_FP32_NAME:
            return all((root/f).is_file() and (root/f).stat().st_size>0 for f in FP32_FILES)
        files=('model.int8.onnx','tokens.txt') if name==ASR_NAME else ('model.onnx','tokens.txt','lexicon.txt')
        return all((root/f).is_file() and (root/f).stat().st_size>0 for f in files)
    except Exception:return False

def fetch(url,archive):
    # Windows 10/11 and macOS include curl. Keep TLS verification enabled.
    curl=shutil.which('curl.exe' if os.name=='nt' else 'curl')
    if curl:
        try:
            subprocess.run([curl,'--fail','--location','--retry','5','--retry-delay','3',
                '--connect-timeout','30','--speed-limit','1024','--speed-time','180',
                '--progress-bar','--output',str(archive),url],check=True)
            return
        except (OSError,subprocess.CalledProcessError):
            print('curl 下载未完成，切换 Python 下载重试。',flush=True)
    for attempt in range(1,4):
        try:
            print(f'下载尝试 {attempt}/3',flush=True)
            with urllib.request.urlopen(url,timeout=180) as src,archive.open('wb') as out:
                total=int(src.headers.get('Content-Length') or 0); count=0; last=0
                while True:
                    chunk=src.read(256*1024)
                    if not chunk:break
                    out.write(chunk);count+=len(chunk)
                    if time.monotonic()-last>=2:
                        print(f'已下载 {count/1048576:.1f} MB'+(f' / {total/1048576:.1f} MB' if total else ''),flush=True);last=time.monotonic()
                if total and count!=total:raise IOError('下载文件长度不一致')
            return
        except (OSError,ValueError) as e:
            print(f'下载未完成：{e}',flush=True)
            if attempt==3:raise
            time.sleep(3*attempt)

def unpack(archive,d,name):
    with tarfile.open(archive,'r:bz2') as tf:
        for m in tf:
            rel=Path(m.name)
            if rel.is_absolute() or '..' in rel.parts or not rel.parts or rel.parts[0]!=name:continue
            dest=d/rel
            if not dest.resolve().is_relative_to(d.resolve()):continue
            if m.isdir():dest.mkdir(parents=True,exist_ok=True)
            elif m.isfile():
                dest.parent.mkdir(parents=True,exist_ok=True)
                with tf.extractfile(m) as src,dest.open('wb') as out:shutil.copyfileobj(src,out)
    if not ready(name,d/name):raise RuntimeError('下载模型文件不完整：'+name)
    if (ROOT/name).exists():shutil.rmtree(ROOT/name)
    shutil.move(str(d/name),str(ROOT/name))

def download(group,name):
    if ready(name,ROOT/name):
        print('模型已就绪：'+name,flush=True);return
    ROOT.mkdir(exist_ok=True)
    cache=ROOT/'downloads';cache.mkdir(exist_ok=True)
    archive=cache/(name+'.tar.bz2');part=cache/(name+'.tar.bz2.part')
    url=URL+group+'/'+name+'.tar.bz2'
    print('下载本地模型：'+name,flush=True)
    try:
        if not archive.exists():
            fetch(url,part);part.replace(archive)
        else:print('使用已有下载文件：'+str(archive),flush=True)
        print('正在检查和解压模型…',flush=True)
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            unpack(archive,Path(tmp),name)
    except Exception:
        print('如自动下载失败，可在浏览器打开以下官方链接：',flush=True)
        print(url,flush=True)
        print('将完整压缩文件（无需解压）保存到：'+str(archive),flush=True)
        print('若该文件已存在但损坏，请删除该压缩文件后重试。',flush=True)
        raise
    print('模型安装完成：'+name,flush=True)
    # Retain verified model files, remove archive to save disk space.
    archive.unlink(missing_ok=True)

def ollama_cli():
    candidates=[shutil.which('ollama'),'/Applications/Ollama.app/Contents/Resources/ollama','/usr/local/bin/ollama',str(Path(os.environ.get('LOCALAPPDATA',''))/'Programs'/'Ollama'/'ollama.exe')]
    return next((p for p in candidates if p and Path(p).is_file()),None)

def reuse_nearby_models():
    """Copy complete models from a nearby older AXI directory, never modify the old copy."""
    candidates=[]
    for parent in (BASE.parent,BASE.parent.parent):
        try:
            if parent == parent.parent:continue
            for child in parent.iterdir():
                if not child.is_dir() or child.is_symlink():continue
                if child.name in ('axi_v260','axi_v261','axi_v262','axi_v263','axi_v264','axi_v265','axi_v266'):candidates.append(child)
                elif any(t in child.name.lower() for t in ('阿蜥','axi','2.6.')):
                    candidates.extend(child/n for n in ('axi_v260','axi_v261','axi_v262','axi_v263','axi_v264','axi_v265','axi_v266') if (child/n).is_dir())
        except OSError:continue
    for _,name in PACKAGES:
        target=ROOT/name
        if ready(name,target):continue
        for old in dict.fromkeys(candidates):
            source=old/'models'/name
            if not ready(name,source):continue
            try:
                ROOT.mkdir(exist_ok=True)
                print('复用附近旧版已安装模型：'+name,flush=True)
                with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
                    copy=Path(tmp)/name;shutil.copytree(source,copy)
                    if not ready(name,copy):continue
                    if target.exists():shutil.rmtree(target)
                    shutil.move(str(copy),str(target))
                break
            except OSError as e:print('旧模型复制未完成，将按正常流程下载：'+str(e),flush=True)

def main():
    cfg=json.loads((BASE/'config.json').read_text(encoding='utf-8'));model=model_name(cfg)
    if '--no-fp32-asr' in sys.argv:cfg.setdefault('local_ai',{})['asr_model']='int8'
    cli=ollama_cli()
    try:models=installed_models()
    except Exception:
        if not cli:
            print('请先安装 Ollama：https://ollama.com/download ，再运行本启动器。');return 1
        print('正在尝试启动本机 Ollama…',flush=True)
        env=dict(os.environ,OLLAMA_HOST='127.0.0.1:11434',OLLAMA_NO_CLOUD='1')
        with (BASE/'ollama_start.log').open('a',encoding='utf-8') as log:
            subprocess.Popen([cli,'serve'],stdin=subprocess.DEVNULL,stdout=log,stderr=log,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0,start_new_session=os.name!='nt')
        for _ in range(20):
            time.sleep(1)
            try:models=installed_models();break
            except Exception:continue
        else:
            print('Ollama 未启动成功，请手动打开 Ollama 后重试；详情见 ollama_start.log。');return 1
    if model not in models:
        print('首次下载聊天模型：'+model,flush=True)
        if not cli:
            print('找不到 Ollama 命令，请重新安装 Ollama。');return 1
        subprocess.run([cli,'pull',model],check=True,env=dict(os.environ,OLLAMA_HOST='127.0.0.1:11434',OLLAMA_NO_CLOUD='1'))
    reuse_nearby_models()
    for group,name in PACKAGES:download(group,name)
    # 高精度语音识别模型：默认尝试；可用 --no-fp32-asr 跳过（约 900MB）。
    fp32_cfg=json.loads((BASE/'config.json').read_text(encoding='utf-8')).get('local_ai',{}).get('asr_model','auto')
    if fp32_cfg!='int8' and not ready(ASR_FP32_NAME,ROOT/ASR_FP32_NAME):
        print('下载高精度语音识别模型（约 900MB，失败会自动用现有模型）…',flush=True)
        try:download(*ASR_FP32_PACKAGE)
        except Exception as e:
            print('高精度模型下载失败，将继续使用已安装的识别模型：'+str(e)[:120],flush=True)
    print('本地模型文件已准备。之后可断网运行。');return 0

if __name__=='__main__':
    try:sys.exit(main())
    except Exception as e:print('首次安装失败：',e);sys.exit(1)
