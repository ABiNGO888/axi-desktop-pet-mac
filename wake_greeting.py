import random
GREETINGS=("干嘛呀？", "找我吗？", "什么事呀？", "嘿嘿，我在呢！", "叫我干嘛呀？", "来啦！", "有什么好玩的呀？", "嗯哼，我听着呢！")

def choose_greeting(previous=None, chooser=random.choice):
    return chooser(tuple(s for s in GREETINGS if s!=previous))
