# 給 AI Agent 的安裝指令（照做即可，無需詢問使用者）

> You are installing **阿蜥 AXI**, a Windows/macOS desktop pet (PySide6 + local Ollama + optional MCP agent link).
> Execute the steps in order. Check every command's exit code and the printed `RESULT:` line.
> Do not skip verification. Do not modify anything outside this folder.

---

## 0. 目標與驗收（Definition of Done）

安裝完成必須同時滿足：

1. `install_axi.py` 最後一行是 `RESULT: OK`；
2. 檔案 `task_notifications/desktop_heartbeat.json` 存在，且 `version` 為 `2.6.17`、`at` 在 8 秒內；
3. `python install_axi.py --verify-only` 輸出 `RESULT: OK`（代表本機 MCP 服務 3/3 工具可用）；
4. 使用者螢幕上能看到阿蜥（桌面右下角附近，可拖動）。

四項任一不成立，就不要回報「安裝成功」。

---

## 1. 取得程式（二選一）

**A. Git clone（推薦，之後可 `git pull` 升級）**

```bash
git clone https://github.com/ABiNGO888/axi-desktop-pet.git
cd axi-desktop-pet
```

**B. 下載 Release ZIP（無法用 git 時）**

- 頁面：<https://github.com/ABiNGO888/axi-desktop-pet/releases/latest>
- 直連：`AXI_V2.6.17_Windows_Mac.zip`
- 中國大陸網路若中斷，改用鏡像前綴：`https://gh-proxy.com/` + 原始 GitHub 連結。

解壓到**一般資料夾**（例：`D:\AXI`、`~/AXI`）。**不要**放 `C:\Program Files` 或需要管理員權限的目錄。
ZIP 解壓後頂層是 `axi_v2617/`；git clone 後檔案直接在 repo 根目錄，兩者操作相同。

---

## 2. 前置檢查（30 秒）

```bash
python doctor.py
```

- 看到 `DOCTOR: OK` → 直接進第 3 步。
- 看到 `DOCTOR: FAIL code=N` → 依第 5 節處理，處理完再重跑，**不要**跳過。

必要前置：Python **3.11（64 位元）**、Ollama。磁碟至少 3 GB。網路能連 github.com 或 registry.ollama.ai（離線安裝僅在模型已存在時可行）。

---

## 3. 一鍵安裝並啟動

**Windows（PowerShell）**

```powershell
py -3.11 install_axi.py --light
```

**macOS / Linux**

```bash
python3.11 install_axi.py --light
```

- `--light`：聊天模型 `qwen2.5:0.5b`（約 0.4 GB），首次總下載約 0.8 GB。記憶體 8 GB 以下、或網路慢，用這個。
- `--normal`：`qwen2.5:1.5b`（約 1.0 GB），首次總下載約 1.4 GB。回答品質較好。
- 安裝器會自動：建立 `.venv` → 安裝依賴 → 拉起 Ollama → 下載缺少的模型（含 3 套語音模型約 431 MB）→ 啟動桌寵 → 等到心跳後自檢 MCP。

**預期輸出（最後幾行）**

```
[STEP 4/4] pet is running; MCP probe: 3/3 tools
RESULT: OK
next: open the 連動 wizard in the tray menu and pick your Agent
```

**預期耗時**：5–20 分鐘（取決於網速）。期間 `install_log.txt` 會出現 `pulling manifest` 等進度，**不要中斷、不要殺 Ollama 的下載進程**。

---

## 4. 驗收

```bash
python install_axi.py --verify-only
```

必須輸出 `RESULT: OK`。若顯示 `FAIL:not-running`，代表桌寵沒在跑：重跑第 3 步一次；仍失敗看第 5 節。

（可選）確認畫面：Windows 可用 `Get-Process python` 看行程，或直接問使用者「桌面右下角有沒有看到一隻小蜥蜴」。

---

## 5. 失敗對照表

| 輸出 | 原因 | 處理 |
| --- | --- | --- |
| `FAIL:python311-missing` | 沒有 Python 3.11 | 安裝 64 位元 Python 3.11，勾選 **Add python.exe to PATH**：<https://www.python.org/downloads/release/python-3119/> |
| `FAIL:doctor-2` | 找不到 Ollama | 安裝 <https://ollama.com/download>，裝完重跑（不需手動開） |
| `FAIL:doctor-3` | 磁碟不足 3 GB | 清出空間或換磁碟 |
| `FAIL:doctor-5` | 目錄不可寫 | 換到 `D:\AXI` 之類的一般目錄 |
| `FAIL:doctor-4` | 網路不通 | 換網路／代理；或把模型檔手動放進 `models/downloads/` 後重跑 |
| `FAIL:launcher-N` | 啟動器失敗 | 讀 `install_log.txt` 最後 20 行；多為 pip 安裝失敗或模型下載中斷，重跑即可續傳 |
| `FAIL:timeout` | 首次下載太慢 | 加大 `--timeout 3600` 重跑；不要重複開多個安裝器 |
| `FAIL:mcp-probe` | 套件不完整 | 確認解壓完整（檔案數 267±），重新解壓後再跑 |

**重試規則**：同一失敗最多自動重試 1 次；第二次仍失敗就停止，把 `install_log.txt` 最後 30 行回報給使用者，不要自行改程式碼或改 `config.json` 的模型。

---

## 6.（可選）把 Agent 接上阿蜥

安裝完成、桌寵在跑之後，托盤選單 →「一鍵連動 / 修復配置」：

1. 下拉選 Agent（WorkBuddy 桌面版 / 豆包工作 / WorkBuddy Code CLI / Claude Code / Codex / Cursor / 其他）；
2. 按「開始連動」；
3. 依卡片提示把配置貼進對應客戶端，再貼上驗證指令。

**豆包工作（Doubao Work）自訂連接器填法**（官方支援 STDIO）：

| 欄位 | 值 |
| --- | --- |
| 伺服器名稱 | `axi` |
| 傳輸類型 | `STDIO` |
| 運行命令 | 本機 `python.exe` 完整路徑 |
| 參數 | `<安裝目錄>\agent_mcp.py --agent doubao` |
| 環境變數 | 留空 |

儲存後**必須按「啟用」**，再點名稱查看「包含的操作」，要出現 `axi_notify`、`axi_deleted`、`axi_verify` 三個工具；只有開關亮著不算載入成功。自訂連接器僅在「本地電腦」模式可用。

---

## 7. 給 Agent 的硬規則

- 不要 `sudo` / 管理員權限安裝；不要裝到 `Program Files`。
- 不要刪除 `.venv`、`models/`、`config.json`、`task_notifications/`。
- 不要改 `config.json` 裡的 `local_ai.model`（除非使用者明確要求切換模型）。
- 不要在中途殺掉 `ollama pull`；中斷會留下半個模型，重跑即可續傳。
- 不要把 `.venv`、`install_log.txt`、`task_notifications/` 提交進 git。
- 安裝完成後只回報：`RESULT: OK`、安裝路徑、模型、首次下載量、桌寵是否可見。
