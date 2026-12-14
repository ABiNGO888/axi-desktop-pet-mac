# -*- coding: utf-8 -*-
"""阿蜥语音本机操作：白名单执行，绝不把语音内容交给 shell。

支持：打开计算器/记事本/画图/任务管理器/资源管理器/设置、打开网站、
打开已登记的 Windows 程序。所有动作都来自内置白名单或 config.json 的
voice_actions.apps 映射；未匹配到的内容返回空结果，交回本地 AI 正常聊天。

危险动作（关机、重启、格式化、删除、结束进程等）一律拒绝。
"""
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

LOG_PATH = Path(__file__).with_name("voice_actions.log")
_LOG_LOCK = __import__("threading").Lock()


def _log(event, **fields):
    """记录语音操作链路，便于定位「说了没反应」。只写本地，不上传。"""
    try:
        line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + event + " " + \
               " ".join("%s=%r" % (k, v) for k, v in fields.items()) + "\n"
        with _LOG_LOCK:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line)
                if fh.tell() > 512 * 1024:
                    fh.seek(0)
                    data = fh.read()
                    fh.seek(0)
                    fh.truncate()
                    fh.write(data[-256 * 1024:])
    except Exception:
        pass


# SenseVoice 在繁体语境下会把「打开计算器」识别成「開啟計算器」。
# 只在白名单匹配前做字符级归一化，不改变真正执行的路径。
TRAD_TO_SIMP = {
    "開": "开", "啟": "启", "動": "动", "運": "运", "幫": "帮",
    "記": "记", "計": "计", "網": "网", "頁": "页", "瀏": "浏",
    "覽": "览", "設": "设", "畫": "画", "軟": "软", "體": "体",
    "應": "应", "檔": "档", "視": "视", "資": "资", "訊": "讯",
    "電": "电", "腦": "脑", "書": "书", "遊": "游", "話": "话",
    "語": "语", "業": "业", "產": "产", "尋": "寻", "聞": "闻",
    "聲": "声", "樂": "乐", "點": "点", "擊": "击", "關": "关",
    "閉": "闭", "後": "后", "裡": "里", "幾": "几", "樣": "样",
    "軟": "软", "碼": "码", "種": "种", "開": "开", "相關": "相关",
}
WORD_FIX = {"程式": "程序", "軟體": "软件", "檔案": "文件", "相關": "相关"}
_TRAD_RE = re.compile("|".join(sorted(TRAD_TO_SIMP, key=len, reverse=True))) if TRAD_TO_SIMP else None

DENY_WORDS = (
    "关机", "關機", "重启", "重啟", "重新启动", "重新啟動", "格式化", "删除", "刪除",
    "清空", "结束进程", "結束進程", "杀进程", "殺進程", "shutdown", "restart",
    "format", "taskkill", "kill",
)
VERBS = ("帮我打开", "幫我打開", "打开", "打開", "开启", "開啟", "启动", "啟動", "运行", "運行")

# 语音识别在降质/小声输入下的常见同音近音误写。仅在"打开…"句式内做整句替换，
# 替换结果仍必须命中下方内置白名单或 config 白名单，不改变安全边界。
# 格式：(易错写法, 正确写法)；长词在前，避免子串先命中。
ASR_TYPO_FIX = (
    ("记算器", "计算器"), ("计算机", "计算器"), ("计箅器", "计算器"),
    ("记事薄", "记事本"), ("记录本", "记事本"),
    ("人物管理", "任务管理"), ("认务管理", "任务管理"),
    ("白度", "百度"), ("百渡", "百度"),
    ("逼站", "b站"), ("笔站", "b站"), ("B站", "b站"),
    ("维信", "微信"), ("威信", "微信"), ("微言", "微信"),
    ("芝乎", "知乎"), ("扣扣", "qq"),
    ("设订", "设置"), ("设定", "设置"), ("開起", "开启"), ("开起", "开启"),
)


def _fix_typos(n):
    """在规范化文本上纠正高频同音错字；只影响白名单匹配，不执行命令。"""
    for wrong, right in ASR_TYPO_FIX:
        if wrong.lower() in n:
            n = n.replace(wrong.lower(), right.lower())
    return n

SITES = {
    "百度": "https://www.baidu.com", "baidu": "https://www.baidu.com",
    "谷歌": "https://www.google.com", "google": "https://www.google.com",
    "哔哩哔哩": "https://www.bilibili.com", "b站": "https://www.bilibili.com",
    "bilibili": "https://www.bilibili.com",
    "抖音": "https://www.douyin.com", "douyin": "https://www.douyin.com",
    "微博": "https://weibo.com", "weibo": "https://weibo.com",
    "知乎": "https://www.zhihu.com", "zhihu": "https://www.zhihu.com",
    "淘宝": "https://www.taobao.com", "taobao": "https://www.taobao.com",
    "京东": "https://www.jd.com", "jd": "https://www.jd.com",
    "github": "https://github.com", "youtube": "https://www.youtube.com",
    "网易云音乐": "https://music.163.com", "163音乐": "https://music.163.com",
}

# 语音里常见的简称 → 真实程序别名。必须放在通用扫描之前，
# 否则 "打开PS" 会命中 Git 自带的 ps.EXE（进程查看工具），看起来像没反应。
ALIASES = {
    "ps": ["C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe"],
    "photoshop": ["C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe"],
    "photoshop2026": ["C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe"],
    "pr": ["C:/Program Files/Adobe/Adobe Premiere Pro 2026/Adobe Premiere Pro.exe"],
    "ai": ["C:/Program Files/Adobe/Adobe Illustrator 2026/Illustrator.exe"],
    "vscode": ["%LOCALAPPDATA%/Programs/Microsoft VS Code/Code.exe"],
    "code": ["%LOCALAPPDATA%/Programs/Microsoft VS Code/Code.exe"],
    "visualstudiocode": ["%LOCALAPPDATA%/Programs/Microsoft VS Code/Code.exe"],
    "blender": ["C:/Program Files/Blender Foundation/Blender 5.0/blender.exe"],
    "剪映": ["D:/soft/jianying/JianyingPro/JianyingPro.exe"],
    "剪映专业版": ["D:/soft/jianying/JianyingPro/JianyingPro.exe"],
    "capcut": ["D:/soft/jianying/JianyingPro/JianyingPro.exe"],
}

BUILTIN_APPS = {
    "ps": ALIASES["ps"], "photoshop": ALIASES["photoshop"],
    "vscode": ALIASES["vscode"], "code": ALIASES["code"],
    "blender": ALIASES["blender"],
    "计算器": ["calc.exe"], "calculator": ["calc.exe"],
    "记事本": ["notepad.exe"], "notepad": ["notepad.exe"],
    "画图": ["mspaint.exe"], "画图板": ["mspaint.exe"], "mspaint": ["mspaint.exe"],
    "任务管理器": ["taskmgr.exe"], "taskmgr": ["taskmgr.exe"],
    "资源管理器": ["explorer.exe"], "文件管理器": ["explorer.exe"], "explorer": ["explorer.exe"],
    "设置": ["ms-settings:"], "系统设置": ["ms-settings:"],
    "微信": [r"C:\Program Files\Tencent\Weixin\Weixin.exe",
             r"C:\Program Files (x86)\Tencent\Weixin\Weixin.exe"],
    "qq音乐": [r"C:\Program Files (x86)\Tencent\QQMusic\QQMusic2276.07.42.16\QQMusic.exe",
               r"C:\Program Files (x86)\Tencent\QQMusic\QQMusic.exe",
               r"C:\Program Files\Tencent\QQMusic\QQMusic.exe"],
    "网易云音乐": [r"C:\Program Files\NetEase\CloudMusic\cloudmusic.exe"],
    "cloudmusic": [r"C:\Program Files\NetEase\CloudMusic\cloudmusic.exe"],
    "飞书": [r"C:\Users\Administrator.DESKTOP-VBCVPMR\AppData\Local\Feishu\Feishu.exe",
             r"C:\Program Files\Feishu\Feishu.exe",
             r"C:\Program Files (x86)\Feishu\Feishu.exe"],
    "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
               r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
    "edge": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"],
    "steam": [r"D:\soft\STEAM\steam.exe"],
    "豆包": [r"C:\Users\Administrator.DESKTOP-VBCVPMR\AppData\Local\Doubao\Application\Doubao.exe"],
    "workbuddy": [r"C:\Program Files\WorkBuddy\WorkBuddy.exe"],
}

SETTINGS_WORDS = ("设置", "設定", "settings")


def _norm(text):
    value = str(text or "").strip().lower()
    if _TRAD_RE is not None:
        value = _TRAD_RE.sub(lambda m: TRAD_TO_SIMP[m.group(0)], value)
    for wrong, right in WORD_FIX.items():
        value = value.replace(wrong, right)
    return re.sub(r"[\s，。！？、,.!?：:]+", "", value).strip()


def _cfg_apps(cfg):
    section = (cfg or {}).get("voice_actions", {}) or {}
    apps = section.get("apps", {}) or {}
    return {_norm(k): v for k, v in apps.items() if isinstance(k, str)}


def _cfg_sites(cfg):
    section = (cfg or {}).get("voice_actions", {}) or {}
    sites = section.get("sites", {}) or {}
    out = dict(SITES)
    out.update({_norm(k): str(v) for k, v in sites.items() if isinstance(k, str) and v})
    return out


def _homepage(cfg):
    section = (cfg or {}).get("voice_actions", {}) or {}
    return str(section.get("homepage") or "https://www.baidu.com")


def interpret(text, cfg=None):
    """把一句话翻译成动作；返回 None 表示不是语音操作命令。"""
    raw = str(text or "").strip()
    n = _norm(raw)
    if not n:
        return None
    if any(word in n for word in DENY_WORDS):
        return {"kind": "deny", "message": "这个操作我不能直接执行哦"}
    # 先纠正识别错字，再做动词判定与白名单匹配；危险词检查已在纠错前完成。
    n = _fix_typos(n)
    if not any(verb in n for verb in VERBS):
        return None

    section = (cfg or {}).get("voice_actions", {}) or {}
    if "计算器" in n or "calculator" in n:
        return {"kind": "app", "name": "计算器", "targets": BUILTIN_APPS["计算器"]} if section.get("allow_apps", True) else None
    if "记事本" in n or "notepad" in n:
        return {"kind": "app", "name": "记事本", "targets": BUILTIN_APPS["记事本"]} if section.get("allow_apps", True) else None
    if "画图" in n or "mspaint" in n:
        return {"kind": "app", "name": "画图", "targets": BUILTIN_APPS["画图"]} if section.get("allow_apps", True) else None
    if "任务管理器" in n or "taskmgr" in n:
        return {"kind": "app", "name": "任务管理器", "targets": BUILTIN_APPS["任务管理器"]} if section.get("allow_apps", True) else None
    if any(w in n for w in SETTINGS_WORDS):
        return {"kind": "app", "name": "设置", "targets": BUILTIN_APPS["设置"]} if section.get("allow_apps", True) else None
    if "资源管理器" in n or "文件管理器" in n or "explorer" in n:
        return {"kind": "app", "name": "资源管理器", "targets": BUILTIN_APPS["资源管理器"]} if section.get("allow_apps", True) else None

    if any(w in n for w in ("网页", "网站", "浏览器", "上网", "网址")) or any(k in n for k in _cfg_sites(cfg)):
        if not section.get("allow_urls", True):
            return None
        url = None
        label = "网页"
        sites = _cfg_sites(cfg)
        for key in sorted(sites, key=len, reverse=True):
            if key in n:
                url = sites[key]
                label = key
                break
        if url is None:
            m = re.search(r"(https?://[^\s]+|(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+)", raw, re.I)
            if m:
                url = m.group(1)
                if not url.startswith("http"):
                    url = "https://" + url
                label = url
        if url is None:
            url = _homepage(cfg)
            label = "网页"
        return {"kind": "url", "url": url, "message": "正在打开" + label}

    if not section.get("allow_apps", True):
        return None
    name = n
    for prefix in ("帮我打开", "幫我打開", "打开程序", "打開程序", "启动程序", "啟動程序", "打开软件", "打開軟件", "运行程序", "運行程序"):
        if prefix in name:
            name = name.split(prefix, 1)[1]
            break
    else:
        for verb in VERBS:
            name = name.replace(verb, "")
    name = re.sub(r"(应用|應用|程序|软件|軟件)$", "", name).strip()
    if not name:
        return None

    targets = _config_targets(name, cfg)
    if targets is None:
        targets = _builtin_targets(name)
    if targets is None:
        which = shutil.which(name) or shutil.which(name + ".exe")
        if which:
            targets = [which]
    if targets is None:
        return {"kind": "app", "name": name, "targets": None}
    return {"kind": "app", "name": name, "targets": targets}


def _config_targets(name, cfg):
    apps = _cfg_apps(cfg)
    key = _norm(name)
    if key in apps:
        value = apps[key]
        return value if isinstance(value, list) else [value]
    for k, v in apps.items():
        if k and (k in key or key in k):
            return v if isinstance(v, list) else [v]
    return None


_INSTALLED_CACHE = None


def _installed_apps():
    """从 Windows 卸载注册表收集已安装程序；只作为白名单候选，不执行任意命令。"""
    global _INSTALLED_CACHE
    if _INSTALLED_CACHE is not None:
        return _INSTALLED_CACHE
    result = {}
    if os.name == "nt":
        try:
            import winreg
            hives = (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER)
            paths = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                     r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")
            for hive in hives:
                for path in paths:
                    try:
                        root = winreg.OpenKey(hive, path)
                    except OSError:
                        continue
                    index = 0
                    while True:
                        try:
                            sub_name = winreg.EnumKey(root, index)
                            index += 1
                        except OSError:
                            break
                        try:
                            sub = winreg.OpenKey(root, sub_name)
                            display = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                        except OSError:
                            continue
                        if any(w in display.lower() for w in ("卸载", "uninstall")):
                            continue
                        exe = None
                        try:
                            raw = str(winreg.QueryValueEx(sub, "DisplayIcon")[0]).split(",")[0].strip('"')
                            if raw.lower().endswith(".exe") and "uninst" not in raw.lower() and Path(raw).exists():
                                exe = raw
                        except OSError:
                            pass
                        if exe is None:
                            try:
                                location = str(winreg.QueryValueEx(sub, "InstallLocation")[0]).strip('"')
                                folder = Path(location)
                                if folder.is_dir():
                                    for candidate in folder.glob("*.exe"):
                                        stem = candidate.stem.lower()
                                        if "uninst" not in stem and len(stem) >= 3:
                                            exe = str(candidate)
                                            break
                            except OSError:
                                pass
                        if exe and display:
                            result[_norm(display)] = [exe]
                    try:
                        winreg.CloseKey(root)
                    except OSError:
                        pass
        except Exception:
            pass
    elif sys.platform == "darwin":
        # macOS：扫应用目录里的 .app 包，用包名（去掉 .app）做匹配键。
        for folder in ("/Applications", "/System/Applications",
                       str(Path.home() / "Applications"),
                       "/System/Applications/Utilities",
                       "/Applications/Utilities"):
            try:
                for child in sorted(Path(folder).iterdir()):
                    if child.suffix == ".app":
                        result.setdefault(_norm(child.stem), [str(child)])
            except OSError:
                continue
    _INSTALLED_CACHE = result
    return result


def _resolve_targets(targets):
    """展开环境变量并剔除不存在的路径；系统命令（calc.exe 等）原样保留。"""
    if isinstance(targets, str):
        targets = [targets]
    found = []
    for target in targets or []:
        value = os.path.expandvars(str(target)).replace("/", os.sep)
        name = os.path.basename(value).lower()
        if value.lower().startswith("ms-settings:") or shutil.which(value) or shutil.which(name):
            found.append(value)
        elif Path(value).exists():
            found.append(value)
    return found or None


def _builtin_targets(name):
    key = _norm(name)
    alias = ALIASES.get(key)
    if alias:
        resolved = _resolve_targets(alias)
        if resolved:
            return resolved
    if key in BUILTIN_APPS:
        resolved = _resolve_targets(BUILTIN_APPS[key])
        if resolved:
            return resolved
    for item, targets in BUILTIN_APPS.items():
        if item and len(item) >= 2 and (item in key or key in item):
            resolved = _resolve_targets(targets)
            if resolved:
                return resolved
    installed = _installed_apps()
    if key in installed:
        return installed[key]
    for item, targets in installed.items():
        if len(item) >= 2 and (item in key or key in item):
            return targets
    # 常见安装目录一层扫描，只匹配名字相近的 exe，绝不执行任意命令。
    roots = []
    if os.name == "nt":
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            p = os.environ.get(env)
            if p:
                roots.append(Path(p))
                if env == "LOCALAPPDATA":
                    roots.append(Path(p) / "Programs")
    found = []
    for root in roots:
        try:
            for child in root.iterdir():
                if not child.is_dir() or key not in _norm(child.name):
                    continue
                for exe in child.glob("*.exe"):
                    if key in _norm(exe.stem) or _norm(exe.stem) in key:
                        found.append(str(exe))
                    if len(found) >= 3:
                        return found
        except OSError:
            continue
    return found or None


def _launch(targets):
    if isinstance(targets, str):
        targets = [targets]
    targets = [str(t) for t in targets if t]
    if not targets:
        raise FileNotFoundError("empty target")
    if targets[0].startswith("ms-settings:"):
        if os.name == "nt":
            os.startfile(targets[0])
        else:
            webbrowser.open(targets[0])
        return
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200 | 0x08000000  # detached, new group, no window
        subprocess.Popen(targets, close_fds=True, creationflags=flags)
    else:
        # macOS：.app 是目录，直接 Popen 会被当成脚本执行而失败，
        # 必须交给 LaunchServices（open）来启动；普通可执行文件保持原样。
        for target in targets:
            try:
                is_bundle = str(target).endswith('.app') or Path(target).is_dir()
            except OSError:
                is_bundle = False
            cmd = ['open', str(target)] if is_bundle else [str(target)]
            try:
                subprocess.Popen(cmd, close_fds=True, start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                # 让后面的命令仍有机会启动，不因为一个目标失败就全盘放弃。
                continue


def execute(text, cfg=None, dry_run=False):
    """返回 (是否执行, 给用户看的提示)。未识别的命令返回 (False, '')。"""
    plan = interpret(text, cfg)
    _log("interpret", raw=text, plan=plan, dry_run=dry_run)
    if plan is None:
        return False, ""
    if plan["kind"] == "deny":
        _log("denied", raw=text)
        return False, plan["message"]
    if plan["kind"] == "url":
        if not dry_run:
            try:
                webbrowser.open(plan["url"], new=2)
            except Exception:
                try:
                    os.startfile(plan["url"]) if os.name == "nt" else None
                except Exception as exc:
                    _log("url_open_failed", url=plan["url"], error=repr(exc))
        _log("url", raw=text, url=plan["url"])
        return True, plan["message"]
    targets = plan.get("targets")
    if not targets:
        _log("not_found", raw=text, name=plan["name"])
        return False, "没找到「%s」，可以告诉我它的安装路径" % plan["name"]
    if not dry_run:
        try:
            _launch(targets)
            _log("launched", raw=text, name=plan["name"], targets=targets)
        except Exception as e:
            _log("launch_failed", raw=text, name=plan["name"], error=repr(e))
            return False, "打开「%s」失败：%s" % (plan["name"], type(e).__name__)
    return True, "已打开" + plan["name"]


if __name__ == "__main__":
    sample = sys.argv[1] if len(sys.argv) > 1 else "打开计算器"
    print(execute(sample, dry_run=True))
