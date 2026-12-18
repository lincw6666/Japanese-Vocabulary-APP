# 任務目標：建構 macOS ARM64 零 API Key 混合雙引擎日語教學音訊管線（VOICEVOX + edge-tts）

請在目前工作目錄建立一個模組化、可重入（Idempotent）的 Python 3.11+ 音訊自動化管線，將結構化的日語對話教材轉換為「自然日語朗讀 ＋ 台灣繁體中文雙人 Podcast 語感講解 ＋ 單字跟讀迴圈」的教學 MP3 與精準毫秒時間軸 JSON。

> **重要架構原則（零外部 LLM API Key）**：
> 本專案**不使用** `google-genai` 套件，也不需要 `GEMINI_API_KEY`。劇本擴寫階段由 **Antigravity Agent 本身**直接讀取解析後的 JSON 並生成 Podcast 講解劇本。

---

## 一、 環境檢查與專案結構

### 1. 前置依賴驗證
- 檢查系統是否已安裝原生 ARM64 的 `ffmpeg` 與 `ffprobe`（若無則提示透過 `brew install ffmpeg` 安裝）。
- 建立虛擬環境 `.venv` 並安裝依賴：`edge-tts`、`aiohttp`、`pydantic`、`python-dotenv`、`pytest`。
- 啟動音訊編譯前執行 Health Check，呼叫 `GET http://127.0.0.1:50021/speakers` 確認本地 VOICEVOX Engine 運行中，並**動態解析**角色名稱對應的「ノーマル」style ID（嚴禁寫死魔術數字 ID）：
  - `翔太` $\rightarrow$ `玄野武宏`（ノーマル）
  - `美咲` $\rightarrow$ `四国めたん`（ノーマル）
  - `Podcast 行內日文範例與單字` $\rightarrow$ `春日部つむぎ`（ノーマル）

### 2. 目錄架構
```text
jp_audio_pipeline/
├── .env.example             # VOICEVOX_URL=http://127.0.0.1:50021
├── requirements.txt
├── input/
│   └── sample_lesson.txt    # 內建下方提供的 001～002 測試範本
├── output/                  # 產出 raw_blocks.json, lesson_script.json, final_lesson.mp3, timestamps.json
├── .cache_audio/            # SHA-256 內容定址快取（44.1kHz Mono .flac）
├── src/
│   ├── __init__.py
│   ├── models.py            # Pydantic v2 資料結構與 Schema 驗證
│   ├── parser.py            # 確定性 Regex AST 文本解析器
│   ├── tts_backends.py      # VOICEVOX / edge-tts 雙引擎封裝、SHA-256 快取與 EBU R128 響度對齊
│   └── stage2_compile.py    # 確定性時間軸狀態機、行內防呆與 ffmpeg 無損拼接器
├── tests/
│   └── test_pipeline.py     # 解析器、行內標籤切分與時間軸累加單元測試
└── main.py                  # CLI 入口（支援 --parse / --compile --block-size 3）
```

---

## 二、 三段式管線工作流與工程規格

### Step 1：確定性文本解析與切塊（`python main.py --parse`）
實作 `src/parser.py`，精準解析以下輸入格式（支援多句連續輸入）：
```text
001｜翔太日文：ふぅ、今日の授業もやっと終わったね！マジで疲れた〜。假名：ふぅ、きょうの じゅぎょうも やっと おわったね！まじで つかれた〜。中文：呼——，今天的課也終於結束了呢！真的好累～。
- 🔍 文法簡析：今日の授業 用 の 連接名詞；終わった・疲れた 為動詞普通體過去式（た形）；句尾 ね 尋求共鳴。
- 📖 文法單元：U13 名詞與所屬助詞の、U17 動詞時態基礎（た形）、U06 終助詞 よ・ね
- 📝 使用單字：今日（きょう／今天）[N5]、授業（じゅぎょう／上課）[N5]、やっと（／終於）[N4]、終わる（おわる／結束）[N5]、疲れる（つかれる／疲累）[N5]
```
- **解析規則**：
  - 擷取 `line_id`（如 `"001"`）、`speaker`（如 `"翔太"`）、`jp_text`、`kana_text`、`cn_text`、`grammar_notes`。
  - 忽略 `📖 文法單元` 行（不納入語音朗讀）。
  - 解析 `📝 使用單字`：以 `、` 分割，用 Regex 精準拆出 `word`、`kana`（若括號內 `/` 前為空如 `やっと（／終於）`，則 `kana` 設為 `word` 本身）、`meaning`、`level`。
  - 依 `block_size`（預設 `3` 句）切分為多個 `Block`，輸出結構化骨架至 `output/raw_blocks.json`。

---

### Step 2：由 Antigravity Agent 直接撰寫雙人 Podcast 語感劇本
執行完 `--parse` 後，請**由你（Antigravity Agent）親自讀取 `output/raw_blocks.json`**，為每個 `Block` 內的每一句話擴寫台灣繁體中文的「雙人 Podcast 語感講解」，並將符合 `LessonScript` Schema 的完整結果直接寫入 `output/lesson_script.json`：
- **雙主持人設定**：
  - `Host A`（學員視角）：提出台灣學習者常犯的直譯盲點、近義詞混淆或語氣疑惑。
  - `Host B`（日語教練）：用自然口語拆解**語感眉角**（例如：主觀 vs. 客觀原因、朋友常體與職場敬語邊界、語尾助詞的情緒溫度）。
- **嚴格行內語言標籤規範**：
  - 凡是在中文對談中出現的任何日文單字、假名或短句，**必須**使用 `<jp>日文內容</jp>` 包覆（例如：`這裡用 <jp>マジで</jp> 很口語，對主管要改說 <jp>本当に</jp>`）。
- **完整保留欄位**：保留原本的 `dialogue_lines` 與 `vocab_drills` 陣列，確保下游狀態機可直接消費。

---

### Step 3：確定性雙引擎音訊編譯（`python main.py --compile`）

#### 1. 混合雙聲道引擎與響度標準化快取（`src/tts_backends.py`）
- **VOICEVOX Client（非同步 `aiohttp`）**：
  - 兩階段呼叫：`POST /audio_query?text=...&speaker={id}` $\rightarrow$ 修改回傳 JSON 的 `speedScale`（步驟 A 為 `1.0`、步驟 B 慢速重播為 `0.85`、行內範例與單字為 `0.90`）與 `volumeScale=1.0` $\rightarrow$ `POST /synthesis?speaker={id}` 取得 WAV。
- **`edge-tts` Client（非同步 + 限流保護）**：
  - `Host A`：`zh-TW-HsiaoChenNeural`（`rate="+5%"`）
  - `Host B`：`zh-TW-YunJheNeural`（`rate="+0%"`）
  - 使用 `asyncio.Semaphore(3)` 限制最大併發連線數，並實作指數退避重試（Exponential Backoff，最多 3 次）防止網路瞬斷或限流。
- **內容定址快取與 EBU R128 響度對齊**：
  - 計算 `cache_key = sha256(f"{engine}|{voice_id}|{speed}|{text}".encode()).hexdigest()`。
  - 快取路徑：`.cache_audio/{cache_key}.flac`。若命中快取直接跳過合成。
  - 若未命中，透過 `ffmpeg` 統一轉碼為 **`44100Hz`、`1 channel (Mono)`、FLAC 無損壓縮格式**，並套用 EBU R128 響度正規化濾鏡 `-af loudnorm=I=-16:TP=-1.5:LRA=11`，消除 VOICEVOX 與 `edge-tts` 之間的音量落差。
  - 預先生成並快取標準靜音片段（`120ms`, `300ms`, `400ms`, `500ms`, `700ms`, `1000ms` 的 `44100Hz` Mono `.flac`）。

#### 2. 確定性音訊狀態機與防呆（`src/stage2_compile.py`）
- **行內標籤防呆（Guardrail）**：實作 `sanitize_inline_jp_tags(text)`，針對 `<jp>...</jp>` 以外的文字使用 Regex `([\u3040-\u309F\u30A0-\u30FFー]+)` 掃描；若發現漏標的裸露平假名／片假名，自動補上 `<jp>...</jp>`。
- **每個 `Block` 的狀態機渲染流程**（以 `ffprobe` 精準累加每個 `.flac` 片段的實際毫秒數）：
  1. **步驟 A（`STATE_A_FULL_READING`：自然完整朗讀）**：
     - 依序朗讀該 `Block` 內所有句子的 `jp_text`（VOICEVOX 原角色，`speed=1.0`），句間插入 `400ms` 靜音。
     - 記錄每句在步驟 A 的 `start_ms` 與 `end_ms`。
  2. **過場（`TRANSITION`）**：
     - 插入 `1000ms` 靜音。
  3. **步驟 B（`STATE_B_BREAKDOWN`：逐句 Podcast 講解 ＋ 單字跟讀迴圈）**：
     - 針對該 `Block` 內的每一句執行：
       1. **慢速重播**：VOICEVOX 原角色以 `speed=0.85` 重唸該句 `jp_text` $\rightarrow$ 插入 `500ms` 靜音。
       2. **雙主持 Podcast 拆解**：遍歷 `turns`，用 Regex `(<jp>.*?</jp>)` 切分字串：
          - 一般中文 Token $\rightarrow$ 對應主持人 `edge-tts`。
          - `<jp>...</jp>` Token $\rightarrow$ `120ms` 靜音 $\rightarrow$ VOICEVOX 講師聲線（`speed=0.90`）朗讀日文 $\rightarrow$ `120ms` 靜音。
       3. **確定性單字帶唸迴圈（`vocab_drills`）**：遍歷該句所有單字，每個單字嚴格執行：
          - VOICEVOX 講師聲線（`speed=0.90`）唸 `word`
          - $\rightarrow$ `700ms` 靜音（留給學習者跟讀）
          - $\rightarrow$ VOICEVOX 講師聲線（`speed=0.90`）再複誦一次 `word`
          - $\rightarrow$ `300ms` 靜音
          - $\rightarrow$ `Host B`（`edge-tts`）唸 `meaning`
          - $\rightarrow$ `500ms` 靜音
     - 記錄每句在步驟 B 的 `start_ms` 與 `end_ms`。
- **最終輸出**：
  - 使用 `ffmpeg -f concat -safe 0` 將所有 `.flac` 片段無縫合併並編碼為 `output/final_lesson.mp3`（`44100Hz`, `192kbps` CBR）。
  - 輸出 `output/timestamps.json`，包含每句 `line_id` 對應的 `step_a: {start_ms, end_ms}` 與 `step_b: {start_ms, end_ms}`。

---

## 三、 測試資料與端到端驗收標準

請完成程式碼後，自動執行以下驗收流程並回報結果：

1. **單元測試**：執行 `pytest tests/test_pipeline.py`，驗證 Regex 解析器（含空假名處理）、裸露假名自動補標籤防呆函式、以及時間軸累加邏輯全數通過。
2. **寫入測試範本**：將以下 001～002 句對話寫入 `input/sample_lesson.txt`：
   ```text
   001｜翔太日文：ふぅ、今日の授業もやっと終わったね！マジで疲れた〜。假名：ふぅ、きょうの じゅぎょうも やっと おわったね！まじで つかれた〜。中文：呼——，今天的課也終於結束了呢！真的好累～。
   - 🔍 文法簡析：今日の授業 用 の 連接名詞；終わった・疲れた 為動詞普通體過去式（た形）；句尾 ね 尋求共鳴。
   - 📖 文法單元：U13 名詞與所屬助詞の、U17 動詞時態基礎（た形）、U06 終助詞 よ・ね
   - 📝 使用單字：今日（きょう／今天）[N5]、授業（じゅぎょう／上課）[N5]、やっと（／終於）[N4]、終わる（おわる／結束）[N5]、疲れる（つかれる／疲累）[N5]
   002｜美咲日文：本当だね。今日の英語、すごく難しかったよ。假名：ほんとうだね。きょうの えいご、すごく むずかしかったよ。中文：真的呢。今天的英文超級難的喔。
   - 🔍 文法簡析：難しかった 為い形容詞過去式（去い＋かった）；句尾 よ 表達個人感受與強調；復現 今日 與 の。
   - 📖 文法單元：U03 形容詞變化大全、U06 終助詞 よ・ね、U13 名詞與所屬助詞の
   - 📝 使用單字：本当（ほんとう／真的）[N5]、英語（えいご／英文）[N5]、難しい（むずかしい／困難的）[N5]
   ```
3. **端到端執行**：
   - 執行 `python main.py --parse --input input/sample_lesson.txt` 產出 `output/raw_blocks.json`。
   - 由你親自讀取 `output/raw_blocks.json` 並撰寫雙人 Podcast 語感講解，存檔為 `output/lesson_script.json`。
   - 執行 `python main.py --compile` 產出 `output/final_lesson.mp3` 與 `output/timestamps.json`。
4. **音軌驗證**：使用 `ffprobe` 驗證 `output/final_lesson.mp3` 音軌有效，且總時長與 `output/timestamps.json` 最後一筆 `end_ms` 誤差在 `50ms` 以內。