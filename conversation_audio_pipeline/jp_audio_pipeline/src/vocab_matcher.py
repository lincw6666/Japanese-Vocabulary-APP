"""基於 UniDic（fugashi）的單句關聯單字自動比對器。

移植自雙軌稽核驗證過的 v3 規則：
1. 先依 `categories`（再退回 `notes`）推導詞性，避免 `お風呂` 等詞誤判為動詞。
2. 支援多 Token 複合詞貪婪最長比對（如 `暗証番号`、`カップヌードルミュージアム`、`お風呂`）。
3. 支援 `お`/`ご` 前綴剝離比對（`風呂` → `お風呂`、`土産` → `お土産`）。
4. 嚴格限制純假名同音詞的詞性相容性，杜絕 `すみません` → `棲む`、`いい` → `宵` 等誤配。
5. 統一支援 `lyrics/word_aliases.json` 與對話常用異體／口語寫法對照表。
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

from fugashi import Tagger

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]

LEVEL_FILES: tuple[tuple[str, str], ...] = (
    ("N5", "vocab_N5.js"),
    ("N4", "vocab_N4.js"),
    ("N3", "vocab_N3.js"),
    ("N2", "vocab_N2.js"),
    ("N1", "vocab_N1.js"),
    ("PROPER", "vocab_proper.js"),
)

# 統一異體／寫法對照表（與 index.html ConversationModule 的 CONV_WORD_ALIASES 保持同步）
CONV_WORD_ALIASES: dict[str, str] = {
    "分からない": "分かる",
    "分かってる": "分かる",
    "下りる": "降りる",
    "聴く": "聞く",
    "失くす": "無くす",
    "おやすみなさい": "おやすみ",
    "乗換": "乗り換え",
    "乗換・乗り換える": "乗り換え",
    "鳥・鶏": "鶏",
    "江ノ島": "江の島",
    "台場": "お台場",
    "思いっきり": "思いっ切り",
    "ばっちり": "バッチリ",
    "支払い": "支払う",
    "参り": "参る",
    "ホント": "本当",
    "ほんと": "本当",
    "ほんとう": "本当",
    "あったかい": "温かい",
    "あったか〜い": "温かい",
    "おいしい": "美味しい",
    "うまい": "美味しい",
    "きれい": "綺麗",
    "かわいい": "可愛い",
    "すごい": "凄い",
    "すごく": "凄い",
    "いく": "行く",
    "くる": "来る",
    "いい": "良い",
    "よい": "良い",
    "よろしい": "良い",
    "いただく": "頂く",
    "くださる": "下さる",
    "すいません": "すみません",
    "こんにちわ": "こんにちは",
    "いちばん": "一番",
    "いっしょ": "一緒",
    "温泉饅頭": "温泉まんじゅう",
    "入口": "入り口",
    "眠れる": "眠る",
    "だいたい": "大体",
    "ついに": "遂に",
    "わかる": "分かる",
    "みかん": "蜜柑",
}

FIXED_GREETINGS: tuple[str, ...] = tuple(
    sorted(
        (
            "ありがとうございます",
            "ありがとうございました",
            "ありがとう",
            "おはようございます",
            "おはよう",
            "こんにちは",
            "こんばんは",
            "おやすみなさい",
            "おやすみ",
            "よろしくお願いします",
            "よろしくお願いいたします",
            "よろしく",
            "いらっしゃいませ",
            "いらっしゃい",
            "かしこまりました",
            "ごちそうさまでした",
            "ごちそうさま",
            "いただきます",
            "おかえりなさい",
            "おかえり",
            "ただいま",
            "いってきます",
            "行ってきます",
            "いってらっしゃい",
            "行ってらっしゃい",
            "お待たせいたしました",
            "お待たせしました",
            "お待たせ",
            "失礼いたします",
            "失礼します",
            "お疲れ様でした",
            "お疲れさまでした",
            "お疲れさま",
            "お疲れ様",
            "おつかれさま",
            "すみません",
            "すいません",
            "お願いします",
            "どういたしまして",
            "おじゃまします",
            "お邪魔します",
        ),
        key=len,
        reverse=True,
    )
)

CHARACTER_NAMES: set[str] = {
    "翔太", "美咲", "ミンジュン", "ルーカス", "田中", "林様", "林", "民俊", "盧卡斯", "ケン",
    "ショーちゃん", "翔ちゃん", "美咲ちゃん", "翔太くん", "田中さん",
}

SKIP_POS1: set[str] = {"助詞", "助動詞", "補助記号", "空白", "記号", "接頭辞", "接尾辞"}

# 高度文法化／語氣虛詞／純數字單位（不應在單句「其他收錄單字」中洗版）
SKIP_SURFACES: set[str] = {
    "の", "ん", "そう", "たい", "ない", "無い", "よう", "様", "こと", "事", "もの", "物",
    "ため", "為", "はず", "筈", "わけ", "訳", "ところ", "所", "まま", "方", "ほう",
    "たち", "達", "ずつ", "ごと", "ばかり", "くらい", "ぐらい", "ほど", "など", "とか",
    "さん", "くん", "君", "ちゃん", "さま", "じゃあ", "じゃ", "てる", "てく", "おる",
    "円", "階", "枚", "本", "個", "杯", "回", "番", "名", "歳", "才", "度",
    "日", "月", "年", "時", "分", "秒", "週", "泊", "軒", "台", "号",
    "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "百", "千", "万", "億", "零", "何", "半",
    "あ", "え", "お", "ん", "っ", "えっと", "えーと", "あのう", "うーん", "う〜ん",
    "はい", "うん", "ええ", "ああ", "おお", "うわあ", "わあ", "えっ", "あっ", "おっ",
    "ほら", "おい", "ねえ", "さあ", "さて", "よし", "よしっ",
    *CHARACTER_NAMES,
}

# 當 UniDic 標記為 `動詞/非自立可能` 時略過（避免 〜ている／〜てみる／〜ておく／〜てしまう 等洗版）
AUX_VERBS: set[str] = {
    "する", "為る", "いる", "居る", "ある", "有る", "なる", "成る", "おる",
    "しまう", "終う", "おく", "置く", "いく", "行く", "くる", "来る",
    "もらう", "貰う", "くださる", "下さる", "いただく", "頂く", "みる", "見る",
    "できる", "出来る", "てる", "てく",
}


def kata_to_hira(text: str) -> str:
    return "".join(
        chr(ord(ch) - 0x60) if 0x30A1 <= ord(ch) <= 0x30F6 else ch
        for ch in (text or "")
    )


def is_kana_only(text: str) -> bool:
    return bool(text) and bool(re.fullmatch(r"[ぁ-んァ-ヴー]+", text))


def clean_unidic_lemma(lemma: str) -> str:
    if not lemma:
        return ""
    if "-" in lemma and not re.fullmatch(r"[ァ-ヴー\-]+", lemma):
        return lemma.split("-", 1)[0]
    return lemma


def coarse_pos_from_db(entry: dict[str, Any]) -> str:
    notes = entry.get("notes") or ""
    cats = set(entry.get("categories") or [])
    if "專有名詞" in notes:
        return "proper"
    # 結構化 categories 優先（修正 お風呂 等 notes 內提及「動詞」造成誤判）
    if "連体詞" in cats or "連體詞" in cats:
        return "adnominal"
    if "代名詞" in cats or "指示" in cats:
        return "pron"
    if "感動詞" in cats or "感嘆" in cats:
        return "interj"
    if "接続詞" in cats or "接續" in cats:
        return "conj"
    if "副詞" in cats:
        return "adv"
    if "い形容詞" in cats or "形容詞" in cats:
        return "adj_i"
    if "な形容詞" in cats:
        return "adj_na"
    if "名詞" in cats or "外來語" in cats:
        return "noun"
    if any(k in cats for k in ("動詞", "五段動詞", "一段動詞", "第一類動詞", "第二類動詞", "第三類動詞", "サ變動詞", "カ變動詞")):
        return "verb"
    # 退回 notes 文字推導
    if "連体詞" in notes or "連體詞" in notes:
        return "adnominal"
    if "代名詞" in notes or "指示詞" in notes:
        return "pron"
    if "名詞" in notes or "外來語" in notes:
        return "noun"
    if "い形容詞" in notes:
        return "adj_i"
    if "な形容詞" in notes:
        return "adj_na"
    if "副詞" in notes:
        return "adv"
    if "接続詞" in notes or "接續詞" in notes:
        return "conj"
    if "感動詞" in notes:
        return "interj"
    if re.search(r"(第[一二三]類|五段|一段|サ[変變]|カ[変變])動詞", notes):
        return "verb"
    return "unknown"


def coarse_pos_from_unidic(pos1: str, pos2: str = "") -> str:
    if pos1 == "動詞":
        return "verb"
    if pos1 == "形容詞":
        return "adj_i"
    if pos1 == "形状詞":
        return "adj_na"
    if pos1 == "副詞":
        return "adv"
    if pos1 == "接続詞":
        return "conj"
    if pos1 == "感動詞":
        return "interj"
    if pos1 == "代名詞":
        return "pron"
    if pos1 == "連体詞":
        return "adnominal"
    if pos1 == "名詞":
        return "proper" if pos2 == "固有名詞" else "noun"
    return "other"


def pos_compatible(db_entry: dict[str, Any], uni_pos1: str, uni_pos2: str = "") -> bool:
    dp = coarse_pos_from_db(db_entry)
    up = coarse_pos_from_unidic(uni_pos1, uni_pos2)
    notes = db_entry.get("notes") or ""
    if dp == "unknown" or up == "other":
        return False
    if dp == up:
        return True
    if {dp, up} <= {"noun", "proper"}:
        return True
    if {dp, up} <= {"adv", "conj"}:
        return True
    if dp == "adnominal" and up in ("adnominal", "adj_na"):
        return True
    if "名詞" in notes and up in ("noun", "proper", "adj_na"):
        return True
    if "な形容詞" in notes and up in ("adj_na", "noun"):
        return True
    if "副詞" in notes and up in ("adv", "noun", "adj_na", "conj"):
        return True
    if ("第三類動詞" in notes or "サ變動詞" in notes or "サ変動詞" in notes) and up in ("verb", "noun"):
        return True
    if "代名詞" in notes and up in ("pron", "noun"):
        return True
    if dp == "pron" and up == "noun":
        return True
    if up == "pron" and dp == "noun":
        return False
    return False


class VocabMatcher:
    """載入 VOCAB_DB（N5→N1→PROPER）並以 UniDic 自動匹配句中所有收錄單字 ID。"""

    def __init__(self, repo_root: Path | None = None, tagger: Tagger | None = None) -> None:
        self.repo_root = Path(repo_root) if repo_root else DEFAULT_REPO_ROOT
        self.tagger = tagger if tagger is not None else Tagger()
        self.by_id: dict[str, dict[str, Any]] = {}
        self.by_pair: dict[str, dict[str, Any]] = {}
        self.by_kanji: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.by_kana: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.by_stripped_og: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.word_aliases: dict[str, str] = {}
        self.word_aliases_simple: dict[str, str] = {}
        self._load_vocab()
        self._load_aliases()
        self._compound_keys: set[str] = set(self.by_kanji.keys()) | set(CONV_WORD_ALIASES.keys())

    def _load_vocab(self) -> None:
        for lvl, fn in LEVEL_FILES:
            path = self.repo_root / fn
            if not path.is_file():
                continue
            txt = path.read_text(encoding="utf-8")
            m = re.search(r"window\.VOCAB_DB\.[A-Z0-9]+\s*=\s*(\[[\s\S]*\])\s*;?\s*$", txt)
            if not m:
                continue
            for raw in json.loads(m.group(1)):
                ent = dict(raw)
                ent["_level"] = lvl
                ent["_hira"] = kata_to_hira(ent.get("kana") or "")
                self.by_id[ent["id"]] = ent
                pair = f"{ent['kanji']}|{ent['_hira']}"
                self.by_pair.setdefault(pair, ent)
                self.by_kanji[ent["kanji"]].append(ent)
                self.by_kana[ent["_hira"]].append(ent)
                if ent["kanji"].startswith(("お", "ご")) and len(ent["kanji"]) >= 2:
                    self.by_stripped_og[ent["kanji"][1:]].append(ent)

    def _load_aliases(self) -> None:
        al_path = self.repo_root / "lyrics" / "word_aliases.json"
        if not al_path.is_file():
            return
        raw_al = json.loads(al_path.read_text(encoding="utf-8"))
        self.word_aliases = raw_al
        cand: dict[str, set[str]] = defaultdict(set)
        for src, dst in raw_al.items():
            sw = src.split("|", 1)[0].strip()
            dw = dst.split("|", 1)[0].strip()
            if sw and dw and dw in self.by_kanji:
                cand[sw].add(dw)
        for sw, dws in cand.items():
            if len(dws) == 1:
                self.word_aliases_simple[sw] = next(iter(dws))

    def _resolve_alias(self, word: str, kana: str = "") -> tuple[dict[str, Any] | None, str | None]:
        hk = kata_to_hira(kana)
        if kana and f"{word}|{hk}" in self.word_aliases:
            dst = self.word_aliases[f"{word}|{hk}"]
            dw, dk = dst.split("|", 1) if "|" in dst else (dst, "")
            pair_hit = self.by_pair.get(f"{dw}|{kata_to_hira(dk)}")
            if pair_hit:
                return pair_hit, "lyrics_alias"
            if dw in self.by_kanji:
                return self.by_kanji[dw][0], "lyrics_alias"
        if word in CONV_WORD_ALIASES:
            target = CONV_WORD_ALIASES[word]
            if target in self.by_kanji:
                return self.by_kanji[target][0], "conv_variant"
        if word in self.word_aliases_simple:
            return self.by_kanji[self.word_aliases_simple[word]][0], "lyrics_alias"
        return None, None

    def _lookup_token(
        self,
        surface: str,
        orth_base: str,
        lemma_clean: str,
        kana_base: str,
        pos1: str,
        pos2: str,
        strict_pos: bool = True,
    ) -> dict[str, Any] | None:
        # 1. Exact kanji/orthBase/lemma match (handles いい -> 良い)
        for form in (orth_base, surface, lemma_clean):
            if form and form in self.by_kanji:
                cands = self.by_kanji[form]
                if not strict_pos:
                    return cands[0]
                for c in cands:
                    if pos_compatible(c, pos1, pos2):
                        return c
                if form in (orth_base, surface) and not is_kana_only(form):
                    return cands[0]

        # 2. お/ご prefix-stripped match (風呂 -> お風呂, 土産 -> お土産)
        for form in (orth_base, surface, lemma_clean):
            if form and form in self.by_stripped_og and not is_kana_only(form):
                for c in self.by_stripped_og[form]:
                    if not strict_pos or pos_compatible(c, pos1, pos2):
                        return c

        # 3. Strict POS-aware kana match (kana-only forms only -> prevents すみません->棲む, 良い->宵)
        if kana_base and is_kana_only(orth_base or surface):
            hk = kata_to_hira(kana_base)
            for c in self.by_kana.get(hk, ()):
                if pos_compatible(c, pos1, pos2):
                    if pos1 == "動詞" and pos2 == "非自立可能":
                        continue
                    return c

        # 4. Alias / variant fallback
        for form in (orth_base, surface, lemma_clean):
            if not form:
                continue
            ent, kind = self._resolve_alias(form, kana_base)
            if ent and (kind == "conv_variant" or not strict_pos or pos_compatible(ent, pos1, pos2)):
                return ent

        return None

    def _tokenize_with_spans(self, text: str) -> list[dict[str, Any]]:
        toks: list[dict[str, Any]] = []
        pos = 0
        for tok in self.tagger(text):
            surf = tok.surface
            idx = text.find(surf, pos)
            if idx == -1:
                idx = pos
            end = idx + len(surf)
            pos = end
            f = tok.feature
            toks.append(
                {
                    "surf": surf,
                    "start": idx,
                    "end": end,
                    "pos1": getattr(f, "pos1", "") or "",
                    "pos2": getattr(f, "pos2", "") or "",
                    "orth": getattr(f, "orthBase", "") or surf,
                    "lemma": clean_unidic_lemma(getattr(f, "lemma", "") or surf),
                    "kana": kata_to_hira(getattr(f, "kanaBase", "") or ""),
                }
            )
        return toks

    def match_line_vocab_ids(self, jp_text: str) -> list[str]:
        """回傳 `jp_text` 中出現的所有 VOCAB_DB 單字 ID（依首次出現順序、去重）。"""
        if not jp_text:
            return []
        toks = self._tokenize_with_spans(jp_text)
        n = len(toks)
        matched_ids: list[str] = []
        seen: set[str] = set()

        def emit(ent: dict[str, Any] | None) -> None:
            if ent is None:
                return
            wid = ent["id"]
            if wid not in seen:
                seen.add(wid)
                matched_ids.append(wid)

        i = 0
        prev_was_sahen_noun = False
        while i < n:
            cur = toks[i]
            cur_start = cur["start"]

            # 1) Fixed greeting greedy match
            greet_hit = None
            for g in FIXED_GREETINGS:
                if jp_text.startswith(g, cur_start):
                    g_end = cur_start + len(g)
                    j = i
                    while j < n and toks[j]["end"] <= g_end:
                        j += 1
                    if j > i and toks[j - 1]["end"] == g_end:
                        greet_hit = (g, j)
                        break
            if greet_hit:
                g, j = greet_hit
                ent = self._lookup_token(g, g, g, "", "感動詞", "挨拶", strict_pos=False)
                emit(ent)
                prev_was_sahen_noun = False
                i = j
                continue

            # 2) Multi-token longest-match inside VOCAB_DB / aliases (2..8 tokens)
            compound_hit = None
            for span_len in range(min(8, n - i), 1, -1):
                end_tok = toks[i + span_len - 1]
                span_txt = jp_text[cur_start : end_tok["end"]]
                if re.search(r"[\s、。！？「」『』（）]", span_txt):
                    continue
                if span_txt in self._compound_keys:
                    # 同時支援最後一個詞為動詞時以 orthBase 組裝（例：ひっくり+返した → ひっくり返す）
                    compound_hit = (span_txt, span_txt, i + span_len)
                    break
                if end_tok["pos1"] in ("動詞", "形容詞") and end_tok["orth"] != end_tok["surf"]:
                    base_span = jp_text[cur_start : end_tok["start"]] + end_tok["orth"]
                    if base_span in self._compound_keys:
                        compound_hit = (span_txt, base_span, i + span_len)
                        break
            if compound_hit:
                surf_txt, base_txt, j = compound_hit
                ent = self._lookup_token(
                    surf_txt,
                    base_txt,
                    base_txt,
                    "".join(t["kana"] for t in toks[i:j]),
                    toks[j - 1]["pos1"],
                    toks[j - 1]["pos2"],
                    strict_pos=False,
                )
                emit(ent)
                prev_was_sahen_noun = toks[j - 1]["pos1"] == "名詞"
                i = j
                continue

            # 3) Prefix お/ご + following Noun/Shape-adj
            if (
                cur["pos1"] == "接頭辞"
                and cur["surf"] in ("お", "ご")
                and i + 1 < n
                and cur["end"] == toks[i + 1]["start"]
                and toks[i + 1]["pos1"] in ("名詞", "形状詞")
            ):
                nxt = toks[i + 1]
                combo = cur["surf"] + nxt["surf"]
                if combo in self.by_kanji:
                    emit(self.by_kanji[combo][0])
                    prev_was_sahen_noun = nxt["pos1"] == "名詞"
                    i += 2
                    continue

            pos1, pos2 = cur["pos1"], cur["pos2"]
            surf, orth, lemma, kana = cur["surf"], cur["orth"], cur["lemma"], cur["kana"]

            if pos1 in SKIP_POS1:
                if pos1 != "接頭辞":
                    prev_was_sahen_noun = False
                i += 1
                continue

            if pos2 in ("数詞", "助数詞可能"):
                prev_was_sahen_noun = False
                i += 1
                continue

            if surf in SKIP_SURFACES or (orth in SKIP_SURFACES and pos1 not in ("形容詞", "動詞")):
                prev_was_sahen_noun = False
                i += 1
                continue

            # 略過文法化補助動詞（〜ている／〜ておく／〜てみる／〜てしまう）
            if pos1 == "動詞" and pos2 == "非自立可能" and (lemma in AUX_VERBS or orth in AUX_VERBS or surf in AUX_VERBS):
                prev_was_sahen_noun = False
                i += 1
                continue

            # 略過緊跟在名詞後的 bare する（例：「決済する」已匹配「決済」）
            if prev_was_sahen_noun and pos1 == "動詞" and (lemma in ("する", "為る") or orth in ("する", "為る")):
                prev_was_sahen_noun = False
                i += 1
                continue

            # 略過純文法形式名詞（こと/もの/ため/とき/よう 等非獨立用法）
            if pos1 == "名詞" and pos2 == "普通名詞" and (orth in SKIP_SURFACES or lemma in SKIP_SURFACES):
                prev_was_sahen_noun = False
                i += 1
                continue

            # 略過極短單假名雜訊（非漢字）
            if is_kana_only(surf) and len(surf) == 1 and pos1 not in ("代名詞", "名詞"):
                prev_was_sahen_noun = False
                i += 1
                continue

            ent = self._lookup_token(surf, orth, lemma, kana, pos1, pos2, strict_pos=True)
            emit(ent)
            prev_was_sahen_noun = pos1 == "名詞" and pos2 != "固有名詞"
            i += 1

        return matched_ids


@lru_cache(maxsize=1)
def get_default_matcher() -> VocabMatcher:
    """回傳行程級共用的預設 VocabMatcher 單例。"""
    return VocabMatcher()
