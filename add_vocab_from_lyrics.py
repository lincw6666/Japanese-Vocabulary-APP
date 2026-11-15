#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「歌詞用到、但單字庫缺少」的單字（由 AI 判斷後的 lyrics/work/vocab_out_*.json）寫進 vocab_N*.js。

用法：uv run --with fugashi --with unidic-lite python3 add_vocab_from_lyrics.py [--dry-run]
- 每筆 add：依 level 接在對應 vocab_Nx.js 最後（id 往後編號），重音(accent)取自 UniDic（fugashi）；
  複合詞無法直接取得時用簡易規則估算，並列在輸出的「重音為估算值」清單供人工確認。
- alias / alias_existing：寫入 lyrics/word_aliases.json（異體寫法 → 單字庫標準寫法；不含歌詞，可進 git）。
- 例句必須是自造句（不可含歌詞），此腳本會檢查格式。
"""
import glob, json, os, re, sys
import fugashi

BASE = os.path.dirname(os.path.abspath(__file__))
LEVELS = ["N5", "N4", "N3", "N2", "N1"]
NOTES_OK = {"第一類動詞", "第二類動詞", "名詞、第三類動詞", "い形容詞", "な形容詞", "な形容詞、名詞", "名詞", "副詞", "接続詞", "連体詞", "外來語"}
POS_CAT = {"名詞", "動詞", "形容詞", "副詞"}
tagger = fugashi.Tagger()
SMALL = set("ゃゅょぁぃぅぇぉャュョァィゥェォ")

def moras(kana):
    return len([c for c in kana if c not in SMALL])

def to_hira(t):
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in t)

def load_vocab():
    out = {}
    for lvl in LEVELS:
        p = os.path.join(BASE, "vocab_%s.js" % lvl)
        s = open(p, encoding="utf-8").read()
        a, b = s.index("["), s.rindex("]") + 1
        out[lvl] = (s[:a], json.loads(s[a:b]), s[b:])
    return out

def first_int(v):
    try: return int(str(v).split(",")[0])
    except (ValueError, TypeError): return None

def accent_of(kanji, kana):
    """回傳 (accent, estimated)"""
    toks = list(tagger(kanji))
    if len(toks) == 1:
        a = first_int(getattr(toks[0].feature, "aType", None))
        if a is not None: return a, False
    # 複合詞：以最後一個語素的重音為基礎估算
    ts = [t for t in toks if t.surface.strip()]
    last = ts[-1] if ts else None
    la = first_int(getattr(last.feature, "aType", None)) if last else None
    ks = [to_hira(getattr(t.feature, "kana", None) or t.surface) for t in ts]
    if last is None or la is None or not all(ks): return 0, True
    prefix = moras("".join(ks[:-1])); lm = moras(ks[-1])
    verbish = last.feature.pos1 in ("動詞", "形容詞")
    if verbish: return (0 if la == 0 else prefix + la), True
    return (prefix if lm <= 2 else prefix + 1), True   # 複合名詞：後項 ≤2 拍→重音在前項最後一拍；≥3 拍→後項第一拍

def main():
    dry = "--dry-run" in sys.argv
    vocab = load_vocab()
    exist = {(w["kanji"], w["kana"]): w for _, arr, _ in vocab.values() for w in arr}
    by_id = {w["id"]: w for _, arr, _ in vocab.values() for w in arr}
    work = os.path.join(BASE, "lyrics", "work")
    decisions = []
    for f in sorted(glob.glob(os.path.join(work, "vocab_out_*.json"))):
        decisions += json.load(open(f, encoding="utf-8"))
    aliases_p = os.path.join(BASE, "lyrics", "word_aliases.json")
    aliases = json.load(open(aliases_p, encoding="utf-8")) if os.path.exists(aliases_p) else {}
    errs, added, estimated, skipped, aliased = [], [], [], [], 0
    nxt = {l: max(int(w["id"].split("_")[1]) for w in vocab[l][1]) + 1 for l in LEVELS}
    for d in decisions:
        act = d.get("action"); src = d.get("src") or []
        if act == "skip": skipped.append((src, d.get("reason"))); continue
        if act == "alias_existing":
            t = by_id.get(d.get("existing_id"))
            if not t: errs.append("alias_existing 找不到 %s" % d.get("existing_id")); continue
            tgt = t["kanji"] + "|" + t["kana"]
        elif act == "add":
            e = d.get("entry") or {}
            e["kana"] = to_hira(e.get("kana", ""))
            miss = [k for k in ("kanji", "kana", "level", "meaning", "example", "notes", "categories") if not e.get(k)]
            if miss: errs.append("%s 缺欄位 %s" % (e.get("kanji"), miss)); continue
            if e["level"] not in LEVELS: errs.append("%s level 不合法 %s" % (e["kanji"], e["level"])); continue
            if e["notes"] not in NOTES_OK: errs.append("%s notes 不合法：%s" % (e["kanji"], e["notes"])); continue
            if e["categories"][0] not in POS_CAT: errs.append("%s categories[0] 必須是詞類：%s" % (e["kanji"], e["categories"])); continue
            if not re.search(r"。?\[[^\]]+\] \([^)]+\)$", e["example"]): errs.append("%s example 格式不符：%s" % (e["kanji"], e["example"])); continue
            if (e["kanji"], e["kana"]) in exist:
                t = exist[(e["kanji"], e["kana"])]; tgt = t["kanji"] + "|" + t["kana"]
            else:
                acc, est = accent_of(e["kanji"], e["kana"])
                w = {"id": "%s_%d" % (e["level"], nxt[e["level"]]), "kanji": e["kanji"], "kana": e["kana"], "meaning": e["meaning"], "accent": acc,
                     "example": e["example"], "notes": e["notes"], "correct": 0, "wrong": 0, "categories": e["categories"]}
                nxt[e["level"]] += 1
                vocab[e["level"]][1].append(w); exist[(w["kanji"], w["kana"])] = w; by_id[w["id"]] = w
                added.append(w)
                if est: w["notes"] += "（重音為估算值）"; estimated.append("%s(%s)[%d]" % (w["kanji"], w["kana"], acc))
                tgt = w["kanji"] + "|" + w["kana"]
        else:
            errs.append("未知 action：%s" % d); continue
        for s in src:
            key = s["kanji"] + "|" + to_hira(s["kana"])
            if key != tgt: aliases[key] = tgt; aliased += 1
    for e in errs: print("❌", e)
    if errs: sys.exit(1)
    print("新增 %d 個單字（%s）；略過 %d 筆；別名 %d 筆" % (len(added), "、".join("%s %d" % (l, sum(1 for w in added if w["id"].startswith(l + "_"))) for l in LEVELS), len(skipped), aliased))
    print("重音為估算值（複合詞，請人工確認）%d 個：%s" % (len(estimated), " ".join(estimated)))
    print("略過清單：", "；".join("%s(%s)" % (",".join(s["kanji"] for s in src), r) for src, r in skipped))
    if dry: return
    for l in LEVELS:
        head, arr, tail = vocab[l]
        open(os.path.join(BASE, "vocab_%s.js" % l), "w", encoding="utf-8").write(head + json.dumps(arr, ensure_ascii=False, indent=4) + tail)
    json.dump(aliases, open(aliases_p, "w", encoding="utf-8"), ensure_ascii=False, indent=2, sort_keys=True)
    print("已寫入 vocab_N*.js 與 lyrics/word_aliases.json")

if __name__ == "__main__":
    main()
