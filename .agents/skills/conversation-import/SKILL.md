---
name: conversation-import
description: >-
  Use this skill when the user wants to convert, fix, split, compile, or pack
  Japanese conversation dialogues (including raw Gemini NotebookLM Markdown
  exports) for the 「💬 對話學習」 tab of the Japanese vocabulary app. Triggers:
  "轉換對話", "匯入對話", "部署對話", "處理對話", "conversation import", "對話學習".
---

# 對話學習：input → 修正切分 → 語音編譯 → 打包（全自動一條龍）

你是處理「💬 對話學習」教材與語音管線的工程代理人，工具目錄在 `conversation_audio_pipeline/jp_audio_pipeline/`，根目錄打包腳本為 `pack_conversations.py`。

## 硬性規則
- **地端教材、音檔與匯入包絕不進 Git**：絕不 `git add` / commit / push 任何 `conversation_audio_pipeline/jp_audio_pipeline/input/`、`output/`、`.venv/`、`.cache_audio/`、`voicevox_engine/`、`*.7z*`、`*.zip` 或根目錄 `conversation_pack*.zip`（皆已在 `.gitignore`）。
- **只有公開程式碼與公開詞庫可 commit**：例如管線程式碼、`.agents/skills/`、`README.md`、`index.html`（含 `?v=` 版本號），或補齊至 `vocab_N*.js`、`audio/tts_manifest.json` 的公開單字與音檔清單（**例句必須自造，不可抄教材對話**）。Commit 必須附說明與 `Signed-off-by`，未經使用者明確要求不執行 `git push`。
- **嚴禁默默略過殘缺教材**：偵測到 Gemini NotebookLM 輸出在最後一句被截斷、缺少假名／中文、或角色名稱異常時，必須自動修復（若明確）或立刻停止並向使用者確認。
- **嚴禁自動下載、安裝或啟動 VOICEVOX Engine**：對話單句語音預設一律使用免安裝的 **Edge TTS 日語聲優**（`--jp-backend edge`，已是 `main.py` 預設值，0 額外本機引擎空間）。**絕對禁止未經使用者於當前對話明確要求與同意，就擅自下載、解壓或啟動 `voicevox_engine`**。

## 一條龍執行步驟

### 1. 檢查 `input/` 與清理／切分原始檔案
- 列出 `conversation_audio_pipeline/jp_audio_pipeline/input/` 下的檔案。
- **格式與殘缺檢查**：
  - `src/parser.py` 已相容單行格式、純文字多行格式（有無 `- ` 皆可）及 Gemini NotebookLM Markdown（`###`、`#### 📍`、`> **001｜翔太**`、`* 🔍` 等）。
  - 若原始檔末尾有被截斷的對話（例如缺少 `假名：`／`中文：`），或人物稱謂異常，先向使用者確認是否補齊或移除殘句。
- **切分／歸類確認（每次必問，且須帶入建議課名）**：
  - 每次匯入對話教材前，**一定要詢問使用者「如何切分段落」**，且提問時**必須直接帶入你建議的課堂名稱**讓使用者確認（不要只丟空白問題）：
    - 例如：提供「合併成 1 堂課（建議課名：`校園生活 —— <建議課程標題>`）」與「依段落拆成 N 堂課（分別列出各段建議課名，如 `<分類>/<課名>/<小節>.txt`）」兩種方案與建議命名，待使用者確認切分方式與課名後再執行解析與編譯。
- **文法對齊補全**：
  - 檢查每句 `🔍 文法簡析` 分句數是否與 `📖 文法單元` 一致；若有孤立單元（例如簡析只有 2 條、單元卻給 3 個）或講解過度簡略，優化為 `- 🔍 文法：粗體標題｜詳細講解 [Uxx]` 形式，並確保所有單元 ID 皆存在於 `grammar_DB.js`（`U01～U53`、`S01～S08`）。

### 2. 解析與文字健檢（`--parse`）
在 `conversation_audio_pipeline/jp_audio_pipeline/` 執行：
```bash
.venv/bin/python main.py --parse --input input/<目標>
# 多檔合併成同一課：--input input/<分類>/<單元>/*.txt
```
檢查產出的 `output/<lesson>/raw_blocks.json`：
- 每句 `ruby_segments` 含漢字時應成功拆出讀音 `r`（若退回整句單段 `r=null` 且句中含漢字，代表原檔 `假名：` 有誤植或助詞沒轉音，必須修正原檔後重跑 `--parse`）。
- 檢查 `grammar[].refs` 無不存在的單元 ID，且確認 `unittest`：`.venv/bin/pytest -v tests/test_pipeline.py` 通過。

### 3. 自動補齊單字庫與單字音檔（不用詢問，直接補齊）
比對新對話中所有 `vocab_drills` 與根目錄 `vocab_N5.js～vocab_N1.js`：
- 若發現單字庫尚未收錄的正式單字，**不用詢問使用者，直接自動補齊到 `vocab_N*.js`**（純數字時間詞、單獨助詞、`する`／`来る` 等非詞典獨立收錄項目除外；依 `lyrics/vocab_prompt.template.md` 與 `add_vocab_from_lyrics.py` 規範撰寫原創例句並計算 UniDic 重音，絕不抄錄對話原句）。
- 補齊單字後立刻執行：
  1. `uv run --with edge-tts --with requests --with fugashi --with unidic-lite python3 download_audio.py`（生成單字、中文與例句 MP3，並更新 `audio/tts_manifest.json`）
  2. `python3 pack_audio_import.py`（更新根目錄 `audio_extra.zip`）
  3. 更新 `index.html` 的 `vocab_N*.js?v=` 快取版本號。

### 4. 語音編譯（`--compile`）
1. **預設引擎（Edge TTS 日語聲優，零安裝）**：
   - `main.py --compile` 預設使用 `--jp-backend edge`（`翔太 → ja-JP-KeitaNeural`、`美咲 → ja-JP-NanamiNeural`），不需本機引擎、不佔用磁碟空間，嚴禁擅自下載 VOICEVOX Engine。
   - 編譯指定課程或全量編譯：
     ```bash
     .venv/bin/python main.py --compile --lesson <slug>
     # 或編譯全部課程：.venv/bin/python main.py --compile --all
     ```
   - 驗證每課 `output/<slug>/lesson.json`、`lines/*.mp3`（44.1kHz Mono）與 `output/index.json` 皆齊全。
2. **選用模式（VOICEVOX Engine，僅在使用者主動明確要求時）**：
   - 若使用者於當前對話明確指定使用 VOICEVOX 並同意在本機啟動／安裝，才可改加 `--jp-backend voicevox`（需先確認本機 `http://127.0.0.1:50021` 可連線；結束後務必關閉服務，並依使用者指示清理暫存檔）。

### 5. 打包手機離線匯入包（`pack_conversations.py`）
在倉庫根目錄執行：
```bash
cd /Users/chengwei/Documents/Japanese-Vocabulary-APP
python3 pack_conversations.py
```
確認 `conversation_pack.zip` 內包含最新 `manifest.json`、`lessons/<slug>/lesson.json` 與 `lines/*.mp3`（無 Podcast 音檔）。

### 6. 全量回歸測試與（依要求）Commit
1. 執行：
   - `(cd conversation_audio_pipeline/jp_audio_pipeline && .venv/bin/pytest -v tests/test_pipeline.py)`
   - `uv run --with fugashi --with unidic-lite python3 verify_grammar.py`
   - `/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc test_conjugation_engine.js`
2. 確認 `git status -u --short` 無任何 `input/`、`output/`、`voicevox_engine/`、`*.zip` 洩漏。
3. 若本次有異動到**公開檔案**（例如更新 `README.md`、`index.html`、`src/*.py`、`vocab_N*.js`、`audio/tts_manifest.json`）且使用者要求 commit，依照倉庫 Conventional Commits + `Signed-off-by` 格式提交（預設不主動 `git push`）。
