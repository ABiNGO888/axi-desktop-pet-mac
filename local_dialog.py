"""Local text chat, daily lookup and model settings; UI updates on Qt thread."""
import queue, threading
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QComboBox,QPushButton,QTextEdit,QLineEdit,QDoubleSpinBox,QCheckBox
from local_ai import MODELS,model_name,chat,installed_models
from language_policy import LanguageSession,preferred_locale,strong_detection,HAN,KANA,HANGUL

class LocalDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent);self.setWindowTitle('阿蜥 V2.6.8 · 免费本地 AI');self.resize(480,580);self.cfg=parent.cfg;self.history=[];self.events=queue.Queue();self.policy=LanguageSession(preferred_locale(self.cfg))
        l=QVBoxLayout(self);l.addWidget(QLabel('本地对话 · 不使用 API Key · 不上传录音'))
        self.model=QComboBox();self.model.addItem('轻量（0.5B，普通电脑）',MODELS[0]);self.model.addItem('增强（1.5B，推荐，较慢）',MODELS[1]);self.model.setCurrentIndex(MODELS.index(model_name(self.cfg)));l.addWidget(self.model)
        self.tip=QLabel('更换模型后，退出桌宠并重新运行启动脚本下载。');self.tip.setWordWrap(True);l.addWidget(self.tip)
        self.model.currentIndexChanged.connect(self.save)
        l.addWidget(QLabel("默认对话语言（每次会话开始时）"))
        self.lang=QComboBox();self.lang.addItem("跟随系统语言（默认）","system");self.lang.addItem("中文（简体）","zh_CN");self.lang.addItem("中文（繁體）","zh_TW");self.lang.addItem("English","en_US");self.lang.setCurrentIndex(max(0,self.lang.findData(self.cfg.get("local_ai",{}).get("language","system"))));l.addWidget(self.lang);self.lang.currentIndexChanged.connect(self.change_language)
        l.addWidget(QLabel('对话录音灵敏度阈值（越小越灵敏，非唤醒词阈值）'))
        self.threshold=QDoubleSpinBox();self.threshold.setDecimals(3);self.threshold.setRange(.002,.100);self.threshold.setSingleStep(.002);self.threshold.setValue(self.cfg.get('local_ai',{}).get('threshold',.006));l.addWidget(self.threshold);self.threshold.valueChanged.connect(self.save)
        self.net=QCheckBox('允許網頁搜尋、天氣、新聞與百科（只傳送查詢詞）');self.net.setChecked(self.cfg.get('daily_lookup',{}).get('enabled',True));l.addWidget(self.net);self.net.toggled.connect(self.save)
        self.city=QLineEdit(self.cfg.get('daily_lookup',{}).get('city',''));self.city.setPlaceholderText('預設天氣城市（可留空）');l.addWidget(self.city);self.city.editingFinished.connect(self.save)
        self.log=QTextEdit();self.log.setReadOnly(True);l.addWidget(self.log)
        self.msg=QLineEdit();self.msg.setPlaceholderText('输入消息…');l.addWidget(self.msg)
        self.send=QPushButton('发送');l.addWidget(self.send);self.send.clicked.connect(self.start);self.msg.returnPressed.connect(self.start)
        self.timer=QTimer(self);self.timer.timeout.connect(self.poll);self.timer.start(80)
    def save(self,*args):
        from main import save_config
        self.cfg.setdefault('local_ai',{}).update(model=self.model.currentData(),threshold=self.threshold.value(),language=self.lang.currentData());self.cfg['daily_lookup']={'enabled':self.net.isChecked(),'city':self.city.text().strip()[:80]};save_config(self.cfg)
    def change_language(self,*args):
        self.save();self.policy=LanguageSession(preferred_locale(self.cfg));self.history.clear()
    def start(self):
        text=self.msg.text().strip()
        if not text or not self.send.isEnabled():return
        model=self.model.currentData();settings={'enabled':self.net.isChecked(),'city':self.city.text().strip(),'sources_callback':lambda hits:self.events.put(('sources',hits)), 'sources_clear':lambda:self.events.put(('sources',[]))};self.msg.clear();self.log.append('你：'+text.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;'));self.send.setEnabled(False);self.model.setEnabled(False);self.lang.setEnabled(False)
        def work():
            try:
                detected="ja" if KANA.search(text) else "ko" if HANGUL.search(text) else "zh" if HAN.search(text) else "en"
                previous=self.policy.active;result=self.policy.handle(text,detected)
                if previous!=self.policy.active:self.history.clear()
                if result is None:result=chat(self.history,text,model,settings,language=self.policy.active,language_locale=self.policy.locale)
            except Exception as e:result='本地 AI 不可用：'+str(e)
            self.events.put(result)
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        try:result=self.events.get_nowait()
        except queue.Empty:return
        if isinstance(result,tuple) and result[0]=='sources':
            from html import escape
            self.parent()._last_web_sources=list(result[1])
            if result[1]:self.log.append('網路來源：'+'；'.join(escape(h.title)+' ('+escape(h.url)+')' for h in result[1]))
            return
        self.log.append('阿蜥：'+result.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;'));self.send.setEnabled(True);self.model.setEnabled(True);self.lang.setEnabled(True)
