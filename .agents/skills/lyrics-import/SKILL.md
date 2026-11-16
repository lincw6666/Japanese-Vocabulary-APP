---
name: lyrics-import
description: >-
  Use this skill when the user wants to convert or deploy song lyrics for the
  「歌詞學習」 tab of the Japanese vocabulary app: i.e. lyrics .txt/.md files were put
  into lyrics/inbox/ and need to be turned into lyrics/s_*.json (hiragana,
  Chinese translation, grammar breakdown mapped to the grammar course, related
  vocabulary). Triggers: "轉換歌詞", "部署歌詞", "歌詞 inbox", "新增歌曲", "lyrics import".
  Never re-converts files whose MD5 did not change.
---

# 歌詞學習：inbox → 部署（全自動）

你自己就是「把歌詞轉成學習資料的 AI」，**不需要請使用者貼提示詞**。
工具腳本是專案根目錄的 `add_lyrics.py`，說明見 `lyrics/README.md`。

## 硬性規則
- **歌詞受著作權保護，只限地端**：絕不 `git add` / commit / push 任何 `lyrics/inbox/`、`lyrics/work/`、`lyrics/s_*.json`、`lyrics/index.json`、`lyrics/state.json`（皆已在 `.gitignore`）。
- **絕不修改或刪除 `lyrics/inbox/` 內的 txt／md**。
- **不得從網路抓取歌詞**（歌詞站規約禁止爬取）。歌詞只來自使用者放進 inbox 的 txt。
- 已轉換且未變動的 txt（MD5 相同）由 `--scan` 自動略過，**不要手動重轉**；使用者明確要求重轉某首時，才刪除 `lyrics/state.json` 內該檔名的紀錄後再 `--scan`。

## 步驟

1. **確認 inbox**：`ls lyrics/inbox/`。若沒有 txt，告訴使用者「請把歌詞 txt（檔名：`歌手 - 歌名.txt`）放進 `lyrics/inbox/`」後結束。檔名若沒有「 - 」，提醒使用者歌手會歸到「未分類」。
2. **掃描**：`python3 add_lyrics.py --scan`
   - 輸出會列出「已轉換略過」與「需轉換」的檔案。若「需轉換 0」→ 回報「全部已是最新，無需轉換」並結束。
   - 會在 `lyrics/work/` 產生 `batch_01.md`…，**每個 batch 檔本身就是完整的任務說明**（輸入說明、輸出格式、欄位規則、文法章節清單、歌詞原文）。
3. **逐一轉換**：對每個 `lyrics/work/batch_XX.md`：
   - 完整讀取並**嚴格照該檔指示**產生 JSON（`{"parts":[…]}`；`source`、`part` 與區塊標題一致）。
   - 把結果寫成 `lyrics/work/result_XX.json`（純 JSON）。
   - 品質重點：日文原句 `ja` 逐字照抄；`kana` 純平假名且照實際發音（は→わ 等）；羅馬拼音一律丟棄；對使用者給的平假名／中文要自己判斷真偽並在 `note` 說明修改；`grammar` 要詳細拆解，`refs` 只能用批次檔清單內的章節 ID；`words` 用辭書形且不含助詞。
   - batch 之間互相獨立，歌曲很多時可用子代理平行處理，但每個子代理只負責自己的 batch／result 檔。
4. **匯入**：`python3 add_lyrics.py --import lyrics/work/result_*.json`
   - 出現 ❌：**只修正失敗的那一段**（重新產生該 part 並覆寫對應 result 檔，或另存 `result_fix_XX.json`）後再匯入；通過的段落已保留，不必重做。重複直到沒有 ❌。
   - 輸出「尚未完成（缺段落）」時，補齊缺少的 parts 後再匯入。
5. **驗證**：
   - `python3 add_lyrics.py --check`（必須全部 ✅、錯誤 0）。
   - `python3 add_lyrics.py --status`（應全部「已轉換」）。
   - 確認 `lyrics/index.json` 已更新。
6. **補單字庫**（歌詞用到、單字庫沒有的詞）：
   - `python3 add_lyrics.py --missing-words` 會產生 `lyrics/work/vocab_in_NN.json`（舊的 vocab_in/out 會被清掉）。若顯示「沒有缺少的單字」就跳過本步。
   - 對每個 `vocab_in_NN.json`，**依 `lyrics/vocab_prompt.template.md` 的規則**產生 `lyrics/work/vocab_out_NN.json`（add／alias_existing／skip；例句必須自造，**不可抄歌詞**，因為單字庫會公開）。
   - 執行 `uv run --with fugashi --with unidic-lite python3 add_vocab_from_lyrics.py --dry-run` 檢查，無 ❌ 後去掉 `--dry-run` 正式寫入 `vocab_N*.js`（重音取自 UniDic，複合詞為估算並在 notes 標註）。
   - `python3 add_lyrics.py --rematch` 重新比對歌詞單字（並自動依詞彙 JLPT、漢字密度、進階文法與總詞量重算難易度 `Easy` / `Medium` / `Hard`）；再用 `--missing-words` 確認只剩被 skip 的詞（人名、數字、派生形）。
   - 檢查詞義：AI 給的詞義與單字庫詞義「完全沒有共同字」的配對要逐一過目（避免同音異詞誤配，例：様 vs 酔う），發現錯誤就改歌曲 JSON 的該單字並新增正確的單字庫項目。
   - 生成新單字的音檔（本機）：`uv run --with edge-tts --with requests --with fugashi --with unidic-lite python3 download_audio.py`（只補缺檔，需要幾分鐘；**不要**重新打包 `audio_packages/*.zip`，新音檔僅限地端使用）。
   - 跑 `verify_grammar.py` 與 `jsc test_conjugation_engine.js` 確認單字庫沒壞。
7. **回報給使用者**（精簡）：轉換了哪些歌、行數、略過了哪些（MD5 未變）、單字庫未收錄的數量、有 `note` 修正的行數；新增了幾個單字庫單字；並提醒：用 `serve_local.py` 開啟 App，到「🎵 歌詞學習」查看；本次**沒有也不會** commit 歌詞。
   - `lyrics/work/` 內的批次與結果檔可保留供除錯，也可在使用者同意後清除。

## 疑難排解
- AI 單次輸出太長 / JSON 被截斷：調小批次後重掃，例如 `python3 add_lyrics.py --scan --chunk-chars 600 --batch-chars 1200`（已匯入的段落不會遺失）。
- 檔案編碼亂碼：請使用者另存為 UTF-8；工具會嘗試 utf-8-sig、utf-16、cp932。
- 想先看畫面：`python3 add_lyrics.py --install-example`。
