"""Consent-driven local setup; never edit undocumented WorkBuddy desktop files."""
import json, os, shutil, sys, tempfile, time, subprocess, tomllib, re
from pathlib import Path
import agent_guide as guide
import task_notify as notify

NAMES={'workbuddy':'WorkBuddy 桌面版','doubao':'豆包工作','codebuddy':'WorkBuddy Code CLI','claude':'Claude Code','codex':'Codex','cursor':'Cursor','other':'其他 Agent'}

def locations(home=None):
    h=Path(home or Path.home())
    cb=Path(os.environ.get('CODEBUDDY_CONFIG_DIR',h/'.codebuddy'))
    candidates=(cb/'.mcp.json',cb/'mcp.json',h/'.codebuddy.json')
    cb_mcp=next((p for p in candidates if p.exists()),candidates[0])
    return {'codebuddy':(cb_mcp,cb/'CODEBUDDY.md'),
            'claude':(h/'.claude.json',h/'.claude'/'CLAUDE.md'),
            'cursor':(h/'.cursor'/'mcp.json',None),
            'codex':(Path(os.environ.get('CODEX_HOME',h/'.codex'))/'config.toml',Path(os.environ.get('CODEX_HOME',h/'.codex'))/'AGENTS.md')}

def detect(home=None):
    h=Path(home or Path.home()); loc=locations(h)
    wb=[h/'Applications'/'WorkBuddy.app',Path('/Applications/WorkBuddy.app'),h/'AppData/Local/Programs/WorkBuddy',h/'AppData/Local/WorkBuddy',h/'.workbuddy']
    out={}
    for k in NAMES:
        if k=='workbuddy':out[k]=any(p.exists() for p in wb)
        elif k=='doubao':out[k]=True
        elif k=='other':out[k]=False
        else:out[k]=bool(shutil.which(k) or loc[k][0].exists() or loc[k][0].parent.is_dir())
    return out

def server(base=guide.BASE,python=None,key=None):
    return {'command':str(python or sys.executable),'args':[str(Path(base).resolve()/'agent_mcp.py')]+(['--agent',key] if key else [])}

def is_axi(value):
    return isinstance(value,dict) and isinstance(value.get('args'),list) and any(isinstance(x,str) and Path(x.replace('\\','/')).name=='agent_mcp.py' for x in value['args'])

def backup(path):
    if path.exists():
        p=path.with_name(path.name+'.axi-backup-'+str(time.time_ns()))
        shutil.copy2(path,p);return p

def atomic_write(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.axi-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='') as f:f.write(text)
        if path.exists():shutil.copymode(path,name)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def merge_json(path,entry):
    path=Path(path);data=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
    if not isinstance(data,dict):raise ValueError('非 JSON 物件，請手動設定')
    servers=data.setdefault('mcpServers',{})
    if not isinstance(servers,dict):raise ValueError('mcpServers 格式不符')
    if 'axi' in servers and not is_axi(servers['axi']):raise ValueError('已有其他同名 axi 服務，不自動覆蓋')
    if all(servers.get('axi',{}).get(k)==v for k,v in entry.items()):return False
    servers['axi']={**servers.get('axi',{}),**entry};backup(path);atomic_write(path,json.dumps(data,ensure_ascii=False,indent=2)+'\n');return True

BEGIN='<!-- AXI-NOTIFY-BEGIN -->';END='<!-- AXI-NOTIFY-END -->'
def merge_rule(path,text):
    path=Path(path);old=path.read_text(encoding='utf-8') if path.exists() else ''
    block=BEGIN+'\n'+text+'\n'+END
    if BEGIN in old or END in old:
        if old.count(BEGIN)!=1 or old.count(END)!=1 or old.index(BEGIN)>old.index(END):raise ValueError('通知規則標記不完整，請手動修正')
        new=old[:old.index(BEGIN)]+block+old[old.index(END)+len(END):]
    else:new=old.rstrip()+'\n\n'+block+'\n'
    if new!=old:backup(path);atomic_write(path,new)

def repair_codex(path,entry):
    raw=path.read_text(encoding='utf-8');before=tomllib.loads(raw)
    old=before.get('mcp_servers',{}).get('axi')
    if not is_axi(old):raise ValueError('既有 axi 不是可辨識的阿蜥服務，不自動覆蓋')
    m=re.search(r'(?m)^\s*\[mcp_servers\.axi\]\s*(?:#.*)?$',raw)
    if not m:raise ValueError('Codex 非標準設定格式，請用進階教學修復')
    end=re.search(r'(?m)^\s*\[',raw[m.end():]);end=m.end()+end.start() if end else len(raw)
    block=raw[m.end():end]
    for key,value in entry.items():
        pattern=r'(?m)^([ \t]*'+key+r'[ \t]*=[ \t]*).*$'
        block,n=re.subn(pattern,lambda x:x[1]+json.dumps(value,ensure_ascii=False),block)
        if n!=1:raise ValueError('Codex 多行或非標準欄位，請用進階教學修復')
    new=raw[:m.end()]+block+raw[end:];expected=before;expected['mcp_servers']['axi'].update(entry)
    if tomllib.loads(new)!=expected:raise ValueError('修復會改動其他欄位，已停止')
    backup(path);atomic_write(path,new)

def install(key,home=None,base=guide.BASE,python=None):
    if key in ('workbuddy','doubao','other'):return '需要客戶端確認：已可複製本機配置與長期通知規則，不會修改未知設定檔。'
    path,rule=locations(home)[key];entry=server(base,python,key)
    if key=='codex':
        data=tomllib.loads(path.read_text(encoding='utf-8')) if path.exists() else {};old=data.get('mcp_servers',{}).get('axi')
        if not isinstance(old,dict) or any(old.get(k)!=v for k,v in entry.items()):
            if old is not None:repair_codex(path,entry)
            else:
                exe=shutil.which('codex')
                if not exe:raise ValueError('找不到 Codex CLI，請使用進階教學。')
                backup(path)
                subprocess.run([exe,'mcp','add','axi','--',entry['command'],*entry['args']],check=True,capture_output=True,timeout=20)
            actual=tomllib.loads(path.read_text(encoding='utf-8')).get('mcp_servers',{}).get('axi',{})
            if any(actual.get(k)!=v for k,v in entry.items()):raise ValueError('Codex 寫入位置未核對成功，請檢查客戶端配置')
    else:merge_json(path,entry)
    agent={'codebuddy':'workbuddy','claude':'claude','codex':'codex','cursor':'other'}[key]
    if rule:merge_rule(rule,guide.routine_prompt(agent))
    return '已配置 MCP'+('及使用者級長期規則' if rule else '；仍需在 Cursor 加入專案規則')+'。請重載 Agent 並完成真實任務驗證。'

def verification_prompt(key,record):
    return (f'請在 {record.get("name",NAMES[key])} 的全新會話中實際呼叫已配置的 MCP 工具 axi_verify，參數為 '+json.dumps({'token':record['token']})+'。這只是連線驗證，不是工作任務；不要使用 axi_notify、終端腳本或自行模擬回執。若找不到工具，請先確認 MCP 管理頁的 axi 已啟用，再建立新會話；仍找不到時請檢查配置中的 agent_mcp.py 路徑及 --agent '+key+'，重新載入 MCP 並建立新會話。收到 queued 後等阿蜥實際舉牌。')

def recovery_prompt(key):
    config_text=_wizard_config_text(key)
    return ('【阿蜥 MCP 工具找不到時的修復步驟】\n'
            '1. 打開 Agent 的 MCP 服務管理頁，找到 axi。確認服務已信任、已啟用，工具清單顯示 3/3。\n'
            '2. 若 MCP 頁面已顯示 3/3，但舊對話說找不到 axi_verify，通常是舊會話尚未載入新工具；關閉舊對話，直接建立全新會話。\n'
            '3. 若全新會話仍找不到，請檢查 axi 配置必須指向本機 agent_mcp.py，且帶有正確 Agent 參數。只修正 axi，不覆蓋其他 MCP。\n'
            '本機應有的配置如下（依 Agent 類型顯示 JSON 或 TOML）：\n'+config_text+'\n'
            '4. 儲存後在 MCP 管理頁重新載入/重啟 axi；關閉所有舊會話，再建立全新會話。\n'
            '5. 回到阿蜥五步驟精靈，確認第 2、3 步，再產生一組新的 15 分鐘驗證碼並貼到新會話。\n'
            '請勿使用終端腳本、axi_notify 或文字模擬代替；必須由 Agent 真正呼叫 axi_verify。')

def assistance(key):
    mapped={'codebuddy':'workbuddy','cursor':'other','doubao':'doubao'}.get(key,key)
    text=guide.assistance_prompt(mapped)
    if key!=mapped:
        text=text.replace(guide.configuration(mapped),json.dumps({'mcpServers':{'axi':server(key=key)}},ensure_ascii=False,indent=2))
        text=text.replace(guide.AGENTS[mapped],NAMES[key])
    return text

def _wizard_record(parent,key):
    root=parent.cfg.setdefault('agent_setup',{}).setdefault('wizard',{})
    return root.setdefault(key,{})

def _wizard_save(parent):
    save=getattr(parent,'_save_agent_setup',None)
    if callable(save):save()

def wizard_ready(record):
    """Step 4 is unavailable until configuration, trust and a fresh session are confirmed."""
    return bool(record.get('configured') and record.get('trusted') and record.get('new_session'))

def _wizard_set(parent,key,**values):
    rec=_wizard_record(parent,key);rec.update(values);_wizard_save(parent);return rec

def _wizard_config_text(key):
    entry=server(key=key)
    if key=='codex':
        return '[mcp_servers.axi]\ncommand = '+json.dumps(entry['command'])+'\nargs = '+json.dumps(entry['args'],ensure_ascii=False)+'\n'
    return json.dumps({'mcpServers':{'axi':entry}},ensure_ascii=False,indent=2)


GRAY='#9aa0a6';AMBER='#e6a23c';GREEN='#2fb344';RED='#e5484d'

def doubao_form(key='doubao'):
    """Field-by-field values for Doubao Work's 'new custom connector' (STDIO) dialog."""
    entry=server(key=key)
    args=' '.join(('"'+a+'"') if (' ' in a or '\t' in a) else a for a in entry['args'])
    return ('伺服器名稱：axi\n'
            '傳輸類型：STDIO（連接本機執行的程式）\n'
            '運行命令：'+entry['command']+'\n'
            '參數：'+args+'\n'
            '環境變數：留空\n')


def _manual(key):
    """Agents configured inside their own UI; we never touch undocumented files."""
    return key in ('workbuddy','doubao','other')


def show(parent,first=False):
    """One-choice, self-verifying wizard.

    The user only picks an Agent and presses one button. Every light is driven by a
    program-side check: a real stdio probe for the 3 tools, the configuration that was
    actually produced, and the Agent's real axi_verify receipt. A failing light turns
    red and carries the one action that fixes it; nothing is self-reported.
    """
    import html
    from PySide6.QtCore import Qt,QTimer
    from PySide6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,
                                   QPlainTextEdit,QPushButton,QProgressBar,QFrame,QCheckBox)

    home=Path.home()
    setup=parent.cfg.setdefault('agent_setup',{})
    start=setup.get('agent') if setup.get('agent') in NAMES else 'workbuddy'
    q=QDialog(parent)
    # 桌宠主窗口强制置顶(WindowStaysOnTopHint)，若不置顶此对话框就会被它盖住，
    # 导致右下角「關閉」按钮点不到（标题栏叉叉露在外面才点得到）。这里把对话框
    # 提到同一置顶层并激活，保证四个角和按钮都可点击。
    q.setWindowFlags(q.windowFlags() | Qt.WindowStaysOnTopHint)
    q.setWindowTitle('阿蜥｜首次連動' if first else '阿蜥｜一鍵連動中心')
    q.resize(880,760)
    v=QVBoxLayout(q)

    title=QLabel('<b>只選一個 Agent，按一下開始；其他交給阿蜥。</b><br>'
                 '每一步由程式自己判定：通過亮綠燈，沒通過亮紅燈並給出下一步該點哪裡。不需要你回報「我看到綠燈了」。')
    title.setWordWrap(True);v.addWidget(title)

    top=QHBoxLayout()
    top.addWidget(QLabel('要連動的 Agent'))
    combo=QComboBox();keys=list(NAMES)
    for k in keys:combo.addItem(NAMES[k],k)
    combo.setCurrentIndex(keys.index(start))
    top.addWidget(combo,1)
    go=QPushButton('開始連動');go.setMinimumWidth(120);top.addWidget(go)
    v.addLayout(top)

    bar=QProgressBar();bar.setRange(0,4);bar.setValue(0);bar.setTextVisible(False);v.addWidget(bar)
    summary=QLabel('目前完成 0/4 步');summary.setStyleSheet('color:#555')
    v.addWidget(summary)

    def card(no,name):
        f=QFrame();f.setFrameShape(QFrame.StyledPanel)
        h=QHBoxLayout(f)
        n=QLabel(str(no));n.setFixedWidth(20);h.addWidget(n)
        col=QVBoxLayout();col.setSpacing(2)
        t=QLabel('<b>'+name+'</b>');col.addWidget(t)
        msg=QLabel('待開始');msg.setWordWrap(True);msg.setTextFormat(Qt.RichText);col.addWidget(msg)
        h.addLayout(col,1)
        light=QLabel('●');light.setStyleSheet('color:'+GRAY+';font-size:22px');h.addWidget(light)
        btn=QPushButton();btn.setVisible(False);h.addWidget(btn)
        v.addWidget(f)
        return {'light':light,'msg':msg,'btn':btn}

    c1=card(1,'本機 MCP 服務自檢（程式自動）')
    c2=card(2,'把 axi 接進 Agent（程式產生配置）')
    c3=card(3,'Agent 真實回執（程式監聽，不需你回報）')
    c4=card(4,'阿蜥舉牌收尾（程式確認牌面已繪製）')

    preview=QPlainTextEdit();preview.setReadOnly(True);preview.setMaximumHeight(150);preview.setVisible(False)
    v.addWidget(preview)
    toggle=QCheckBox('顯示要貼進 Agent 的配置內容');v.addWidget(toggle)

    bottom=QHBoxLayout()
    diag=QPushButton('通知收件診斷');assist=QPushButton('複製「請 Agent 協助」全文');close=QPushButton('關閉')
    for b in (diag,assist):bottom.addWidget(b)
    bottom.addStretch(1);bottom.addWidget(close);v.addLayout(bottom)

    st={'key':combo.currentData(),'l1':None,'l2':False,'l3':False,'l4':False,
        'deadline':0,'token':'','manual':False,'waiting':False}
    timer=QTimer(q);timer.setInterval(700);timer.start()

    def paint(c,color,text):
        c['light'].setStyleSheet('color:'+color+';font-size:22px')
        c['msg'].setText(text)

    def bump():
        done=sum(bool(st[k]) for k in ('l1','l2','l3','l4'))
        bar.setValue(done)
        summary.setText('目前完成 %d/4 步'%done+(('　連動完成，視窗即將自動關閉。') if done==4 else ''))
        if done==4 and not getattr(q,'_auto_close_scheduled',False):
            # 联动完成后自动关闭向导，让用户无需手动去关。
            # 延迟 2.2 秒：先让四盏绿灯和「連動完成」文字可见，再关闭窗口，
            # 关闭后模态窗口不再阻挡阿蜥在桌面实际举牌显示。
            q._auto_close_scheduled=True
            QTimer.singleShot(2200,q.accept)

    def reset(key):
        st.update(key=key,l1=None,l2=False,l3=False,l4=False,deadline=0,token='',manual=_manual(key),waiting=False)
        for c in (c1,c2,c3,c4):paint(c,GRAY,'待開始');c['btn'].setVisible(False)
        preview.setPlainText('');bump()

    def probe():
        key=st['key']
        paint(c1,AMBER,'正在啟動本機 axi 服務並讀取工具清單…')
        QApplication.processEvents()
        try:
            guide.probe(agent=key)
            st['l1']=True
            paint(c1,GREEN,'綠燈：本機服務正常，3/3 工具可用（axi_notify、axi_deleted、axi_verify）。')
        except Exception as exc:
            st['l1']=False
            reason=str(exc) or exc.__class__.__name__
            paint(c1,RED,'紅燈：本機服務起不來。<br>原因：'+html.escape(reason[:220])+
                  '<br>要做的只有一件事：按右邊「重試」；仍紅就按「複製協助全文」交給你的 Agent 修。')
            c1['btn'].setText('重試');c1['btn'].setVisible(True)
        bump();return st['l1']

    def configured():
        key=st['key'];name=NAMES[key]
        if _manual(key):
            text=doubao_form(key) if key=='doubao' else _wizard_config_text(key)
            QApplication.clipboard().setText(text);preview.setPlainText(text)
            st['l2']=True
            how=('豆包工作：左側「技能·連接器·夥伴」→ 插件 → 右上「+ 添加」→「新建自定義連接器」→ 傳輸類型選 STDIO，'
                 '把命令與參數貼上（環境變數留空）→ 儲存 → 啟用 → 點名稱確認「包含的操作」有 3 個工具。'
                 ) if key=='doubao' else ('在 '+name+' 的 MCP／連接器管理頁新增 axi（stdio），貼上已複製的配置，儲存並啟用。')
            paint(c2,GREEN,'綠燈：配置已產生並複製到剪貼簿。<br>'+how)
        else:
            target,rule=locations(home)[key]
            try:
                already=False
                if target.exists():
                    raw=target.read_text(encoding='utf-8')
                    already=is_axi(raw)
                if already:
                    st['l2']=True
                    paint(c2,GREEN,'綠燈：偵測到既有 axi 設定，未重複寫入。<br>'+html.escape(str(target)))
                else:
                    note=install(key)
                    st['l2']=True
                    paint(c2,GREEN,'綠燈：已寫入 '+html.escape(str(target))+'。<br>'+html.escape(note))
            except Exception as exc:
                st['l2']=False
                paint(c2,RED,'紅燈：配置沒寫進去。<br>原因：'+html.escape((str(exc) or exc.__class__.__name__)[:220])+
                      '<br>按右邊「重試寫入」；或改用「複製協助全文」讓 Agent 自己接。')
                c2['btn'].setText('重試寫入');c2['btn'].setVisible(True)
        preview.setPlainText((doubao_form(key) if key=='doubao' else _wizard_config_text(key)))
        bump();return st['l2']

    def begin_verify():
        key=st['key']
        notify.reset_verification(key)
        record=notify.start_verification(key,name=NAMES[key])
        st['token']=record['token'];st['waiting']=True;st['deadline']=time.time()+180
        QApplication.clipboard().setText(verification_prompt(key,record))
        paint(c3,AMBER,'等待中：驗證指令已複製。貼進 '+NAMES[key]+' 的<u>新對話</u>送出即可，這裡會自己變綠（180 秒）。')
        c3['btn'].setText('重新產生驗證碼');c3['btn'].setVisible(True)
        bump()

    def start():
        reset(combo.currentData())
        setup['agent']=st['key'];_wizard_save(parent)
        timer.start()
        if not probe():return
        if not configured():return
        if _manual(st['key']):
            paint(c3,GRAY,'還沒開始。按這一步右邊的「複製驗證指令」，貼進對話送出就自動檢測。')
            c3['btn'].setText('複製驗證指令');c3['btn'].setVisible(True)
        else:
            begin_verify()

    def tick():
        if not st['l1'] or not st['key']:return
        key=st['key']
        label=notify.verification_state(key)
        if label.startswith('已驗證'):
            if not st['l3']:
                paint(c3,GREEN,'綠燈：已收到 '+NAMES[key]+' 的真實回執。')
            st['l3']=True;st['l4']=True;st['waiting']=False
            paint(c4,GREEN,'綠燈：阿蜥已舉牌並畫完牌面。連動完成，之後所有任務通知都會走這條路。')
            bump();return
        if label.startswith('已收到'):
            st['l3']=True;st['waiting']=False
            paint(c3,GREEN,'綠燈：已收到 '+NAMES[key]+' 的真實回執（不是自報）。')
            paint(c4,AMBER,'阿蜥正在舉牌…');bump();return
        if st['waiting'] and time.time()>st['deadline']:
            st['waiting']=False;st['l3']=False
            paint(c3,RED,'紅燈：180 秒內沒收到回執。<br>依序只做這三件事：① 確認剛才那條訊息真的送出了；'
                  '② 在 Agent 的 MCP 頁確認 axi 是「已啟用」且工具 3/3；③ 關掉舊對話，開全新對話再貼一次。'
                  '<br>按右邊「重新產生驗證碼」即可重來。')
            c3['btn'].setText('重新產生驗證碼');c3['btn'].setVisible(True);bump()

    def on_go():start()

    def on_agent():
        if st['key']==combo.currentData():return
        reset(combo.currentData());setup['agent']=st['key'];_wizard_save(parent)

    c1['btn'].clicked.connect(lambda:(probe() and configured()))
    c2['btn'].clicked.connect(configured)
    c3['btn'].clicked.connect(begin_verify)
    go.clicked.connect(on_go)
    combo.currentIndexChanged.connect(lambda _i:on_agent())
    toggle.toggled.connect(lambda on:preview.setVisible(on))
    diag.clicked.connect(lambda:guide.show_diagnostics(parent))
    assist.clicked.connect(lambda:QApplication.clipboard().setText(assistance(st['key'])))
    close.clicked.connect(q.accept)
    timer.timeout.connect(tick)

    reset(start)
    q.finished.connect(timer.stop)
    QTimer.singleShot(400,start)
    q.show();q.raise_();q.activateWindow()
    q.exec()
