"""多 Agent 永久聯動：一次設定，開機自癒，版本升級不用重設。

設計：
1. 所有 Agent 的 mcp 設定一律指向「穩定入口」axi_mcp_stable.py，並帶各自的
   --agent <key>。穩定入口會自動找到目前正在執行的桌寵版本，所以升級/換資料夾
   都不用再改 Agent 的設定。
2. 每次桌寵啟動都靜默執行 autolink()：已正確就不寫入（冪等），指向舊版本路徑
   或缺失的 axi 項目會自動修好；這是「不用每次重設」的關鍵。
3. 支援任意多個 Agent：WorkBuddy、WorkBuddy Code CLI(codebuddy)、Claude Code、
   Codex、Cursor、豆包工作及其他。檔案型 Agent 全自動寫入；豆包是 UI 型連接器，
   產生可複製設定一次貼上即可，之後靠驗證記錄持久保留。
4. 不碰驗證狀態、不覆蓋其他 mcp 服務、寫入前備份。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

import agent_connect as ac

BASE = Path(__file__).resolve().parent


def installed(key, home=None):
    """严格判断 Agent 是否真的装在这台机器：CLI 在 PATH、设定档或应用目录存在。"""
    h = Path(home or Path.home())
    if key == 'workbuddy':
        return ((h / '.workbuddy').exists()
                or (h / 'AppData' / 'Local' / 'Programs' / 'WorkBuddy').exists()
                or (h / 'AppData' / 'Local' / 'WorkBuddy').exists())
    if key == 'codebuddy':
        return (h / '.codebuddy').exists() or bool(shutil.which('codebuddy'))
    if key == 'claude':
        return ((h / '.claude').exists() or (h / '.claude.json').exists()
                or bool(shutil.which('claude')))
    if key == 'codex':
        return (h / '.codex').exists() or bool(shutil.which('codex'))
    if key == 'cursor':
        return (h / '.cursor').exists() or bool(shutil.which('cursor'))
    return False  # doubao / other：UI 型，走手動

# 所有支援的 Agent，順序即儀表板顯示順序
ORDER = ('workbuddy', 'codebuddy', 'claude', 'codex', 'cursor', 'doubao', 'other')
NAMES = {
    'workbuddy': 'WorkBuddy 桌面版',
    'codebuddy': 'WorkBuddy Code CLI',
    'claude': 'Claude Code',
    'codex': 'Codex',
    'cursor': 'Cursor',
    'doubao': '豆包工作',
    'other': '其他 Agent',
}
# 需要手動在 Agent 自己的 UI 貼上設定的類型（沒有可安全寫入的設定檔）
MANUAL = ('doubao', 'other')


def stable_entry():
    """回傳穩定 MCP 入口路徑；找不到時退回本版 agent_mcp.py（獨立包備援）。"""
    for base in (BASE.parent.parent, BASE.parent, BASE):
        p = base / 'axi_mcp_stable.py'
        if p.is_file():
            return p
    return BASE / 'agent_mcp.py'


def _valid_python(cmd):
    if not cmd:
        return False
    name = Path(str(cmd).replace('\\', '/')).name.lower()
    return name.startswith('python') and (Path(cmd).exists() or bool(shutil.which(cmd)))


def _axi_command(path, key):
    if not path or not path.exists():
        return ''
    try:
        if key == 'codex':
            data = tomllib.loads(path.read_text(encoding='utf-8'))
            return data.get('mcp_servers', {}).get('axi', {}).get('command', '')
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        return data.get('mcpServers', {}).get('axi', {}).get('command', '')
    except (OSError, ValueError, TypeError):
        return ''


def resolve_python(key, home=None, python=None):
    """選一個穩定的 Python 路徑，與「誰觸發 autolink」無關：
    1) 明確傳入；2) WorkBuddy 既有 axi 的 python（桌寵正在用的解釋器）；
    3) 本 Agent 既有 python；4) sys.executable。避免開機來回抖動。"""
    if python:
        return str(python)
    h = Path(home or Path.home())
    wb = _axi_command(h / '.workbuddy' / 'mcp.json', 'workbuddy')
    if _valid_python(wb):
        return wb
    cur = _axi_command(config_path(key, h), key)
    if _valid_python(cur):
        return cur
    return sys.executable


def server_entry(key, python=None, home=None):
    return {
        'command': str(python or resolve_python(key, home)),
        'args': [str(stable_entry()), '--agent', key],
    }


def config_path(key, home=None):
    """Agent 的 mcp 設定檔路徑；回傳 None 代表此 Agent 走手動 UI。"""
    h = Path(home or Path.home())
    if key == 'workbuddy':
        return h / '.workbuddy' / 'mcp.json'
    if key in MANUAL:
        return None
    loc = ac.locations(h)
    return loc[key][0] if key in loc else None


def config_text(key, python=None, home=None):
    """給手動 Agent 複製的設定內容。"""
    entry = server_entry(key, python, home)
    if key == 'codex':
        return ('[mcp_servers.axi]\n'
                'command = ' + json.dumps(entry['command']) + '\n'
                'args = ' + json.dumps(entry['args'], ensure_ascii=False) + '\n')
    return json.dumps({'mcpServers': {'axi': entry}}, ensure_ascii=False, indent=2) + '\n'


def doubao_form(python=None, home=None):
    entry = server_entry('doubao', python, home)
    args = ' '.join(('"' + a + '"') if (' ' in a or '\t' in a) else a for a in entry['args'])
    return ('伺服器名稱：axi\n'
            '傳輸類型：STDIO（連接本機執行的程式）\n'
            '運行命令：' + entry['command'] + '\n'
            '參數：' + args + '\n'
            '環境變數：留空\n')


# ---------- 寫入 ----------
def _codex_set(path, entry):
    """在 codex config.toml 新增或修復 [mcp_servers.axi]，不影響其他區段。"""
    path = Path(path)
    raw = path.read_text(encoding='utf-8') if path.exists() else ''
    block = ('[mcp_servers.axi]\n'
             'command = ' + json.dumps(entry['command']) + '\n'
             'args = ' + json.dumps(entry['args'], ensure_ascii=False) + '\n')
    # 移除既有 axi 區段（到下一個 [ 或檔尾），保留其他所有設定與註解。
    section = re.compile(r'(?ms)^\[mcp_servers\.axi\][^\n]*\n.*?(?=^\[|\Z)')
    m = section.search(raw)
    stripped = section.sub('', raw) if m else raw
    new = stripped.rstrip('\n') + '\n\n' + block
    parsed = tomllib.loads(new)
    actual = parsed.get('mcp_servers', {}).get('axi', {})
    if actual.get('command') != entry['command'] or actual.get('args') != entry['args']:
        raise ValueError('codex 寫入未核對成功')
    if new != raw:
        ac.backup(path)
        ac.atomic_write(path, new)
        return True
    return False


def ensure_agent(key, home=None, apply=True, python=None):
    """確保單一 Agent 的 axi 指向穩定入口。回傳狀態字典。"""
    h = Path(home or Path.home())
    entry = server_entry(key, python, h)
    path = config_path(key, h)
    if key in MANUAL:
        text = doubao_form(python, h) if key == 'doubao' else config_text(key, python, h)
        return {'key': key, 'name': NAMES[key], 'status': 'manual',
                'path': None, 'detail': text, 'changed': False}

    is_installed = installed(key, h) or path.exists()
    if not is_installed:
        return {'key': key, 'name': NAMES[key], 'status': 'absent',
                'path': str(path), 'detail': '未偵測到此 Agent，安裝後重開桌寵會自動設定',
                'changed': False}
    try:
        if key == 'codex':
            changed = _codex_set(path, entry) if apply else _codex_probe(path, entry)
        else:
            changed = ac.merge_json(path, entry) if apply else _json_probe(path, entry)
        status = 'repaired' if changed else 'ok'
        detail = '已指向穩定入口（與版本無關）' if not changed else '已修復舊路徑並備份'
        return {'key': key, 'name': NAMES[key], 'status': status,
                'path': str(path), 'detail': detail, 'changed': changed}
    except Exception as exc:
        return {'key': key, 'name': NAMES[key], 'status': 'error',
                'path': str(path), 'detail': (str(exc) or exc.__class__.__name__)[:200],
                'changed': False}


def _json_probe(path, entry):
    if not path.exists():
        return True
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    srv = data.get('mcpServers', {}).get('axi', {}) if isinstance(data, dict) else {}
    return not all(srv.get(k) == v for k, v in entry.items())


def _codex_probe(path, entry):
    if not path.exists():
        return True
    data = tomllib.loads(path.read_text(encoding='utf-8'))
    srv = data.get('mcp_servers', {}).get('axi', {})
    return not (srv.get('command') == entry['command'] and srv.get('args') == entry['args'])


def autolink(home=None, apply=True, keys=None, python=None):
    """開機自癒主入口：冪等确保所有已安裝 Agent 指向穩定入口。"""
    report = {}
    for key in (keys or ORDER):
        report[key] = ensure_agent(key, home=home, apply=apply, python=python)
    return report


def healthy(report):
    """全部已安裝/手動 Agent 都沒有錯誤即視為健康。"""
    return all(r['status'] not in ('error',) for r in report.values())


# ---------- 儀表板 UI ----------
def show(parent, first=False):
    import html
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import (QApplication, QDialog, QVBoxLayout, QHBoxLayout,
                                   QLabel, QPushButton, QPlainTextEdit, QFrame, QCheckBox)

    GRAY, AMBER, GREEN, RED = '#9aa0a6', '#e6a23c', '#2fb344', '#e5484d'
    STATUS_COLOR = {'ok': GREEN, 'repaired': GREEN, 'manual': AMBER,
                    'absent': GRAY, 'error': RED}
    STATUS_TEXT = {'ok': '已連好', 'repaired': '已修復', 'manual': '手動一次',
                   'absent': '未安裝', 'error': '失敗'}

    dlg = QDialog(parent)
    dlg.setWindowTitle('阿蜥｜多 Agent 永久聯動' if not first else '阿蜥｜一次設定，永久生效')
    dlg.resize(760, 620)
    root = QVBoxLayout(dlg)

    head = QLabel('<b>設定一次，以後開機不用再設。</b><br>'
                  '每個 Agent 的連線都指向同一個穩定入口；阿蜥啟動時會自動檢查並修好舊路徑，'
                  '版本升級也不用重設。支援同時連多個 Agent。')
    head.setWordWrap(True)
    root.addWidget(head)

    bar = QHBoxLayout()
    btn_all = QPushButton('一鍵設定全部 Agent')
    btn_all.setMinimumWidth(190)
    btn_refresh = QPushButton('重新檢查')
    btn_adv = QPushButton('進階：單一 Agent 驗證精靈')
    bar.addWidget(btn_all); bar.addWidget(btn_refresh); bar.addWidget(btn_adv); bar.addStretch(1)
    root.addLayout(bar)

    note = QLabel('')
    note.setWordWrap(True)
    root.addWidget(note)

    rows = {}
    for key in ORDER:
        f = QFrame(); f.setFrameShape(QFrame.StyledPanel)
        h = QHBoxLayout(f)
        chk = QCheckBox(); chk.setChecked(True); chk.setEnabled(key not in MANUAL)
        h.addWidget(chk)
        name = QLabel('<b>' + NAMES[key] + '</b>'); name.setMinimumWidth(150); h.addWidget(name)
        light = QLabel('●'); light.setStyleSheet('color:' + GRAY + ';font-size:18px')
        h.addWidget(light)
        state = QLabel('檢查中…'); state.setWordWrap(True); h.addWidget(state, 1)
        copy = QPushButton('複製設定'); copy.setVisible(False); h.addWidget(copy)
        root.addWidget(f)
        rows[key] = {'light': light, 'state': state, 'copy': copy, 'chk': chk, 'text': ''}
        copy.clicked.connect(lambda _c=False, k=key: QApplication.clipboard().setText(rows[k]['text']))

    out = QPlainTextEdit(); out.setReadOnly(True); out.setMaximumHeight(110)
    root.addWidget(out)

    bottom = QHBoxLayout()
    btn_close = QPushButton('關閉')
    bottom.addStretch(1); bottom.addWidget(btn_close)
    root.addLayout(bottom)

    def paint(report):
        changed = []
        for key, r in report.items():
            row = rows[key]
            color = STATUS_COLOR.get(r['status'], GRAY)
            row['light'].setStyleSheet('color:' + color + ';font-size:18px')
            extra = ''
            if r['status'] == 'manual':
                extra = '（在 Agent 的 MCP／連接器管理頁新增 axi，貼上設定，啟用一次即可）'
                row['copy'].setVisible(True)
                row['text'] = r['detail']
            elif r['status'] == 'absent':
                extra = ''
            elif r['status'] == 'error':
                extra = '：' + html.escape(r['detail'])
            else:
                extra = '　' + html.escape(r['path'] or '')
            row['state'].setText(STATUS_TEXT.get(r['status'], r['status']) + extra)
            if r.get('changed'):
                changed.append(NAMES[key])
        note.setText(('已自動設定／修復：<b>' + '、'.join(changed) + '</b>。' if changed else '全部已是最新設定，未改動任何檔案。') +
                     '<br>手動類型（豆包／其他）只需設定一次，之後驗證記錄會保留。')
        return changed

    def run(apply=True):
        keys = [k for k, row in rows.items() if row['chk'].isChecked()] if apply else list(ORDER)
        report = autolink(apply=apply, keys=keys)
        paint(report)
        lines = ['%s：%s' % (NAMES[k], STATUS_TEXT.get(r['status'], r['status']))
                 for k, r in report.items()]
        out.setPlainText('\n'.join(lines))
        if apply:
            parent.cfg.setdefault('agent_setup', {})['seen'] = True
            parent.cfg.setdefault('agent_autolink', {})
            parent.cfg['agent_autolink']['last_run'] = time.time()
            parent.cfg['agent_autolink']['last_report'] = {
                k: {'status': r['status'], 'path': r['path']} for k, r in report.items()}
            if hasattr(parent, '_save_agent_setup'):
                parent._save_agent_setup()

    btn_all.clicked.connect(lambda: run(True))
    btn_refresh.clicked.connect(lambda: run(False))
    btn_adv.clicked.connect(lambda: __import__('agent_connect').show(parent))
    btn_close.clicked.connect(dlg.accept)
    QTimer.singleShot(0, lambda: run(True))
    dlg.exec()
