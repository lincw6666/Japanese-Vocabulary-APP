#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""歌詞學習（僅限地端）：批次轉換 lyrics/inbox/*.txt → lyrics/s_*.json，並用 MD5 避免重複轉換。

流程：
  1. 把歌詞 txt 放進 lyrics/inbox/（檔名請用「歌手 - 歌名.txt」）
  2. python3 add_lyrics.py --scan
       → 找出「新增或內容有變動」（MD5 與紀錄不同）的 txt，產生 lyrics/work/batch_01.md …（內含提示詞＋歌詞）
  3. 把每個 batch_XX.md 整份貼給 AI，把 AI 回覆存成 lyrics/work/result_XX.json
  4. python3 add_lyrics.py --import lyrics/work/result_*.json
       → 驗證、比對單字庫、寫入 lyrics/、更新 index.json 與 MD5 紀錄
  其他：--missing-words 列出歌詞用到但單字庫缺少的詞（供補單字庫）；--rematch 單字庫更新後重新比對；--install-example 安裝內建自創範例歌曲（試用畫面）；--status 看進度；--check 驗證所有歌曲；--rebuild-index 重建 index.json
只需要 Python 標準函式庫。"""
import glob, hashlib, json, os, re, sys

BASE = os.path.dirname(os.path.abspath(__file__))
LY = os.path.join(BASE, "lyrics")
INBOX = os.path.join(LY, "inbox")
WORK = os.path.join(LY, "work")
PARTS = os.path.join(WORK, "parts")
STATE = os.path.join(LY, "state.json")      # {txt檔名: {"md5":..., "song": 歌曲檔名}}
PLAN = os.path.join(WORK, "plan.json")      # {txt檔名: {"md5":..., "parts": n}}

def jload(p, default):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default

def jdump(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

def md5_of(path):
    return hashlib.md5(open(path, "rb").read()).hexdigest()

def read_txt(path):
    b = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-16", "cp932"):
        try: return b.decode(enc)
        except UnicodeDecodeError: pass
    return b.decode("utf-8", "replace")

def split_name(fn):
    base = os.path.splitext(fn)[0]
    m = re.split(r"\s+[-－–—]\s+", base, maxsplit=1)           # 優先：「歌手 - 歌名」（前後有空白）
    if len(m) < 2: m = re.split(r"[-－–—]", base, maxsplit=1)    # 其次：「歌手-歌名」（第一個減號）
    return (m[0].strip(), m[1].strip()) if len(m) == 2 and m[0].strip() and m[1].strip() else ("未分類", base.strip())

def load_grammar():
    t = open(os.path.join(BASE, "grammar_DB.js"), encoding="utf-8").read()
    s = t.index("window.GRAMMAR_DB = ") + len("window.GRAMMAR_DB = ")
    g = json.loads(t[s:t.index("\n};", s) + 2])
    return [(x["id"], x["title"]) for x in g["scenarios"]] + [(x["id"], x["title"]) for x in g["vaultUnits"]]

_ADV_UNITS = None
def adv_units():
    """「進階文法」單元：U28~U39，以及之後新增、級別為 N3 以上的單元（用於歌曲難易度計算）。"""
    global _ADV_UNITS
    if _ADV_UNITS is None:
        t = open(os.path.join(BASE, "grammar_DB.js"), encoding="utf-8").read()
        s0 = t.index("window.GRAMMAR_DB = ") + len("window.GRAMMAR_DB = ")
        g = json.loads(t[s0:t.index("\n};", s0) + 2])
        _ADV_UNITS = {u["id"] for u in g["vaultUnits"] if u.get("level") in ("N3", "N2", "N1") or 28 <= int(u["id"][1:]) <= 39}
    return _ADV_UNITS

def load_vocab():
    by_kk, by_k, by_kana, by_id = {}, {}, {}, {}
    for lvl in ["N5", "N4", "N3", "N2", "N1", "proper"]:
        p = os.path.join(BASE, "vocab_%s.js" % lvl)
        if not os.path.exists(p): continue
        t = open(p, encoding="utf-8").read()
        for w in json.loads(t[t.index("["):t.rindex("]") + 1]):
            by_id[w["id"]] = w
            by_kk.setdefault((w["kanji"], w["kana"]), w["id"])
            by_k.setdefault(w["kanji"], []).append(w["id"])
            by_kana.setdefault(w["kana"], []).append(w["id"])
    return by_kk, by_k, by_kana, by_id

# 同音但不同詞、②規則會誤配的組合（經人工檢查）：不配對，改當「單字庫缺少的詞」處理
ALIASES = {}
FUZZY_DENY = {("もの", "もの"), ("どうか", "どうか"), ("嗚呼", "ああ")}

def to_hira(t):
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in t)

def load_aliases():
    """lyrics/word_aliases.json：{"想う|おもう": "思う|おもう", ...} 把異體寫法統一成單字庫的標準寫法（不含歌詞，可進 git）。"""
    return jload(os.path.join(LY, "word_aliases.json"), {})

def song_id(artist, title):
    return "s_" + hashlib.sha1((artist + "\n" + title).encode("utf-8")).hexdigest()[:8]

def compute_difficulty(lines):
    """依客觀語言指標計算歌曲難度，回傳 (difficulty, score)。
    維度（滿分 100）：
      1. 不重複單字平均 JLPT 權重 (N5=1..N1=5)  0~40 分
      2. 高階詞彙 (N1+N2) 佔比                   0~25 分
      3. 原句漢字密度                            0~15 分
      4. 進階文法 (U28~U39 與 N3 以上單元) 佔比    0~10 分
      5. 不重複單字總量                          0~10 分
    門檻：<40 Easy / 40~67.9 Medium / >=68 Hard
    """
    lvl_w = {"N5": 1, "N4": 2, "N3": 3, "N2": 4, "N1": 5}
    u_lvls = {"N5": 0, "N4": 0, "N3": 0, "N2": 0, "N1": 0, "UNM": 0}
    seen_words = set()
    total_chars = kanji_chars = tot_g = adv_g = 0
    for ln in lines or []:
        ja = ln.get("ja") or ""
        total_chars += len(ja)
        kanji_chars += len(re.findall(r"[\u4e00-\u9fff々]", ja))
        for g in ln.get("grammar") or []:
            tot_g += 1
            if any(r in adv_units() for r in (g.get("refs") or [])):
                adv_g += 1
        for w in ln.get("words") or []:
            key = (w.get("kanji", ""), w.get("kana", ""))
            if key in seen_words:
                continue
            seen_words.add(key)
            wid = w.get("id") or ""
            lvl = wid.split("_")[0] if "_" in wid else "UNM"
            u_lvls[lvl if lvl in lvl_w else "UNM"] += 1
    u_tot = sum(u_lvls.values()) or 1
    matched = sum(u_lvls[k] for k in lvl_w) or 1
    w_score = sum(u_lvls[k] * lvl_w[k] for k in lvl_w) / matched
    n1_2_ratio = (u_lvls["N1"] + u_lvls["N2"]) / u_tot
    kanji_ratio = kanji_chars / (total_chars or 1)
    adv_g_ratio = adv_g / (tot_g or 1)

    p_vocab = max(0.0, min(1.0, (w_score - 1.8) / 1.1)) * 40
    p_upper = max(0.0, min(1.0, (n1_2_ratio - 0.10) / 0.24)) * 25
    p_kanji = max(0.0, min(1.0, (kanji_ratio - 0.18) / 0.20)) * 15
    p_gram = max(0.0, min(1.0, (adv_g_ratio - 0.10) / 0.25)) * 10
    p_vol = max(0.0, min(1.0, (len(seen_words) - 60) / 80)) * 10
    score = round(p_vocab + p_upper + p_kanji + p_gram + p_vol, 1)
    diff = "Easy" if score < 40 else ("Medium" if score < 68 else "Hard")
    return diff, score

def rebuild_index():
    songs = []
    for fn in sorted(os.listdir(LY)):
        if fn.startswith("s_") and fn.endswith(".json"):
            p = os.path.join(LY, fn)
            d = jload(p, None)
            diff, score = compute_difficulty(d.get("lines"))
            if d.get("difficulty") != diff or d.get("difficultyScore") != score:
                d["difficulty"], d["difficultyScore"] = diff, score
                jdump(p, d)
            songs.append({"id": d["id"], "artist": d["artist"], "title": d["title"], "file": fn, "lines": len(d["lines"]), "difficulty": diff, "difficultyScore": score})
    songs.sort(key=lambda s: (s["artist"], s["title"]))
    jdump(os.path.join(LY, "index.json"), {"songs": songs})
    print("index.json 已更新：%d 首" % len(songs))

def validate_lines(lines, tag0, refs_ok, vocab):
    errs, warns, unmatched = [], [], 0
    by_kk, by_k, by_kana, vocab_by_id = vocab
    if not isinstance(lines, list) or not lines: return ["%s lines 必須是非空陣列" % tag0], warns, 0
    for i, ln in enumerate(lines):
        tag = "%s 第 %d 行" % (tag0, i + 1)
        for k in ("ja", "kana", "zh"):
            if not isinstance(ln.get(k), str) or not ln[k].strip(): errs.append("%s 缺少 %s" % (tag, k))
        if isinstance(ln.get("kana"), str):
            if re.search(r"[A-Za-z]", ln["kana"]): errs.append("%s kana 含英文字母（疑似羅馬拼音）：%s" % (tag, ln["kana"]))
            elif re.search(r"[\u4e00-\u9fff]", ln["kana"]): errs.append("%s kana 含漢字，應為純平假名：%s" % (tag, ln["kana"]))
        if not ln.get("grammar"): warns.append("%s 沒有文法解析" % tag)
        for g in ln.get("grammar") or []:
            if not g.get("point") or not g.get("explain"): errs.append("%s 有文法項缺 point/explain" % tag)
            for r in g.get("refs") or []:
                if r not in refs_ok: errs.append("%s 文法章節 %s 不存在（只能用文法課程內的 S／U 編號，見批次檔的章節清單）" % (tag, r))
        for w in ln.get("words") or []:
            if not (w.get("kanji") and w.get("kana") and w.get("meaning")): errs.append("%s 有單字缺 kanji/kana/meaning：%s" % (tag, w)); continue
            w["kana"] = to_hira(w["kana"])                      # 單字庫的 kana 一律是平假名（外來語也是：ドア→どあ）
            al = ALIASES.get(w["kanji"] + "|" + w["kana"])
            if al: w["kanji"], w["kana"] = al.split("|")        # 異體寫法 → 標準寫法
            wid = by_kk.get((w["kanji"], w["kana"]))   # ① 「漢字＋讀音」完全一致
            if not wid and (w["kanji"], w["kana"]) not in FUZZY_DENY:   # ② 讀音相同且「其中一邊是純假名寫法」（良い↔いい、出来る↔できる、僕↔ぼく），且候選唯一
                c = [i for i in by_kana.get(w["kana"], []) if vocab_by_id[i]["kanji"] == w["kana"] or w["kanji"] == w["kana"]]
                wid = c[0] if len(set(c)) == 1 else None   # 兩邊都是漢字（様 vs 酔う）或有多個同音候選 → 不配對
            if wid: w["id"] = wid
            else: w.pop("id", None); unmatched += 1
    return errs, warns, unmatched

# ---------------------------------------------------------------- scan
def chunk_text(text, max_chars):
    blocks = [b.strip("\n") for b in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")) if b.strip()]
    flat = []
    for b in blocks:                      # 單一段落過長 → 依行再切
        if len(b) <= max_chars: flat.append(b); continue
        cur = ""
        for line in b.split("\n"):
            if cur and len(cur) + len(line) + 1 > max_chars: flat.append(cur); cur = ""
            cur += ("\n" if cur else "") + line
        if cur: flat.append(cur)
    chunks, cur = [], ""
    for b in flat:
        if cur and len(cur) + len(b) + 2 > max_chars: chunks.append(cur); cur = ""
        cur += ("\n\n" if cur else "") + b
    if cur: chunks.append(cur)
    return chunks

def cmd_scan(chunk_chars, batch_chars):
    os.makedirs(INBOX, exist_ok=True); os.makedirs(WORK, exist_ok=True)
    if not os.path.exists(os.path.join(LY, "index.json")): rebuild_index()   # 讓 App 在還沒有歌曲時也能正常顯示「尚無歌曲」
    state = jload(STATE, {})
    txts = sorted(os.path.basename(p) for p in glob.glob(os.path.join(INBOX, "*")) if p.lower().endswith((".txt", ".md")))
    done, pending, plan = [], [], {}
    for fn in txts:
        md5 = md5_of(os.path.join(INBOX, fn))
        st = state.get(fn)
        if st and st.get("md5") == md5 and os.path.exists(os.path.join(LY, st.get("song", ""))): done.append(fn); continue
        pending.append((fn, md5, "變動" if st else "新增"))
    for old in glob.glob(os.path.join(WORK, "batch_*.md")): os.remove(old)
    print("inbox 共 %d 個 txt：已轉換且未變動 %d（略過）、需轉換 %d" % (len(txts), len(done), len(pending)))
    for fn, md5, why in pending: print("  [%s] %s" % (why, fn))
    if not pending:
        print("沒有需要轉換的歌詞。"); jdump(PLAN, {}); return
    items = []  # (fn, part, total, text)
    for fn, md5, _ in pending:
        chunks = chunk_text(read_txt(os.path.join(INBOX, fn)), chunk_chars)
        plan[fn] = {"md5": md5, "parts": len(chunks)}
        for i, c in enumerate(chunks): items.append((fn, i + 1, len(chunks), c))
    jdump(PLAN, plan)
    tpl = open(os.path.join(LY, "ai_prompt.template.md"), encoding="utf-8").read()
    cat = "\n".join("- %s：%s" % (i, re.sub(r"^單元 \d+：|^【S\d+】", "", t)) for i, t in load_grammar())  # 新增單元會自動出現在清單
    batches, cur, size = [], [], 0
    for it in items:
        if cur and size + len(it[3]) > batch_chars: batches.append(cur); cur, size = [], 0
        cur.append(it); size += len(it[3])
    if cur: batches.append(cur)
    for bi, b in enumerate(batches, 1):
        body = []
        for fn, part, total, text in b:
            a, t = split_name(fn)
            body.append("#### 來源檔案：`%s`　（歌手：%s｜歌名：%s｜第 %d / %d 段）\n\n```text\n%s\n```" % (fn, a, t, part, total, text))
        out = tpl.replace("{{CATALOG}}", cat).replace("{{LYRICS}}", "\n\n".join(body)).replace("{{BATCH}}", "%02d" % bi)
        open(os.path.join(WORK, "batch_%02d.md" % bi), "w", encoding="utf-8").write(out)
    print("\n已產生 %d 個批次檔：lyrics/work/batch_01.md ～ batch_%02d.md" % (len(batches), len(batches)))
    print("下一步：把每個 batch 整份貼給 AI，回覆存成 lyrics/work/result_XX.json，再執行：\n  python3 add_lyrics.py --import lyrics/work/result_*.json")

# ---------------------------------------------------------------- import
def cmd_import(files):
    plan = jload(PLAN, {})
    if not plan: sys.exit("找不到轉換計畫（lyrics/work/plan.json）。請先執行 --scan。")
    refs_ok = {i for i, _ in load_grammar()}; vocab = load_vocab()
    os.makedirs(PARTS, exist_ok=True)
    bad = 0
    for f in files:
        raw = open(f, encoding="utf-8").read().strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        try: data = json.loads(raw)
        except json.JSONDecodeError as e:
            print("❌ %s 不是合法 JSON：%s（請 AI 重新輸出，或請它從中斷處繼續）" % (os.path.basename(f), e)); bad += 1; continue
        for p in (data.get("parts") if isinstance(data, dict) else None) or []:
            src, part = p.get("source"), p.get("part")
            tag = "%s 第 %s 段" % (src, part)
            if src not in plan: print("❌ %s：不在本次轉換計畫內（來源檔名需與 batch 檔一致）" % tag); bad += 1; continue
            if not isinstance(part, int) or not 1 <= part <= plan[src]["parts"]: print("❌ %s：段落編號不合法（應為 1～%d）" % (tag, plan[src]["parts"])); bad += 1; continue
            errs, warns, unm = validate_lines(p.get("lines"), tag, refs_ok, vocab)
            if errs:
                for e in errs: print("❌", e)
                bad += len(errs); continue
            for w in warns[:5]: print("⚠️ ", w)
            jdump(os.path.join(PARTS, "%s_%d.json" % (plan[src]["md5"], part)), {"source": src, "part": part, "lines": p["lines"], "unmatched": unm})
            print("✓ 收到 %s（%d 行）" % (tag, len(p["lines"])))
    state = jload(STATE, {}); finished = []
    for src, info in plan.items():
        have = [os.path.join(PARTS, "%s_%d.json" % (info["md5"], i)) for i in range(1, info["parts"] + 1)]
        if not all(os.path.exists(h) for h in have): continue
        lines, unm = [], 0
        for h in have:
            d = jload(h, None); lines += d["lines"]; unm += d.get("unmatched", 0)
        for ln in lines: ln["ja"] = re.sub(r"([\u4e00-\u9fff々ァ-ヶー]+)（[ぁ-ゖー]+）", r"\1", re.sub(r"\[[^\]]*\]", "", ln["ja"])).strip()   # 去掉原檔夾帶的 [振假名] 與 漢字（ふりがな）標注
        artist, title = split_name(src)
        sid = song_id(artist, title)
        jdump(os.path.join(LY, sid + ".json"), {"id": sid, "artist": artist, "title": title, "lines": lines})
        state[src] = {"md5": info["md5"], "song": sid + ".json"}
        finished.append((src, len(lines), unm))
        for h in have: os.remove(h)
    jdump(STATE, state)
    for src, n, unm in finished: print("✅ 完成《%s》：%d 行（單字庫未收錄 %d 個）" % (src, n, unm))
    if finished: rebuild_index()
    left = [s for s in plan if s not in {x[0] for x in finished}]
    if left:
        print("\n尚未完成（缺段落）：")
        for s in left:
            miss = [i for i in range(1, plan[s]["parts"] + 1) if not os.path.exists(os.path.join(PARTS, "%s_%d.json" % (plan[s]["md5"], i)))]
            print("  %s：還缺第 %s 段" % (s, "、".join(map(str, miss))))
    if bad: sys.exit(1)

def cmd_install_example():
    d = jload(os.path.join(LY, "example_song.json"), None)
    if not d: sys.exit("找不到 lyrics/example_song.json")
    d["id"] = song_id(d["artist"], d["title"])
    errs, _, unm = validate_lines(d["lines"], "範例", {i for i, _ in load_grammar()}, load_vocab())  # 同時比對單字庫、補上單字 id
    if errs: sys.exit("\n".join(errs))
    jdump(os.path.join(LY, d["id"] + ".json"), d)
    print("已安裝範例歌曲《%s》（刪除：移除 lyrics/%s.json 後執行 --rebuild-index）" % (d["title"], d["id"]))
    rebuild_index()

def cmd_rematch():
    """重新比對所有已轉換歌曲的單字（單字庫有增修後執行）：先清掉舊 id 再依「漢字＋讀音」完全一致重配。"""
    refs_ok = {i for i, _ in load_grammar()}; vocab = load_vocab(); tot = unm = 0
    for fn in sorted(os.listdir(LY)):
        if fn.startswith("s_") and fn.endswith(".json"):
            d = jload(os.path.join(LY, fn), None)
            for ln in d["lines"]:
                for w in ln.get("words") or []: w.pop("id", None)
            e, _, u = validate_lines(d["lines"], d["title"], refs_ok, vocab)
            jdump(os.path.join(LY, fn), d); tot += sum(len(l.get("words") or []) for l in d["lines"]); unm += u
            print("%s《%s》：未收錄 %d" % (d["artist"], d["title"], u))
    print("共 %d 個單字項目，其中未收錄 %d" % (tot, unm))
    rebuild_index()

def cmd_missing_words(n_batches=0):
    """列出「歌詞用到、但單字庫沒有」的單字，依讀音分組後寫成 lyrics/work/vocab_in_NN.json（異體寫法會落在同一批）。"""
    for old in glob.glob(os.path.join(WORK, "vocab_in_*.json")) + glob.glob(os.path.join(WORK, "vocab_out_*.json")): os.remove(old)
    miss = {}
    for fn in sorted(os.listdir(LY)):
        if fn.startswith("s_") and fn.endswith(".json"):
            d = jload(os.path.join(LY, fn), None)
            for ln in d["lines"]:
                for w in ln.get("words") or []:
                    if "id" not in w:
                        e = miss.setdefault((w["kanji"], w["kana"]), {"kanji": w["kanji"], "kana": w["kana"], "meanings": set(), "ctx": []})
                        e["meanings"].add(w["meaning"])
                        if len(e["ctx"]) < 2: e["ctx"].append(ln["ja"])
    items = sorted(miss.values(), key=lambda e: (e["kana"], e["kanji"]))
    for e in items: e["meanings"] = sorted(e["meanings"])
    if not items: print("沒有缺少的單字。"); return
    n = n_batches or max(1, -(-len(items) // 70))
    groups = {}
    for e in items: groups.setdefault(e["kana"], []).append(e)
    per = len(items) / n; batches = [[] for _ in range(n)]; cur = cnt = 0
    for g in groups.values():
        if cnt >= per * (cur + 1) and cur < n - 1: cur += 1
        batches[cur] += g; cnt += len(g)
    batches = [b for b in batches if b]
    for i, b in enumerate(batches, 1): jdump(os.path.join(WORK, "vocab_in_%02d.json" % i), b)
    print("缺少的單字 %d 個（不重複），已分成 %d 批：lyrics/work/vocab_in_01.json ～ vocab_in_%02d.json" % (len(items), len(batches), len(batches)))

def cmd_validate(files):
    """唯讀驗證 AI 回覆檔（不寫入任何資料），可安全地平行執行。"""
    plan = jload(PLAN, {}); refs_ok = {i for i, _ in load_grammar()}; vocab = load_vocab(); bad = 0
    for f in files:
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", open(f, encoding="utf-8").read().strip())
        try: data = json.loads(raw)
        except json.JSONDecodeError as e: print("❌ %s 不是合法 JSON：%s" % (os.path.basename(f), e)); bad += 1; continue
        for p in data.get("parts") or []:
            src, part = p.get("source"), p.get("part"); tag = "%s 第 %s 段" % (src, part)
            if src not in plan or not isinstance(part, int) or not 1 <= part <= plan[src]["parts"]: print("❌ %s：source/part 與計畫不符" % tag); bad += 1; continue
            errs, warns, unm = validate_lines(p.get("lines"), tag, refs_ok, vocab)
            print("%s %s：%d 行，錯誤 %d、警告 %d、單字庫未收錄 %d" % ("✅" if not errs else "❌", tag, len(p.get("lines") or []), len(errs), len(warns), unm))
            for e in errs: print("   ✗", e)
            bad += len(errs)
    sys.exit(1 if bad else 0)

def cmd_status():
    state = jload(STATE, {}); plan = jload(PLAN, {})
    txts = sorted(os.path.basename(p) for p in glob.glob(os.path.join(INBOX, "*")) if p.lower().endswith((".txt", ".md")))
    for fn in txts:
        md5 = md5_of(os.path.join(INBOX, fn)); st = state.get(fn)
        tag = "✅ 已轉換" if st and st["md5"] == md5 else ("🔁 內容已變動，需重轉" if st else "🆕 尚未轉換")
        print("%s  %s" % (tag, fn))
    print("共 %d 個 txt；歌曲 %d 首；待匯入計畫 %d 個檔" % (len(txts), len(state), len(plan)))

def cmd_check():
    refs_ok = {i for i, _ in load_grammar()}; vocab = load_vocab(); bad = 0
    for fn in sorted(os.listdir(LY)):
        if fn.startswith("s_") and fn.endswith(".json"):
            d = jload(os.path.join(LY, fn), None)
            e, w, u = validate_lines(d["lines"], d["title"], refs_ok, vocab)
            diff, sc = compute_difficulty(d.get("lines"))
            print("%s [%s %.1f] %s《%s》：錯誤 %d、警告 %d、單字庫未收錄 %d" % ("✅" if not e else "❌", diff, sc, d["artist"], d["title"], len(e), len(w), u))
            for x in e: print("   ✗", x)
            bad += len(e)
    sys.exit(1 if bad else 0)

def main():
    global ALIASES
    ALIASES = load_aliases()
    a = sys.argv[1:]
    def opt(name, default):
        return int(a[a.index(name) + 1]) if name in a else default
    if "--scan" in a: return cmd_scan(opt("--chunk-chars", 1000), opt("--batch-chars", 2000))
    if "--import" in a:
        files = [x for x in a[a.index("--import") + 1:] if not x.startswith("--")]
        return cmd_import(files) if files else sys.exit("請指定 AI 回覆檔，例如：--import lyrics/work/result_*.json")
    if "--install-example" in a: return cmd_install_example()
    if "--missing-words" in a: return cmd_missing_words()
    if "--rematch" in a: return cmd_rematch()
    if "--validate" in a:
        return cmd_validate([x for x in a[a.index("--validate") + 1:] if not x.startswith("--")])
    if "--status" in a: return cmd_status()
    if "--check" in a: return cmd_check()
    if "--rebuild-index" in a: return rebuild_index()
    print(__doc__)

if __name__ == "__main__":
    main()
