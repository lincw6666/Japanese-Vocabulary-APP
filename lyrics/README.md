# 🎵 歌詞學習（僅限地端）

> ⚠️ **著作權**：歌詞受著作權保護，因此本功能**只在地端（localhost / 127.0.0.1）顯示與運作**，
> 歌詞 txt、轉換結果都列在 `.gitignore`，**不會進 git，也不會上到 GitHub Pages**。
> 線上版看不到「🎵 歌詞學習」分頁。請勿自行移除 `.gitignore` 中的 lyrics 規則。

## 資料夾

| 路徑 | 說明 | 進 git？ |
|---|---|---|
| `inbox/` | **你放歌詞 txt 的地方** | ❌ |
| `work/` | 轉換過程的批次檔、AI 回覆、暫存 | ❌ |
| `s_xxxxxxxx.json`、`index.json` | 轉換後的歌曲資料（App 讀這些） | ❌ |
| `state.json` | 記錄每個 txt 的 **MD5**（判斷是否轉換過／有無變動） | ❌ |
| `ai_prompt.template.md`、`example_song.json`、本檔 | 提示詞範本、輸出格式範例、說明 | ✅ |
| `../.agents/skills/lyrics-import/` | Antigravity skill（自動化 SOP） | ✅ |

## 兩種使用方式（結果相同）

### 方式 A：Antigravity 2.0（全自動，推薦）
1. 把歌詞 txt（檔名 `歌手 - 歌名.txt`，UTF-8，內容可混雜日文／平假名／中文／羅馬拼音）放進 `lyrics/inbox/`。
2. 在 Antigravity 對話中說：**「用 lyrics-import skill 轉換 inbox 的歌詞」**（或「部署歌詞」）。
   skill 位於 `.agents/skills/lyrics-import/SKILL.md`，Agent 會自動掃描、轉換、匯入、驗證並回報，**不需要你貼任何提示詞**。
3. 用 `serve_local.py` 開啟 App，到「🎵 歌詞學習」。

### 方式 B：問答式 AI（Gemini / ChatGPT / Claude 網頁版）
照下面的 SOP 手動做；步驟 3 是貼 batch 檔給 AI。

## SOP（方式 B 的詳細步驟，也是 skill 底層使用的工具流程）

### 1. 放歌詞
把歌詞存成 **UTF-8 的 txt**，放進 `lyrics/inbox/`（`.txt` 或 `.md` 皆可），檔名用 **`歌手 - 歌名.txt`**（建議「空白＋減號＋空白」；`歌手-歌名.txt` 也行，以第一個減號分隔。歌名本身含減號時，請用有空白的寫法），例如 `YOASOBI - 夜に駆ける.txt`。
- 內容隨意：日文原句、平假名、中文、羅馬拼音可以混在一起。你**只要確保日文原句正確**，其餘交給 AI 判斷真偽並修正，羅馬拼音會被捨棄。
- 可以一次放很多首。

### 2. 掃描（找出要轉換的）
```
python3 add_lyrics.py --scan
```
- 對每個 txt 計算 **MD5**，和 `state.json` 比對：
  - 已轉換且內容沒變 → **略過，不會重複轉換**；
  - 新增，或內容改過（MD5 不同）→ 需要轉換。
- 長歌會自動切成多段（每段約 1000 字），並把需要轉換的段落打包成 `lyrics/work/batch_01.md`、`batch_02.md`…（每個檔案已包含完整提示詞＋歌詞＋最新文法章節清單）。
- 可用 `--chunk-chars N`、`--batch-chars N` 調整切段與每批大小（AI 輸出被截斷時就調小）。

### 3. 交給 AI
把 **每個 `batch_XX.md` 整份**貼給 AI（Gemini / ChatGPT / Claude 皆可），把 AI 回覆的 JSON 存成 `lyrics/work/result_XX.json`（外面的 ```json 外框可有可無）。
- 若 AI 回覆被截斷或不是合法 JSON：請它「從中斷處繼續，只補缺少的 parts」，或把 `--batch-chars` 調小重新 `--scan`（已匯入的段落不會丟失）。

### 4. 匯入
```
python3 add_lyrics.py --import lyrics/work/result_*.json
```
- 檢查格式；`kana` 不可含漢字／羅馬字；文法章節 ID 必須存在；單字比對單字庫（取得語音）。
- 有 ❌ 時，把訊息貼回給 AI 請它修正該段後重新輸出，再匯入一次（通過的段落會保留）。
- 一首歌的所有段落都到齊後才會寫入 `s_*.json` 並更新 `index.json` 與 MD5 紀錄；缺段落時會告訴你缺哪幾段。

### 5. 使用
用 `serve_local.py`（或其他地端伺服器）開啟 App，到「🎵 歌詞學習」選作者與歌曲即可。

## 其他指令
```
python3 add_lyrics.py --install-example # 安裝內建的自創範例歌曲，先看看畫面長什麼樣
python3 add_lyrics.py --status         # 每個 txt 的狀態（已轉換／已變動／未轉換）
python3 add_lyrics.py --check          # 驗證所有已轉換歌曲
python3 add_lyrics.py --rebuild-index  # 重建 index.json
```
- **修改歌詞**：直接改 txt → 下次 `--scan` 因 MD5 不同會重新轉換該首（覆蓋舊結果）。
- **刪除歌曲**：刪 `inbox/` 的 txt，並刪掉對應的 `s_*.json` 與 `state.json` 內該筆，再 `--rebuild-index`。
- **想重轉某首**：把該 txt 在 `state.json` 的紀錄刪掉，再 `--scan`。
- 輸出格式範例見 `example_song.json`（自創示範）。**它是「單首歌」的格式，不是 `index.json`，請不要手動複製成 `index.json`**；`index.json`（歌曲清單）一律由工具產生。

## 小提醒
- 點歌詞會顯示：平假名＋中文、文法解析（章節按鈕可跳到文法課程，回來仍停在原位）、關聯單字。
- 歌名旁會顯示難易度標籤：**Easy（綠）**／**Medium（橘）**／**Hard（紅）**，由 `add_lyrics.py` 依客觀語言指標（單字 JLPT 權重、N1+N2 佔比、漢字密度、進階文法比例、不重複詞數）自動計算並寫入 `index.json`。
- 單字比對到單字庫者可點擊聽語音；單字庫沒有的標「未收錄」；側邊欄未勾選的級別也會列出並標註。
- 歌詞學習不需要任何 mp3。
