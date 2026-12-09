"""Local Agent setup guide; generated paths always refer to this installation."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import task_notify

BASE = Path(__file__).resolve().parent
AGENTS = {'workbuddy':'WorkBuddy', 'doubao':'豆包工作', 'claude':'Claude Code', 'codex':'Codex', 'other':'其他 Agent'}


def shell_command(parts, windows=None):
    if windows is None:
        windows = os.name == 'nt'
    if windows:
        return '& ' + ' '.join("'" + str(p).replace("'", "''") + "'" for p in parts)
    return shlex.join([str(p) for p in parts])


def configuration(agent, python=None, base=BASE, windows=None):
    python = python or sys.executable
    script = str(Path(base) / 'agent_mcp.py')
    args=[script,'--agent',agent]
    if agent == 'claude':
        return shell_command(['claude','mcp','add','--transport','stdio','--scope','user','axi','--',python,*args], windows)
    if agent == 'codex':
        return shell_command(['codex','mcp','add','axi','--',python,*args], windows)
    if agent == 'doubao':
        return json.dumps({'server_name':'axi','transport':'STDIO','command':python,'args':args,'env':{}},ensure_ascii=False,indent=2)
    return json.dumps({'mcpServers': {'axi': {'command':python,'args':args}}}, ensure_ascii=False, indent=2)


def script_command(agent, python=None, base=BASE, windows=None):
    return shell_command([python or sys.executable, str(Path(base) / 'task_notify.py'), 'completed', '--source', AGENTS[agent], '--title','連動測試','--text','本機通知測試'], windows)


def test_prompt(agent):
    return f'請呼叫已配置的 axi_notify 工具，status 為 completed，source 為 {AGENTS[agent]}，title 為整理測試報告，text 為「一般通知測試」。這只是一般通知測試，不代表實際工作已完成或連線已驗證；正式驗證請使用一鍵連動中心的 axi_verify 專屬指令。請回報工具結果（含 ID、mailbox、任務名稱及 desktop 狀態）。'


def routine_prompt(agent):
    return (f'【阿蜥任務通知・長期規則】每次真正的工作任務完成、失敗或需要使用者確認時，在最終回覆或等待之前主動呼叫 axi_notify，不必等我再提醒。'
            f'source 填 {AGENTS[agent]}，status 分別為 completed / failed / needs_confirmation；title 必須填實際任務名稱（例如整理11月銷售報告，不可只填任務完成），text 可填簡短補充，summary 可填必要摘要。'
            '收到 queued 回執才算發送成功；若失敗，說明錯誤，不要聲稱已通知。每個狀態只通知一次；普通聊天、子步驟結束不算整項工作完成。不要傳密碼、客戶資料或其他敏感內容。若已啟用同一事件的自動 Hook，勿重複發送。只有使用者授權的文件/檔案刪除已實際成功後，才可呼叫 axi_deleted(target_type=\"file\", success=true, user_authorized=true) 播放紙團動畫；絕不可因 Backspace/Delete 按鍵、刪除文字、取消打字、刪除聊天內容、移除清單項目或刪除失敗而呼叫。此工具只播放動畫，不執行刪除，也不傳檔名、路徑或內容。')



def persistence_instructions(agent):
    common = '將下方「任務通知規則」貼到 Agent 的長期指令並儲存，不是只貼在一次聊天裡。若只支援專案規則，每個專案都需要設定。'
    places = {
        'workbuddy': 'WorkBuddy 桌面版：左側「項目／專案」→ 專案配置 →「指令」，追加下方規則，儲存，並在該專案內開新任務。確認專案允許 axi 連接器。專案以外的任務不保證繼承；有使用者級長期規則時可另設。沒有入口就使用下方協助指令。',
        'claude': 'Claude Code：可將規則加入使用者 ~/.claude/CLAUDE.md（跨專案）或專案 CLAUDE.md；保留既有內容。',
        'codex': 'Codex：可將規則加入使用者 ~/.codex/AGENTS.md（跨專案）或專案 AGENTS.md；保留既有內容。',
        'doubao': '豆包工作：左側「技能·連接器·夥伴」→「插件」→ 右上「+ 添加」→「新建自定義連接器」，傳輸類型選 STDIO。建立後必須按「啟用」，再點名稱查看「包含的操作」要出現三個 axi 工具；開關本身不代表工具已載入。之後每個新對話都會帶上此連接器。',
        'other': '其他 Agent：尋找自訂指令、記憶、專案規則或工作流程；不支援持久規則時，每次新工作階段需貼入規則。',
    }
    return common+'\n'+places[agent]


def assistance_prompt(agent):
    return (f'我已安裝阿蜥桌寵，請協助我在本機 {AGENTS[agent]} 接入 axi MCP（stdio）。'
            '請先檢查你的客戶端是否支援本地 MCP、長期指令或任務 Hook；若無法存取我的電腦，請提供我可以自行操作的步驟。'
            '以下是阿蜥依本機路徑生成的配置，請不要覆蓋其他服務；修改前請先告知並取得我的同意。\n'
            +configuration(agent)+'\n接通後請協助儲存以下長期規則：\n'+routine_prompt(agent)
            +'\n最後請執行以下測試並告知我是否需要在 Agent 內授權。\n'+test_prompt(agent)
            +'\n若不支援 MCP 但能執行本地指令，可以用此測試腳本：\n'+script_command(agent)
            +'\n不要將普通回答結束視為任務完成；不要宣稱已連動；正式驗證須回到阿蜥一鍵連動中心使用 axi_verify。請核對工具回執的 mailbox 與阿蜥通知收件診斷的資料夾相同，並告知長期規則作用範圍。')

def probe(python=None, base=BASE, agent=None):
    """Check this package's stdio tool discovery, not an external Agent connection.
    Pass agent to verify that the agent-bound server exposes axi_verify as well.
    """
    if agent is not None and agent not in task_notify.AGENT_NAMES:
        raise ValueError("unknown Agent key")
    reqs = [{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'axi-local-check','version':'1'}}}, {'jsonrpc':'2.0','method':'notifications/initialized'}, {'jsonrpc':'2.0','id':2,'method':'tools/list'}]
    cmd=[python or sys.executable, str(Path(base)/'agent_mcp.py')] + (['--agent',agent] if agent else [])
    proc = subprocess.run(cmd,input='\n'.join(json.dumps(r) for r in reqs)+'\n',encoding='utf-8',capture_output=True,timeout=5,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
    replies = {r['id']:r for r in (json.loads(line) for line in proc.stdout.splitlines())}
    tools={t['name'] for t in replies[2]['result']['tools']}
    required={'axi_notify','axi_deleted'} | ({'axi_verify'} if agent else set())
    if replies[1]['result']['serverInfo']['name'] != 'axi-desktop-pet' or not required.issubset(tools):
        missing=', '.join(sorted(required-tools))
        raise RuntimeError('本機 MCP 工具清單不完整：'+(missing or 'serverInfo 不符'))
    return True


def instructions(agent):
    if agent == 'workbuddy':
        return '1. 開啟 WorkBuddy，確認執行位置是「這台電腦」而非雲電腦，進入「連接器 / MCP」管理，選擇自訂連接器或 Add MCP。\n2. 複製下方 JSON，加入 axi 服務，使用本機 stdio 模式。已有其他服務時只合併 axi 項，不要覆蓋。儲存並重新載入。'
    if agent == 'doubao':
        return ('1. 開啟豆包工作客戶端（必須用「本地電腦」，自訂連接器只在本地電腦可用）。\n'
                '2. 左側「技能 · 連接器 · 夥伴」→「插件」→ 右上「+ 添加」→「新建自定義連接器」。\n'
                '3. 伺服器名稱填 axi，傳輸類型選 STDIO，運行命令與參數照下方填入，環境變數留空，儲存。\n'
                '4. 在連接器列表按「啟用」，再點 axi 查看「包含的操作」：要看到 axi_notify、axi_deleted、axi_verify 三個工具才代表載入成功。\n'
                '5. 回阿蜥按「開始連動」，把複製到的驗證指令貼進豆包的新對話送出。')
    if agent in ('claude','codex'):
        return f'1. 確定本機已安裝 {AGENTS[agent]} CLI。Windows 開啟 PowerShell，Mac 開啟終端機。\n2. 複製並執行下方指令，再執行 '+('claude mcp list' if agent=='claude' else 'codex mcp list')+' 檢查 axi；重新開啟 Agent 工作階段。若已有 axi，先在 Agent 中確認或更新舊設定，不要重複新增。'
    return '1. 在本機 Agent 的設定中找到自訂 MCP 服務，選擇 stdio（本地命令）。\n2. 合併下方 JSON；如果介面分開要求 command 與 args，填入對應欄位。若不支援 MCP，但可執行本機指令，改用下方腳本。'


def hook_configuration(python=None,base=BASE):
    # WorkBuddy Code CLI uses Git Bash on Windows, POSIX shell on Mac.
    cmd=shlex.join([str(python or sys.executable),str(Path(base)/'agent_hook.py')])
    return json.dumps({'hooks':{'TaskCompleted':[{'hooks':[{'type':'command','command':cmd,'timeout':10}]}]}},ensure_ascii=False,indent=2)

def show_diagnostics(parent):
    from PySide6.QtWidgets import QApplication,QDialog,QVBoxLayout,QPlainTextEdit,QPushButton,QDialogButtonBox
    d=QDialog(parent);d.setWindowTitle('阿蜥｜通知收件診斷');d.resize(680,400);v=QVBoxLayout(d)
    box=QPlainTextEdit();box.setReadOnly(True);v.addWidget(box)
    def refresh():
        lines=['目前執行版本：V2.6.17','安裝位置：'+str(BASE),'Python：'+sys.executable,task_notify.diagnostics(parent.cfg.get('agent_notifications',{})), '目前舉牌：'+str(getattr(parent,'_task_text','') if getattr(parent,'_task_active',False) else '無'),'未收到：請檢查 Agent 實際工具呼叫及回執 mailbox。收到未顯示：檢查來源、狀態、舊牌及語音對話。']
        box.setPlainText('\n'.join(lines))
    for label,cb in [('重新整理',refresh),('複製診斷紀錄',lambda:QApplication.clipboard().setText(box.toPlainText()))]:
        b=QPushButton(label);b.clicked.connect(cb);v.addWidget(b)
    b=QDialogButtonBox(QDialogButtonBox.Close);b.rejected.connect(d.reject);v.addWidget(b);refresh();d.exec()


def show(parent):
    from PySide6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QPlainTextEdit,QPushButton,QScrollArea,QWidget,QDialogButtonBox)
    from PySide6.QtCore import Qt
    d=QDialog(parent);d.setWindowTitle('阿蜥｜本地 Agent 連動教學');d.resize(690,650)
    outer=QVBoxLayout(d)
    header=QLabel('完整教學：選擇 Agent → 配置 → 測試 → 儲存規則 → 日常驗證');outer.addWidget(header)
    agent=QComboBox()
    for key,name in AGENTS.items():agent.addItem(name,key)
    outer.addWidget(agent)
    scroll=QScrollArea();scroll.setWidgetResizable(True);outer.addWidget(scroll)
    content=QWidget();scroll.setWidget(content);v=QVBoxLayout(content)
    def label(text):
        obj=QLabel(text);obj.setWordWrap(True);obj.setTextFormat(Qt.PlainText);v.addWidget(obj);return obj
    def copy_field(title,height):
        label(title);box=QPlainTextEdit();box.setReadOnly(True);box.setFixedHeight(height);v.addWidget(box)
        b=QPushButton('複製'+title);b.clicked.connect(lambda:QApplication.clipboard().setText(box.toPlainText()));v.addWidget(b);return box
    steps=label('');config=copy_field('連線配置',125)
    label('3. 在阿蜥「連動設定」勾選相應來源及完成狀態並儲存。回到 Agent，貼上下方測試指令；這是一般通知測試，不會標記連線成功。正式驗證請回到一鍵連動中心。若工具需授權，請在 Agent 內確認。')
    prompt=copy_field('Agent 測試指令',85)
    persistent=label('')
    routine=copy_field('任務通知規則',100)
    label('5. 儲存規則後開啟新的 Agent 工作階段，確認 axi_notify 仍可使用，請它完成一項無風險的小任務，觀察是否依真實完成狀態主動舉牌，而不是再貼測試指令。沒有持久規則或平台 Hook 時，不保證每次自動通知。若失敗，檢查規則作用範圍、工具授權及連線路徑。')
    label('不熟悉設定？複製下方完整協助指令，貼給你自己的 Agent，請它指引你完成本機配置及長期通知規則。')
    assistance=copy_field('請自己的 Agent 協助設定',145)
    label('備援方式：如果 Agent 能執行本地指令但沒有 MCP，使用此腳本。這是測試完成通知；正式使用時請依真實狀態改為 completed / needs_confirmation / failed。')
    script=copy_field('本地通知腳本',90)
    hook_label=label('進階：WorkBuddy Code CLI v1.16+ 支援 TaskCompleted Hook（Beta）。僅限確認支援此事件的 CLI，不能當作一般 WorkBuddy 桌面版的接口。合併下方配置到實際使用的 settings.json（預設 ~/.codebuddy/settings.json），再於 /hooks 審核啟用；不要覆蓋原設定。只用於真正的任務事件；若事件沒有任務名稱，腳本不發送，避免假通知。同一事件勿與 MCP 長期規則重複使用。')
    hook=copy_field('WorkBuddy Code CLI Hook 配置',120);hook.setPlainText(hook_configuration())
    diag=QPushButton('通知收件診斷 / 複製紀錄');diag.clicked.connect(lambda:show_diagnostics(parent));v.addWidget(diag)
    label('排查：保持阿蜥執行；若未舉牌，確認來源及狀態未被停用、沒有等待收牌的舊通知，且目前不是語音對話。移動或升級安裝資料夾後，必須更新 Agent 中原有 axi 配置並重載服務，舊服務可能仍向舊版資料夾寫入。用收件診斷比對 Agent 工具回執的 mailbox。desktop: not observed 表示這個資料夾近期沒有桌寵執行訊號，可能是舊路徑、未開啟或暫時忙碌；active 也不等於已舉牌。雲端 Agent 必須具備本機工具橋接。本教學不會修改外部 Agent 設定。')
    status=QLabel('尚未測試；本機自檢不代表外部 Agent 已連線。');status.setWordWrap(True);status.setTextFormat(Qt.PlainText);outer.addWidget(status)
    row=QHBoxLayout();outer.addLayout(row)
    check=QPushButton('本機 MCP 自檢');row.addWidget(check)
    test=QPushButton('本機測試舉牌');row.addWidget(test)
    def refresh():
        key=agent.currentData();steps.setText(instructions(key));config.setPlainText(configuration(key));prompt.setPlainText(test_prompt(key));routine.setPlainText(routine_prompt(key));persistent.setText("4. 設定日後自動通知：\n"+persistence_instructions(key));assistance.setPlainText(assistance_prompt(key));script.setPlainText(script_command(key));status.setText('尚未測試此 Agent；本機自檢不代表外部 Agent 已連線。')
    def self_check():
        try:probe(agent=agent.currentData());status.setText('本機 MCP 自檢成功：所選 Agent 的本機服務可提供 axi_notify、axi_deleted、axi_verify。這不代表外部 Agent 已載入；仍需在新會話實際呼叫。')
        except Exception as e:status.setText('本機 MCP 自檢失敗：'+str(e))
    def local_test():
        source=AGENTS[agent.currentData()];settings=parent.cfg.get('agent_notifications',{})
        if not task_notify.accepted({'source':source,'status':'completed'},settings):
            status.setText('完成狀態或此來源已關閉，請先儲存連動設定再測試。');return
        try:
            task_notify.publish(source=source,title='本機舉牌測試',text='本機通知測試');status.setText('已加入本機通知佇列，關閉教學查看阿蜥舉牌。此測試不經外部 Agent。')
        except OSError as e:status.setText('本機寫入失敗：'+str(e))
    agent.currentIndexChanged.connect(refresh);check.clicked.connect(self_check);test.clicked.connect(local_test)
    buttons=QDialogButtonBox(QDialogButtonBox.Close);buttons.rejected.connect(d.reject);outer.addWidget(buttons)
    refresh();d.exec()
