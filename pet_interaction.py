"""Local head-click wake gate and explicit, bounded voice worker (no Qt dependency)."""
import queue
import threading

class WakeGate:
    def __init__(self, seconds=3.0):
        self.seconds=float(seconds)
        self.deadline=None

    def reset(self):
        self.deadline=None

    def pending(self, now):
        if self.deadline is not None and now>self.deadline:
            self.reset()
        return self.deadline is not None

    def click(self, now):
        if self.pending(now):
            self.reset()
            return 'start'
        self.deadline=now+self.seconds
        return 'attention'

class VoiceSession:
    def __init__(self, runner, key, persona, voice, seconds):
        self.events=queue.Queue()
        self.stop=threading.Event()
        def job():
            try:
                runner(key,persona,voice,seconds,self.stop,self.events)
            except Exception as err:
                # Never expose exception contents (potential credentials).
                self.events.put(('error','语音启动失败：'+type(err).__name__))
            finally:
                self.stop.set()
                self.events.put(('worker_done',None))
        self.thread=threading.Thread(target=job,daemon=True,name='axi-head-voice')
        self.thread.start()

    def cancel(self):
        self.stop.set()

    def drain(self, limit=300):
        for _ in range(limit):
            try: yield self.events.get_nowait()
            except queue.Empty: return


def caption_content(now,notice,notice_until,voice_active,greeting_until,wake_pending):
    """Only intentional messages; voice-level and transport statuses stay internal."""
    if notice and now<notice_until:return notice,"bubble"
    if voice_active:
        return ("找我吗？","bubble") if now<greeting_until else ("","")
    if wake_pending:return "？","plain"
    return "",""
