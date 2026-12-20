# 日語對話學習音訊管線（`jp_audio_pipeline`）

macOS ARM64 在地化、零外部 API Key 的日語對話與單句語音自動化管線：
- **日語角色語音**：預設使用免安裝的 **Edge TTS 日語聲優**（`--jp-backend edge`，翔太＝`ja-JP-KeitaNeural`、美咲／講師＝`ja-JP-NanamiNeural`）；亦支援選用本地 `VOICEVOX Engine`（`--jp-backend voicevox`，翔太＝`玄野武宏`、美咲＝`四国めたん`、講師示範＝`春日部つむぎ`）。
- **App 整合輸出**：自動切出漢字振假名（`<ruby>`）、擷取文法單元按鈕（`grammar_refs`）、輸出每句獨立 `lines/*.mp3` 與 `lesson.json`，並打包為 `conversation_pack.zip` 供主 App「💬 對話學習」分頁離線匯入。
- **品質與快取**：SHA-256 內容定址 `.flac` 快取（`44100Hz` Mono `s16`）、首尾無聲裁切與 EBU R128 響度對齊（`loudnorm=I=-16:TP=-1.5:LRA=11`）。

---

## 一、 目錄結構

```text
jp_audio_pipeline/
├── .env.example             # 環境變數範本（VOICEVOX_URL / 選用 EDGE_VOICE_*）
├── .gitignore               # 排除 .venv/、voicevox_engine/、.cache_audio/、state.json、output/ 等
├── pyproject.toml           # pytest 設定（pythonpath = ["."]）
├── requirements.txt         # Python 套件清單
├── main.py                  # CLI 入口（--scan / --status / --record-state / --parse / --compile / --with-podcast）
├── README.md                # 本操作手冊（SOP）
├── state.json               # 本機匯入紀錄（raw_md5 / processed_md5，不進 git）
├── input/
│   └── sample_lesson.txt    # 測試教材範本（平時新檔直接丟 input/ 根目錄即可）
├── output/                  # 多課程輸出目錄（每課獨立資料夾，總目錄 index.json 供 App 讀取）
│   ├── index.json
│   └── sample_lesson/       # <lesson_slug>/：raw_blocks.json, lesson.json, lines/*.mp3
├── .cache_audio/            # SHA-256 快取與標準靜音片段（44.1kHz Mono s16 FLAC）
├── .venv/                   # uv 建構的 Python 3.12 虛擬環境
├── voicevox_engine/         # 獨立版 macOS ARM64 VOICEVOX Engine（v0.26.2）
├── src/
│   ├── __init__.py
│   ├── models.py            # Pydantic v2 Schema（RawLesson, LessonScript, CompiledLesson 等）
│   ├── parser.py            # 確定性 Regex 文本解析器與漢字假名對齊
│   ├── state.py             # 雙重 MD5 狀態追蹤（scan / status / record-state）
│   ├── tts_backends.py      # Edge TTS（預設）/ VOICEVOX 引擎封裝、靜音裁切與 EBU R128 正規化
│   └── stage2_compile.py    # 單句 MP3 輸出、多課程索引與可選 Podcast 狀態機
└── tests/
    └── test_pipeline.py     # 解析器、對齊、標籤防呆、聲線解析與多課程單元測試
```

---

## 二、 環境確認與選用設定

日常工作目錄請切至：

```bash
cd /Users/chengwei/Documents/Japanese-Vocabulary-APP/conversation_audio_pipeline/jp_audio_pipeline
```

- **系統工具**：需已安裝原生 ARM64 `ffmpeg` 與 `ffprobe`（`ffmpeg -version`）。
- **Python 虛擬環境**：使用 `uv` 建立於 `.venv/`（Python 3.12）。若日後重裝依賴：
  ```bash
  uv venv --python 3.12 .venv
  uv pip install --python .venv/bin/python -r requirements.txt
  ```

### 選用：安裝／重裝本地 VOICEVOX Engine（macOS ARM64）

為節省本機硬碟空間，目前未常駐保留 `voicevox_engine/`（約 2.1 GB）；日後要生成新對話語音時再重裝即可：

1. 前往官方 Release 頁面下載最新 `voicevox_engine-macos-arm64-*.7z.001`（`https://github.com/VOICEVOX/voicevox_engine/releases`），並比對頁面提供的 `sha256` 摘要（可用 `shasum -a 256 <archive>` 驗證）。
2. 解壓至本目錄下的 `voicevox_engine/` 並刪除壓縮檔：
   ```bash
   mkdir -p voicevox_engine
   bsdtar --strip-components 1 -xf voicevox_engine-macos-arm64-*.7z.001 -C voicevox_engine
   rm -f voicevox_engine-macos-arm64-*.7z.001
   ```

---

## 三、 日常新增對話課程 SOP（不含 Podcast）

> **快速模式（推薦）**：平常只要把新的對話檔（`.txt` / `.md`，例如從 **Gemini NotebookLM** 貼出的內容）直接丟進 `input/` 根目錄（不必自己建子資料夾或改檔名），再輸入 **`/conversation-import`**，Agent 會執行 `--scan` 只挑出新增或異動的檔案，一次跟你確認「分類資料夾＋重新命名檔名＋切分方式與課名」，接著自動歸檔、深化文法講解、補齊單字庫與音檔、以 Edge TTS 編譯、打包 `conversation_pack.zip` 並寫入 `state.json`。

### Step 0｜確認新檔狀態與準備教材文本（支援 NotebookLM Markdown、單／多行格式、多檔合併）

平常直接把新檔丟進 `input/` 即可；可用下列指令隨時查看進度：

```bash
.venv/bin/python main.py --scan     # 掃描新檔、重複檔、異動檔與已略過檔
.venv/bin/python main.py --status   # 查看 state.json 所有已記錄的課程
```

歸檔後的目錄擺放方式（Agent 會自動整理）：

1. **獨立單元**：`input/sample_lesson.txt` ➔ 劇情為 `未分類`、單元名為 `sample_lesson`。
2. **連續劇情（推薦）**：`1 個 sub_folder ＝ 1 部連續劇情`，各集依 `01_`, `02_`, `03_...` 順編，並在檔頭用 `# 標籤：` 標註場景主題（支援一集多標籤，供 App 跨劇情篩選）：
   - `input/翔太與美咲的日常/01_週五放學後的教室.txt`（`# 標籤：校園生活`）
   - `input/翔太與美咲的日常/02_走出校門與超商結帳.txt`（`# 標籤：校園生活, 超商購物`）
   - `input/翔太與美咲的日常/03_百貨公司服飾與買鞋.txt`（`# 標籤：購物逛街`）
3. **劇情內多檔合併成同一集**：把多份對話放進同一個單元資料夾（如 `input/翔太與美咲的日常/01_下課閒聊/01_教室裡.txt`、`02_走廊上.txt`），自動合併並連續重編句子編號 `001, 002, ...`。

每份 `.txt` 檔內格式如下（最上方的 `# 分類：`／`# 標題：`／`# 標籤：`／`# 小節：` 均為選填）：

```text
# 分類：翔太與美咲的日常
# 標題：01 週五放學後的教室
# 標籤：校園生活, 超商購物
001｜翔太日文：...假名：...中文：...
- 🔍 文法簡析：...
- 📖 文法單元：U13 名詞與所屬助詞の、U17 動詞時態基礎（た形）
- 📝 使用單字：詞1（假名／中文意思）[級別]、詞2（／中文意思）[級別]
```

> **格式注意事項**：
> - `📖 文法單元` 中的單元代碼（如 `U13`、`U17`）會自動對應到上方 `- 🔍 文法簡析` 的各條講解並轉成與歌詞學習相同的「粗體標題＋詳細講解＋跳轉按鈕」多張小卡；也支援直接寫多行 `- 🔍 文法：粗體標題｜詳細講解 [U13, U17]`。
> - 漢字與假名會自動對齊為小字 `<ruby>` 振假名（App 內可切換平假名／片假名）。
> - 若單字本身即為純假名，括號 `/` 前可留空（如 `やっと（／終於）[N4]`），解析器會自動將讀音設為原詞。
> - 對話角色目前支援 `翔太`、`美咲`（對應 `VOICEVOX_ROLE_MAP`）。

---

### Step 1｜執行文本解析（`--parse`）

- **單一檔案**：
  ```bash
  .venv/bin/python main.py --parse --input input/校園生活/02_社團活動.txt
  ```
- **多檔合併成同一課（支援萬用字元或直接給資料夾）**：
  ```bash
  .venv/bin/python main.py --parse --input input/校園生活/01_下課閒聊/*.txt
  # 或直接指定資料夾：
  .venv/bin/python main.py --parse --input input/校園生活/01_下課閒聊
  ```
- 常用選填參數：
  - `--lesson`：自訂輸出資料夾代號（預設自動推導，如 `校園生活__01_下課閒聊`）。
  - `--category` / `--title` / `--tags`：覆蓋自動推導或檔頭的劇情名稱、單元標題與場景標籤（逗號／頓號分隔）。
  - `--output`：自訂輸出 JSON 路徑（預設 `output/<lesson>/raw_blocks.json`）。

---

### Step 2｜生成單句語音（`--compile`）

預設使用免安裝的 **Edge TTS 日語聲優**（`--jp-backend edge`：`翔太 → ja-JP-KeitaNeural`、`美咲 → ja-JP-NanamiNeural`），不需啟動任何本機服務：

```bash
# 編譯指定課程：
.venv/bin/python main.py --compile --lesson 校園生活__01_下課閒聊
# 或一次批次編譯 output/ 內全部已解析的課程：
.venv/bin/python main.py --compile --all
```

- 預設僅生成每句對話的單句音檔 `output/<lesson>/lines/*.mp3`、UI 資料 `lesson.json`，並更新總目錄 `output/index.json`。
- **快取重入**：已合成過的句子會快取於 `.cache_audio/`，重跑幾乎秒過。
- **選用 VOICEVOX 模式**：若自行啟動了本地 VOICEVOX Engine（`127.0.0.1:50021`），可加上 `--jp-backend voicevox` 切換。

完成編譯後可更新狀態紀錄（下次 `--scan` 會自動略過未變動的檔案）：

```bash
.venv/bin/python main.py --record-state \
  --input input/<分類>/<新檔名>.txt \
  --lesson <slug> \
  --category "<分類>" \
  --title "<課名>"
```

---

### Step 3｜打包並匯入手機 App「💬 對話學習」

1. **本地測試**：在專案根目錄啟動 `serve_local.py`，開啟瀏覽器切換至「💬 對話學習」分頁即可直接聽取每句語音、切換平假名／片假名小字並點看文法解析與關聯單字。
2. **打包傳送給手機 / PWA**：回到倉庫根目錄執行：
   ```bash
   cd /Users/chengwei/Documents/Japanese-Vocabulary-APP
   python3 pack_conversations.py
   ```
   會在根目錄產出累計包 `conversation_pack.zip`（內含所有已編譯課程的 `lesson.json` 與單句 MP3 `lines/*.mp3`）。透過 AirDrop / iCloud Drive 傳到手機後，在 App「💬 對話學習」分頁選擇檔案匯入即可離線使用（重複匯入會覆蓋更新）。

---

## 四、 單元測試與常見問題排查

### 執行單元測試
```bash
.venv/bin/pytest -v tests/test_pipeline.py
```

### 常見問題
1. **`無法連線至本地 VOICEVOX Engine（http://127.0.0.1:50021/speakers）`**
   - 請確認已執行 `./voicevox_engine/run --host 127.0.0.1 --port 50021`。
2. **想清除語音快取重產**
   - 直接刪除 `.cache_audio/*.flac`，下次 `--compile` 會自動重建。

---

## 附錄：未來若要重新啟用整課 Podcast 編譯（`--with-podcast`）

管線程式仍保留雙主持人 Podcast 編譯能力（預設未上線於 App）：
1. 請 **Antigravity Agent** 讀取 `output/<課程代號>/raw_blocks.json`，擴寫 `turns` 存為 `output/<課程代號>/lesson_script.json`：
   ````text
   請讀取 `conversation_audio_pipeline/jp_audio_pipeline/output/<課程代號>/raw_blocks.json`，為每個 Block 內的每一句對話撰寫台灣繁體中文的雙人 Podcast 語感講解（`turns`），並將完整 JSON 寫入 `conversation_audio_pipeline/jp_audio_pipeline/output/<課程代號>/lesson_script.json`。
   - 保留 `LessonScript` 所有原始欄位（含 `grammar_refs`、`ruby_segments`、`vocab_drills`），僅在每句補上短輪次 `turns`（Host A / Host B），日文須以 `<jp>...</jp>` 包覆且避免把中文切成單字碎片。
   - 寫入後執行：`.venv/bin/python -c "from pathlib import Path; from src.models import LessonScript; LessonScript.model_validate_json(Path('output/<課程代號>/lesson_script.json').read_text(encoding='utf-8')); print('OK')"`
   ````
2. 啟動 VOICEVOX Engine 後執行 `.venv/bin/python main.py --compile --lesson <課程代號> --with-podcast`，再用 `ffprobe` 確認 `final_lesson.mp3` 與 `timestamps.json` 誤差 ≤ 50 ms。
3. 若 `edge-tts` 的 `zh-TW-YunJheNeural` 伺服器仍異常，預設 `Host B` 為 `zh-TW-HsiaoYuNeural`（可透過 `.env` 覆蓋）。
