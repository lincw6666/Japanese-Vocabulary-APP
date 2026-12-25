---
name: conversation-import
description: >-
  Use this skill when the user wants to convert, fix, split, compile, or pack
  Japanese conversation dialogues (including raw Gemini NotebookLM Markdown
  exports) for the 「💬 對話學習」 tab of the Japanese vocabulary app. Triggers:
  "轉換對話", "匯入對話", "部署對話", "處理對話", "conversation import", "對話學習".
---

# 對話學習：input → 掃描／分類重命名 → 文法深化 → 單字補齊 → 語音編譯 → 打包（全自動一條龍）

你是處理「💬 對話學習」教材與語音管線的工程代理人，工具目錄在 `conversation_audio_pipeline/jp_audio_pipeline/`，根目錄打包腳本為 `pack_conversations.py`。

## 硬性規則
- **地端教材、音檔、狀態檔與匯入包絕不進 Git**：絕不 `git add` / commit / push 任何 `conversation_audio_pipeline/jp_audio_pipeline/input/`、`output/`、`state.json`、`.venv/`、`.cache_audio/`、`voicevox_engine/`、`*.7z*`、`*.zip` 或根目錄 `conversation_pack*.zip`（皆已在 `.gitignore`）。
- **只處理新增或有變動的檔案（比照 `/lyrics-import`）**：已記錄在 `state.json` 且 `processed_md5` 未變動的檔案，由 `--scan` 自動略過，**不要手動重轉／重寫文法／重編譯**；只有全新檔案、內容異動檔，或使用者明確要求重轉某課（先刪除 `state.json` 內該筆紀錄）時才處理。
- **只有公開程式碼與公開詞庫可 commit**：例如管線程式碼、`.agents/skills/`、`README.md`、`index.html`（含 `?v=` 版本號），或補齊至 `vocab_N*.js`、`audio/tts_manifest.json` 的公開單字與音檔清單（**例句必須自造，不可抄教材對話**）。Commit 必須附說明與 `Signed-off-by`，未經使用者明確要求不執行 `git push`。
- **嚴禁默默略過殘缺教材**：偵測到 Gemini NotebookLM 輸出在最後一句被截斷、缺少假名／中文、或角色名稱異常時，必須自動修復（若明確）或立刻停止並向使用者確認。
- **嚴禁自動下載、安裝或啟動 VOICEVOX Engine**：對話單句語音預設一律使用免安裝的 **Edge TTS 日語聲優**（`--jp-backend edge`，已是 `main.py` 預設值，0 額外本機引擎空間）。**絕對禁止未經使用者於當前對話明確要求與同意，就擅自下載、解壓或啟動 `voicevox_engine`**。

## 一條龍執行步驟

### 1. 掃描 `input/`、確認分類／檔名／切分，並深化文法講解
使用者之後會直接把新對話檔（`.txt` / `.md`）丟在 `conversation_audio_pipeline/jp_audio_pipeline/input/` 根目錄，不會自己建子資料夾或改檔名。

1. **掃描新檔與狀態（必做）**：
   ```bash
   cd conversation_audio_pipeline/jp_audio_pipeline
   .venv/bin/python main.py --scan
   ```
   - 檢視輸出中的既有分類資料夾、🆕 待處理新檔、♻️ 重複檔（`raw_md5` 已存在）、📥 未追蹤子目錄檔、🔄 內容異動檔與 ⏭️ 已略過檔。
   - 若沒有新檔、未追蹤檔或異動檔，直接回報「全部已是最新，無需處理」並結束。
   - 若出現 ♻️ 重複檔，提醒使用者「內容與已匯入的 `<路徑>` 相同」並略過，不要重複轉換。
2. **格式與殘缺檢查**：
   - `src/parser.py` 已相容單行格式、純文字多行格式（有無 `- ` 皆可）及 Gemini NotebookLM Markdown（`###`、`#### 📍`、`> **001｜翔太**`、`* 🔍` 等）。
   - 若原始檔末尾有被截斷的對話（例如缺少 `假名：`／`中文：`），或人物稱謂異常，先向使用者確認是否補齊或移除殘句。
3. **一次確認「歸屬劇情＋新檔名與單元標題＋標籤＋切分段落」（每次必問）**：
   - 先讀取新檔內容並記下原檔的 `original_name` 與 `raw_md5`（由 `--scan` 印出）。
   - **架構原則**：`1 個 sub_folder ＝ 1 部連續劇情`，劇情內所有單元依 `01_`, `02_`, `03_...` 順編（維持劇情連貫）；場景主題改用 `# 標籤：...`（支援一課多標籤，供 App 跨劇情篩選）。
   - 一次提出完整建議讓使用者確認（不要只丟空白問題，也不要分多次問）：
     - **歸屬劇情資料夾**：優先判斷是否延續既有劇情（如 `翔太與美咲的日常/` 並自動順編 `06_...`），否則建議新建劇情資料夾（如 `東京五日自由行/` 從 `01_...` 開始）。
     - **新檔名與單元標題**：如 `06_xxx.txt`／標題 `06 ...`（若 `.md` 則統一轉存為 `.txt`）。
     - **單元標籤（`# 標籤：`）**：建議 1～2 個場景標籤（如 `校園生活, 超商購物`、`美食餐廳, 休閒娛樂`）。
     - **段落切分方式**：例如「合併成 1 集」vs「依段落拆成 N 集（順編列出各集檔名、標題與標籤）」。
4. **歸檔與重新命名（確認後執行）**：
   - 依確認結果建立必要劇情資料夾，把新檔搬移／重新命名至 `input/<劇情名稱>/<編號>_<單元名>.txt`（並在檔頭補上 `# 標籤：...`）。
5. **文法講解深化重寫（必做，品質對標歌詞學習）**：
  - NotebookLM 產出的 `🔍 文法簡析` 通常只有一句帶過（例如「過去式」「口語縮約」），**不可直接沿用**。每句都要由你重寫成與歌詞學習同等級的多張卡片，寫回 `input/` 原檔（私人檔，不進 git），格式：
    `- 🔍 文法：句型（用途）｜詳細講解 [Uxx, Uyy]`（一句可有多行，一行一張卡）。
  - **標題 `point`**：`句型（用途）`，如 `〜ずにいる（沒有做～的狀態）`、`〜てしまう（遺憾／完成）`；不要把講解塞進標題、不要只寫單字本身。
  - **講解 `explain` 三段式**（對照歌詞學習的拆解水準，通常 40～120 字）：
    1. **怎麼變**：用箭頭與加號從辭書形一步步拆，如 `知る→知らず（文語否定）＋に＋いた`、`見る→見て（て形）＋いる→見てる（省略い）`，寫出動詞類別／活用規則。
    2. **在這句的意思與語氣**：整體意思、修飾哪個詞、說話者語感（原因、提議、撒嬌、遺憾…）。
    3. **容易混淆處（有才寫）**：與近似句型差異，如 `〜てある` vs `〜ている`、`と` vs `たら`。
  - **一句裡每個值得學的點都要有一張卡**：活用變化（過去式、て形、可能形、使役…）、助詞用法、複合句型、終助詞、口語縮約、省略、敬語；不要因為「很基礎」就略過第一次出現的重要接續，但同課重複出現的基本です／ます可省。
  - **範例（自造，供對照風格）**：
    - `〜てた（口語縮約：〜ていた）｜待つ→待って（て形）＋いた→待っていた，口語省略い變成「待ってた」。表示「一直在等」的過去持續狀態，常體會話最常見的縮約。對應 〜てる（現在持續）。 [U40, U17]`
    - `〜に行く（目的）｜動詞ます形去ます＋に＋行く：買う→買い＋に行く＝「去買」。表示移動的目的，「に」前面用動詞連用形（名詞也可：買い物に行く）。 [U04]`
  - 每張卡的 `Uxx` 必須真實存在於 `grammar_DB.js`（`U01～U53`、`S01～S08`），沒有對應章節就留空 `[]`，不要硬湊。
  - 寫完後執行 `--parse`，**`文法講解品質警告` 必須壓到最低**（過短、缺變化拆解、缺用途標籤、卡片比單元少）；仍有警告的句子要逐句補強或確認是刻意精簡（如單純終助詞 `よ`）後才繼續。

### 2. 解析與文字健檢（`--parse`）
在 `conversation_audio_pipeline/jp_audio_pipeline/` 執行：
```bash
.venv/bin/python main.py --parse --input input/<目標>
# 多檔合併成同一課：--input input/<分類>/<單元>/*.txt
```
檢查產出的 `output/<lesson>/raw_blocks.json`：
- 每句 `ruby_segments` 含漢字時應成功拆出讀音 `r`（若退回整句單段 `r=null` 且句中含漢字，代表原檔 `假名：` 有誤植或助詞沒轉音，必須修正原檔後重跑 `--parse`）。
- 檢查 `grammar[].refs` 無不存在的單元 ID，且確認 `unittest`：`.venv/bin/pytest -v tests/test_pipeline.py` 通過。
- 查看 `--parse` 最後輸出的「文法講解品質健檢」；有警告代表講解仍太簡略，回到步驟 1 的「文法講解深化重寫」補強後重跑。

### 3. 自動補齊單字庫與專有名詞庫（不用詢問，直接補齊）
比對新對話中所有 `vocab_drills` 與根目錄 `vocab_N5.js～vocab_N1.js`、`vocab_proper.js`：
- 若發現一般正式單字尚未收錄，**不用詢問使用者，直接自動補齊到 `vocab_N*.js`**（純數字時間詞、單獨助詞、`する`／`来る` 等非詞典獨立收錄項目除外；依 `lyrics/vocab_prompt.template.md` 與 `add_vocab_from_lyrics.py` 規範撰寫原創例句並計算 UniDic 重音，絕不抄錄對話原句）。
- 若對話出現**專有名詞**（地名 `地名`、料理餐點 `菜色`／`居酒屋`、飲品 `飲品`、地標設施 `地標設施`、交通路線 `交通路線`、品牌店名等），請自動收錄至根目錄 `vocab_proper.js`（`window.VOCAB_DB.PROPER`，ID 為 `PROPER_xxx`，`notes: "專有名詞"`，依情境標記 `categories`，例句須原創不可抄對話）。
- 補齊後立刻執行：
  1. `uv run --with edge-tts --with requests --with fugashi --with unidic-lite python3 download_audio.py`（自動掃描所有 `vocab_*.js` 生成單字、中文與例句 MP3，並更新 `audio/tts_manifest.json`）
  2. `python3 pack_audio_import.py`（更新根目錄 `audio_extra.zip`）
  3. 更新 `index.html` 的 `vocab_*.js?v=` 快取版本號。

### 4. 語音編譯（`--compile`）
1. **預設引擎（Edge TTS 日語聲優，零安裝）**：
   - `main.py --compile` 預設使用 `--jp-backend edge`（`翔太 → ja-JP-KeitaNeural`、`美咲 → ja-JP-NanamiNeural`），不需本機引擎、不佔用磁碟空間，嚴禁擅自下載 VOICEVOX Engine。
   - 編譯指定課程或全量編譯：
     ```bash
     .venv/bin/python main.py --compile --lesson <slug>
     # 或編譯全部課程：.venv/bin/python main.py --compile --all
     ```
   - 驗證每課 `output/<slug>/lesson.json`、`lines/*.mp3`（44.1kHz Mono）與 `output/index.json` 皆齊全。
   - 註：`--compile` 會自動呼叫 `src/vocab_matcher.py`（UniDic）寫入每句的 `auto_vocab_ids`；若日後單獨更新了 `vocab_*.js`，可執行 `.venv/bin/python main.py --enrich-vocab` 原地刷新所有 `lesson.json` 的 `auto_vocab_ids`（無需重錄 MP3），再重跑 `pack_conversations.py`。
2. **選用模式（VOICEVOX Engine，僅在使用者主動明確要求時）**：
   - 若使用者於當前對話明確指定使用 VOICEVOX 並同意在本機啟動／安裝，才可改加 `--jp-backend voicevox`（需先確認本機 `http://127.0.0.1:50021` 可連線；結束後務必關閉服務，並依使用者指示清理暫存檔）。

### 5. 打包手機離線匯入包（`pack_conversations.py`）與寫入 `state.json`
1. 在倉庫根目錄執行打包：
   ```bash
   cd /Users/chengwei/Documents/Japanese-Vocabulary-APP
   python3 pack_conversations.py
   ```
   確認 `conversation_pack.zip` 內包含最新 `manifest.json`、`lessons/<slug>/lesson.json` 與 `lines/*.mp3`（無 Podcast 音檔）。
2. **更新 `state.json` 狀態紀錄（必做）**：
   回到 `conversation_audio_pipeline/jp_audio_pipeline/`，為本次每個已完成編譯的課程檔案執行 `--record-state`（務必帶入搬移前原始檔的 `--original-name` 與 `--raw-md5`，下次 `--scan` 才會自動略過並攔截重複丟檔）：
   ```bash
   .venv/bin/python main.py --record-state \
     --input input/<劇情名稱>/<編號>_<單元名>.txt \
     --lesson <slug> \
     --category "<劇情名稱>" \
     --title "<編號> <單元標題>" \
     --tags "<標籤1,標籤2>" \
     --original-name "<原始檔名>" \
     --raw-md5 "<原始 raw_md5>"
   ```
   （若是多檔合併成同一課，每個小節 `.txt` 可分別執行一次 `--record-state` 並指向同一個 `--lesson`。）
   最後跑一次 `.venv/bin/python main.py --status` 確認狀態齊全。

### 6. 全量回歸測試與（依要求）Commit
1. 執行：
   - `(cd conversation_audio_pipeline/jp_audio_pipeline && .venv/bin/pytest -v tests/test_pipeline.py)`
   - `uv run --with fugashi --with unidic-lite python3 verify_grammar.py`
   - `/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc test_conjugation_engine.js`
2. 確認 `git status -u --short` 無任何 `input/`、`output/`、`state.json`、`voicevox_engine/`、`*.zip` 洩漏。
3. 若本次有異動到**公開檔案**（例如更新 `README.md`、`index.html`、`src/*.py`、`vocab_N*.js`、`audio/tts_manifest.json`）且使用者要求 commit，依照倉庫 Conventional Commits + `Signed-off-by` 格式提交（預設不主動 `git push`）。
