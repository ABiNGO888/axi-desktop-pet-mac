> V2.6.17 修正：連動精靈改為單選 Agent + 四盞程式判定燈（紅/綠），新增豆包工作 STDIO 接入；無人工自報步驟。
> V2.6.16 修正：Agent 驗證牌面固定三行「與／WorkBuddy／連動成功！」；英文單字以完整 token 換行，過長單字整行水平縮放，不從字母中間拆開。
> 垃圾桶動畫移除 OS Trash/Recycle Bin 背景監測；執行期唯一觸發是專用 MCP `axi_deleted`，且必須同時有 `target_type=file`、`success=true`、`user_authorized=true`。待機、一般通知、Backspace/Delete、文字編輯均不觸發。
> 保留 V2.6.15 五步驟 Agent 連動精靈與真實 `axi_verify` 回執驗證。
> 重建版補充：本包由損毀的原始 ZIP 恢復（203/204 項）後，以 V2.6.14 全量包為基底重組，並新增 `_assert_topmost()` 置頂看門狗，修正「程序仍在但桌寵被別的置頂視窗蓋住」的問題。`file_delete_monitor.py`/`TrashMonitor` 已完全移除，舊 `START_AXI_2614_*` 啟動器已刪除，統一只留 `START_AXI_2617_*`。

> V2.6.13：新增逐 Agent 验证码、实名牌面与绘制回执。测试见 TEST_RESULTS_V2613.txt；正式验证需对应 Agent 实际调用。

> V2.6.12 新增 `agent_connect.py`, `pet_actions.py`, `delete_visual.py`, `IP_EXTENSION.md`；见 README 与 TEST_RESULTS_V2612.txt。

# V2.6.13 补充：真实任务名称、收件诊断与可选 CLI Hook。启动器为 START_AXI_2617_*。模型及运行环境仍需首次安装。

# V2.6.17 新增：給 AI 的安裝入口
- `AGENT_INSTALL.md`：對方 Agent 照做即可的安裝說明（前置、一鍵安裝、驗收、失敗對照表、硬規則）。
- `doctor.py`：只讀環境檢查，exit code 0/1/2/3/4/5 分別代表就緒/Python/Ollama/磁碟/網路/寫入權限。
- `install_axi.py`：冪等安裝器，建 venv、裝依賴、拉起 Ollama、補模型、啟動桌寵，等心跳與 MCP 自檢後印 `RESULT: OK`。

# V2.6.17 源碼包完整性復核

完整源码及素材、在線首次安裝包。共 265 個清單文件（不含清單自身）；保留上一版功能，新增英文單字完整換行、三行 Agent 實名牌面、移除 OS 垃圾桶背景監測並強制文件刪除授權事件；保留五步驟 Agent 精靈。不含 Python、Ollama、語音/聊天模型。

## 启动及 AI 开发者交接

- 先完整解压，勿直接在 ZIP 浏览器运行。进入包含 README.md、main.py、launch.py 的 axi_v2617 文件夹。
- Windows: START_AXI_2617_WINDOWS.bat；Mac: START_AXI_2617_MAC.command。先安装 64 位 Python 3.11 和 Ollama（官方 https://ollama.com/download）。首次启动需要联网、磁盘空间和权限；启动器创建 .venv、安装 requirements.txt、安装模型，再启动 main.py。不要用任意系统 Python 直接运行 main.py。
- 文件校验：Python 3.11 或其他支持本脚本的 Python 3 运行 `python check_package.py --report`；无需第三方套件。或者运行 CHECK_PACKAGE_WINDOWS.bat / CHECK_PACKAGE_MAC.command（如已有 .venv，将同时诊断运行依赖）。
- 运行环境诊断：Windows `.venv\Scripts\python.exe check_package.py --runtime --report`；Mac `.venv/bin/python check_package.py --runtime --report`。会生成 PACKAGE_CHECK_RESULT.txt；可交给后续 AI。仅检查依赖元数据/模块定位、基本模型文件和本机 Ollama 列表，不验证模型推理、真实设备、网络搜索或所有传递依赖。需要进一步检查依赖冲突时在虚拟环境内运行 `python -m pip check`。
- PACKAGE_MANIFEST.json 列出本次发行文件的 SHA-256（不含清单自身）。config.json 正常运行时会改变，哈希不同只警告；其他列出文件缺失或变化将报错。额外的运行缓存或模型不是文件损坏。
- `assets/processed/` 和 `assets/color/` 为运行时自动生成目录，原包未包含不是缺失。旧美术 `_snap*.py`、`_overlay_check.py` 等是调试/生成工具，先生成再读取临时 PNG，不属于启动依赖；`_prep_arms.py` 需显式传入源图路径，不应作为自动启动脚本。开发测试 `_test_*.py` 与真实设备测试分开。
- 旧 `_test_v264.py` 的 `/mnt/data/work263/...` 绝对路径已替换为本地发布清单验证，避免素材检查在其他设备无声跳过。

## 未随包分发的模型和环境（预期）

| 类型 | 本地位置 / 安装方式 |
|---|---|
| Python 第三方套件 | `.venv/`；requirements.txt 自动安装 |
| KWS 唤醒模型 | `models/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01/` |
| SenseVoice 识别模型 | `models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/` |
| MeloTTS 配音模型 | `models/vits-melo-tts-zh_en/` |
| 聊天模型 | Ollama 自行管理；默认 qwen2.5:1.5b，轻量 qwen2.5:0.5b |

官方语音模型下载地址（若启动器失败，完整 tar.bz2 放在 `models/downloads/` 再重新启动，不要手动重命名；损坏压缩包先删除）：

- https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01.tar.bz2
- https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
- https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2

模型路径与上游文档核对一致；本次未下载模型二进制、未制作离线安装包。旧模型仍按原安装器规则复用。若另一位 AI 提示缺文件，请提供它的具体文件名、报错和 PACKAGE_CHECK_RESULT.txt；目前无法确定它指的是哪一个缺失项。真实 Windows/macOS 3.11 环境、麦克风、GUI、联网仍未实测。