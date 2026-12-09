"""User-facing local Agent settings; no connection is claimed by a checkbox."""
from pathlib import Path
import json,sys
import task_notify

def edit(parent):
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QLabel,QLineEdit,QCheckBox,QComboBox,QPushButton,QDialogButtonBox,QPlainTextEdit)
    from PySide6.QtCore import Qt
    d=QDialog(parent);d.setWindowTitle('AI Agent 任務連動');d.resize(570,490);v=QVBoxLayout(d)
    cfg=parent.cfg.get('agent_notifications',{});v.addWidget(QLabel('本地通知接口已可使用；Agent 仍需設定 MCP 或執行通知腳本。'))
    f=QFormLayout();v.addLayout(f);enabled={};labels={};sources={}
    for key,label in task_notify.DEFAULTS.items():
        enabled[key]=QCheckBox('接收');enabled[key].setChecked(cfg.get('statuses',{}).get(key,True));f.addRow(label,enabled[key]);labels[key]=QLineEdit(cfg.get('labels',{}).get(key,label));labels[key].setMaxLength(120);f.addRow('牌面文字',labels[key])
    for key,label in [('workbuddy','WorkBuddy'),('claude','Claude Code'),('codex','Codex'),('other','其他 Agent')]:
        sources[key]=QCheckBox('接收通知');sources[key].setChecked(cfg.get('sources',{}).get(key,True));f.addRow(label,sources[key])
    voice=QCheckBox('播放語音提醒');voice.setChecked(cfg.get('voice',True));v.addWidget(voice)
    hold=QComboBox();hold.addItem('點擊收牌',0);hold.addItem('10 秒自動收牌',10);hold.addItem('30 秒自動收牌',30);hold.setCurrentIndex(max(0,hold.findData(cfg.get('hold_seconds',0))));f.addRow('收牌方式',hold)
    from agent_guide import show as show_guide, configuration, show_diagnostics
    guide=QPushButton('連動教學（WorkBuddy / Claude Code / Codex / 其他）');guide.clicked.connect(lambda:show_guide(parent));v.addWidget(guide)
    info=QPlainTextEdit();info.setReadOnly(True);info.setMaximumHeight(100);info.setPlainText(configuration('other'));v.addWidget(QLabel('MCP stdio 設定範例（可複製；依 Agent 格式調整）'));v.addWidget(info)
    diag=QPushButton('通知收件診斷 / 複製紀錄');diag.clicked.connect(lambda:show_diagnostics(parent));v.addWidget(diag)
    test=QPushButton('送出測試通知（使用儲存後的設定）');test.clicked.connect(lambda:task_notify.publish(source='Test',title='測試通知'));v.addWidget(test)
    buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel);buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject);v.addWidget(buttons)
    if d.exec()==QDialog.Accepted:
        return {'statuses':{k:x.isChecked() for k,x in enabled.items()},'sources':{k:x.isChecked() for k,x in sources.items()},'labels':{k:x.text() for k,x in labels.items()},'voice':voice.isChecked(),'hold_seconds':hold.currentData()}
    return None
