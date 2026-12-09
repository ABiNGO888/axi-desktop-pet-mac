"""Offline source integrity check; optional installed-runtime diagnosis (no downloads)."""
import argparse, hashlib, http.client, importlib.metadata, importlib.util, json, platform, sys
from pathlib import Path
BASE = Path(__file__).resolve().parent


def check(runtime=False):
    lines = []; failures = 0
    def emit(status, text):
        nonlocal failures
        lines.append(f'[{status}] {text}')
        if status == 'FAIL': failures += 1
    emit('INFO', f'Folder: {BASE}')
    emit('INFO', f'Python: {sys.version.split()[0]} | {platform.system()} {platform.machine()}')
    try:
        manifest = json.loads((BASE/'PACKAGE_MANIFEST.json').read_text(encoding='utf-8'))
        for name, expected in manifest['files'].items():
            p = BASE/name
            if not p.is_file(): emit('FAIL', f'Missing packaged file: {name}'); continue
            actual = hashlib.sha256(p.read_bytes()).hexdigest()
            if actual != expected:
                emit('WARN' if name == 'config.json' else 'FAIL', f'Changed file: {name}')
        emit('INFO', f"Checked {len(manifest['files'])} listed source files (config.json may change normally).")
    except Exception as e: emit('FAIL', f'Manifest could not be checked: {e}')
    for p in sorted(BASE.glob('*.py')):
        try: compile(p.read_bytes(), str(p), 'exec')
        except Exception as e: emit('FAIL', f'Python syntax: {p.name}: {e}')
    if not failures: emit('OK', 'Source files and syntax verified.')
    if runtime:
        if sys.version_info[:2] != (3,11): emit('FAIL', 'Runtime requires 64-bit Python 3.11.')
        if sys.maxsize <= 2**32: emit('FAIL', '64-bit Python is required.')
        for dist, module in [('PySide6','PySide6'),('pynput','pynput'),('Pillow','PIL'),('numpy','numpy'),('opencv-python-headless','cv2'),('scipy','scipy'),('sounddevice','sounddevice'),('sherpa-onnx','sherpa_onnx'),('pypinyin','pypinyin'),('opencc-python-reimplemented','opencc')]:
            try:
                ver = importlib.metadata.version(dist)
                if importlib.util.find_spec(module) is None: raise ImportError(module)
                exact = {'PySide6':'6.12.0','sherpa-onnx':'2.0.3'}.get(dist)
                emit('FAIL' if exact and ver != exact else 'OK', f'{dist} {ver}' + (f' (required {exact})' if exact and ver != exact else ''))
            except Exception as e: emit('FAIL', f'Dependency unavailable: {dist}: {e}')
        models = BASE/'models'
        def required(directory, files):
            for f in files:
                p = directory/f
                if not p.is_file() or p.stat().st_size == 0: emit('FAIL', f'Missing/empty model file: {p.relative_to(BASE)}')
        kws = models/'sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01'
        stem = 'epoch-12-avg-2-chunk-16-left-64'
        required(kws,['tokens.txt'])
        if not any(all((kws/f'{part}-{stem}{suffix}').is_file() and (kws/f'{part}-{stem}{suffix}').stat().st_size > 0 for part in ('encoder','decoder','joiner')) for suffix in ('.int8.onnx','.onnx')):
            emit('FAIL','KWS encoder/decoder/joiner model set missing or incomplete: '+str(kws.relative_to(BASE)))
        required(models/'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17',['model.int8.onnx','tokens.txt'])
        required(models/'vits-melo-tts-zh_en',['model.onnx','tokens.txt','lexicon.txt'])
        conn = None
        try:
            cfg = json.loads((BASE/'config.json').read_text(encoding='utf-8'))
            model = cfg.get('local_ai',{}).get('model','qwen2.5:0.5b')
            if model not in ('qwen2.5:0.5b','qwen2.5:1.5b'): model = 'qwen2.5:0.5b'
            conn = http.client.HTTPConnection('127.0.0.1',11434,timeout=3)
            conn.request('GET','/api/tags'); res = conn.getresponse()
            if res.status != 200: raise RuntimeError(f'HTTP {res.status}')
            names = {m.get('name') for m in json.loads(res.read(2_000_000)).get('models',[])}
            emit('OK' if model in names else 'FAIL', f'Ollama model {model}: '+('installed' if model in names else 'not installed'))
        except Exception as e: emit('FAIL', f'Local Ollama unavailable: {e}')
        finally:
            if conn: conn.close()
        emit('INFO','Runtime check is file/package availability only, not native import, model inference, audio, GUI or internet validation.')
    else: emit('INFO','Runtime not checked. Run with --runtime from the installed .venv for dependency/model checks.')
    emit('INFO', f'Failures: {failures}')
    return lines, failures

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', action='store_true')
    parser.add_argument('--report', action='store_true', help='Write PACKAGE_CHECK_RESULT.txt beside this script')
    args = parser.parse_args(); lines, failures = check(args.runtime)
    report = '\n'.join(lines)+'\n'; print(report, end='')
    if args.report: (BASE/'PACKAGE_CHECK_RESULT.txt').write_text(report,encoding='utf-8')
    sys.exit(1 if failures else 0)
