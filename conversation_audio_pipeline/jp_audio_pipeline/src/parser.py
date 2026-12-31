"""確定性 Regex 教材解析器：支援多檔合併、分類與小節推導、漢字振假名對齊與文法單元擷取。"""

import os
import re
from pathlib import Path

from .models import DialogueLine, GrammarPoint, RawBlock, RawLesson, RubySegment, VocabItem

CATEGORY_RE = re.compile(r"^#\s*分類[：:]\s*(.+?)\s*$")
TITLE_RE = re.compile(r"^#\s*標題[：:]\s*(.+?)\s*$")
SECTION_RE = re.compile(r"^#\s*小節[：:]\s*(.+?)\s*$")
TAGS_RE = re.compile(r"^#\s*(?:標籤|标签|tags?)[：:]\s*(.+?)\s*$", re.IGNORECASE)


def parse_tags_str(raw: str) -> list[str]:
    """將逗號／頓號分隔的標籤字串解析為去重且保留順序的清單。"""
    seen: set[str] = set()
    out: list[str] = []
    for part in re.split(r"[,，、]+", raw):
        tag = part.strip()
        if tag and tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out
MD_SECTION_RE = re.compile(r"^#{4,6}\s*(?:📍\s*)?(.+?)\s*$")
MD_TITLE_RE = re.compile(r"^#{1,3}\s*(?:🎬\s*)?(.+?)\s*$")
HR_RE = re.compile(r"^-{3,}$")
INTRO_RE = re.compile(r"^(?:人物設定|劇情銜接|背景設定|詞彙與文法規範|劇情簡介|本輪概要|本輪重點|學習重點|旅程進度|前情提要)[：:]")
NOTE_LINE_RE = re.compile(r"^\*?[（(](?:註|注)[：:].*[）)]\*?$")
HEADER_RE = re.compile(
    r"^(\d+)[｜|]\s*(.+?)日文[：:]\s*(.+?)\s*假名[：:]\s*(.+?)\s*中文[：:]\s*(.+?)\s*$"
)
MULTILINE_HEADER_RE = re.compile(r"^(\d+)[｜|]\s*(.+?)\s*$")
JP_FIELD_RE = re.compile(r"^日文[：:]\s*(.+?)\s*$")
KANA_FIELD_RE = re.compile(r"^假名[：:]\s*(.+?)\s*$")
CN_FIELD_RE = re.compile(r"^中文[：:]\s*(.+?)\s*$")
GRAMMAR_NOTE_RE = re.compile(r"^(?:[-*•]\s*)?🔍\s*文法簡析[：:]\s*(.*?)\s*$")
GRAMMAR_BLOCK_RE = re.compile(r"^(?:[-*•]\s*)?🔍\s*文法(?:解析|點)?[：:]\s*(.+?)\s*$")
GRAMMAR_UNIT_RE = re.compile(r"^(?:[-*•]\s*)?📖\s*文法單元[：:]\s*(.*)$")
GRAMMAR_REF_RE = re.compile(r"\b([US]\d{2})\b")
VOCAB_LINE_RE = re.compile(r"^(?:[-*•]\s*)?📝\s*使用單字[：:]\s*(.+?)\s*$")
SUB_BULLET_RE = re.compile(r"^[-*•]\s*(.+?)\s*$")


def _strip_md_line(raw_line: str) -> str:
    """移除 NotebookLM Markdown 的引用符號 `>`、粗體 `**` 與行內反引號 `` ` ``。"""
    line = re.sub(r"^(?:>\s*)+", "", raw_line).strip()
    return line.replace("**", "").replace("`", "").strip()
VOCAB_ITEM_RE = re.compile(
    r"^\s*(.+?)[（(]\s*([^／/]*?)\s*[／/]\s*(.+?)\s*[）)]\s*\[([^\]]+)\]\s*$"
)
KANJI_RUN_RE = re.compile(r"([\u4e00-\u9fff々〆ヵヶ]+)")


def _natural_sort_key(path: Path) -> tuple:
    parts = re.split(r"(\d+)", str(path))
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts)


def expand_input_paths(inputs: list[Path]) -> list[Path]:
    """展開檔案與資料夾清單（資料夾內依自然順序收取所有 *.txt），並去重保留順序。"""
    files: list[Path] = []
    seen: set[Path] = set()
    for p in inputs:
        if p.is_dir():
            txts = sorted((f for f in p.glob("*.txt") if f.is_file()), key=_natural_sort_key)
            if not txts:
                raise ValueError(f"資料夾內找不到任何 .txt 檔案：{p}")
            for f in txts:
                rf = f.resolve()
                if rf not in seen:
                    seen.add(rf)
                    files.append(f)
        elif p.is_file():
            rf = p.resolve()
            if rf not in seen:
                seen.add(rf)
                files.append(p)
        else:
            raise ValueError(f"找不到輸入路徑：{p}")

    if not files:
        raise ValueError("未指定任何有效的 .txt 輸入檔案。")
    return files


def infer_lesson_metadata(
    files: list[Path],
    input_root: Path | None = None,
) -> tuple[str, str, str]:
    """依輸入檔路徑推導 `(category, title, lesson_slug)`。"""
    root = (input_root or Path("input")).resolve()
    resolved = [f.resolve() for f in files]
    rel_parts: list[tuple[str, ...]] = []
    for rf in resolved:
        try:
            rel_parts.append(rf.relative_to(root).parts)
        except ValueError:
            rel_parts = []
            break

    if rel_parts:
        first_parts = rel_parts[0]
        if len(first_parts) >= 3:
            cat = first_parts[0]
            unit_dir = first_parts[1]
            slug = f"{cat}__{unit_dir}".replace("/", "_").replace("\\", "_")
            return cat, unit_dir, slug
        if len(first_parts) == 2:
            if len(files) == 1:
                cat = first_parts[0]
                stem = files[0].stem
                slug = f"{cat}__{stem}".replace("/", "_").replace("\\", "_")
                return cat, stem, slug
            unit_dir = first_parts[0]
            return "未分類", unit_dir, unit_dir.replace("/", "_").replace("\\", "_")

    if len(files) > 1:
        common = Path(os.path.commonpath([str(r.parent) for r in resolved]))
        name = common.name or files[0].stem
        return "未分類", name, name.replace("/", "_").replace("\\", "_")

    stem = files[0].stem
    return "未分類", stem, stem


def kata_to_hira(text: str) -> str:
    """將片假名轉換為對應平假名，便於進行假名比對與對齊。"""
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        elif code in (0x30FD, 0x30FE):
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def _normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", "", kata_to_hira(text).replace("～", "〜"))


def _clean_speaker(raw: str) -> str:
    """移除角色欄中的括號動作或語氣提示（支援巢狀全／半形括號），如 `翔太（…（カチカチ山）…）`。"""
    cleaned = raw.strip()
    while True:
        next_cleaned = re.sub(r"[（(][^（）()]*[）)]", "", cleaned).strip()
        if next_cleaned == cleaned:
            break
        cleaned = next_cleaned
    # 若仍有未配對括號，從第一個括號起截斷
    if cleaned:
        cleaned = re.split(r"[（(]", cleaned, maxsplit=1)[0].strip()
    return cleaned or raw.strip()


def _build_ruby_segments_smart(jp_text: str, kana_text: str) -> list[RubySegment] | None:
    """第二階段振假名對齊：支援漢字鄰接數字（如 `1番線`、`第2`）、英文/縮寫詞（如 `Suica`、`ATM`）與省略引號。"""
    token_re = re.compile(
        r"((?:[0-9０-９]+)?[\u4e00-\u9fff々〆ヵヶ]+(?:[0-9０-９]+)?)"
        r"|([A-Za-z0-9](?:[A-Za-z0-9'’.\-&\s]*[A-Za-z0-9])?)"
    )
    parts: list[tuple[str, str]] = []
    pos = 0
    for m in token_re.finditer(jp_text):
        if m.start() > pos:
            parts.append(("lit", jp_text[pos : m.start()]))
        if m.group(1) is not None:
            parts.append(("kanji", m.group(1)))
        else:
            parts.append(("latin", m.group(2)))
        pos = m.end()
    if pos < len(jp_text):
        parts.append(("lit", jp_text[pos:]))

    if not any(kind == "kanji" for kind, _ in parts):
        return None

    pattern_parts: list[str] = ["^"]
    for kind, val in parts:
        if kind == "kanji":
            pattern_parts.append(r"(.+?)")
        elif kind == "latin":
            pattern_parts.append(r"(?:.+?)")
        else:
            norm = _normalize_for_match(val)
            if not norm:
                continue
            for ch in norm:
                if ch in "「」『』":
                    pattern_parts.append(re.escape(ch) + "?")
                elif ch in "・ー…、":
                    pattern_parts.append(re.escape(ch) + "?")
                else:
                    pattern_parts.append(re.escape(ch))
    pattern_parts.append("$")

    norm_kana = _normalize_for_match(kana_text)
    match = re.fullmatch("".join(pattern_parts), norm_kana)
    if not match:
        return None

    readings = iter(match.groups())
    segments: list[RubySegment] = []
    for kind, val in parts:
        if kind == "kanji":
            segments.append(RubySegment(t=val, r=next(readings)))
        else:
            segments.append(RubySegment(t=val))
    return segments


def build_ruby_segments(jp_text: str, kana_text: str) -> list[RubySegment]:
    """將日文漢字與假名讀音對齊為 `<ruby>` 渲染片段；若無法對齊則退回整句純文字。"""
    parts = [p for p in KANJI_RUN_RE.split(jp_text) if p]
    if not parts or not any(KANJI_RUN_RE.fullmatch(p) for p in parts):
        return [RubySegment(t=jp_text)]

    pattern_parts: list[str] = ["^"]
    for part in parts:
        if KANJI_RUN_RE.fullmatch(part):
            pattern_parts.append(r"(.+?)")
        else:
            norm_anchor = _normalize_for_match(part)
            if norm_anchor:
                pattern_parts.append(re.escape(norm_anchor))
    pattern_parts.append("$")

    norm_kana = _normalize_for_match(kana_text)
    match = re.fullmatch("".join(pattern_parts), norm_kana)
    if not match:
        smart = _build_ruby_segments_smart(jp_text, kana_text)
        return smart if smart is not None else [RubySegment(t=jp_text)]

    readings = iter(match.groups())
    segments: list[RubySegment] = []
    for part in parts:
        if KANJI_RUN_RE.fullmatch(part):
            segments.append(RubySegment(t=part, r=next(readings)))
        else:
            segments.append(RubySegment(t=part))
    return segments


def parse_vocab_list(raw: str) -> list[VocabItem]:
    """解析單字列表字串，括號內假名為空時自動回退為原詞。"""
    stripped = raw.strip()
    if not stripped:
        return []

    parts = re.split(r"、(?![^（(]*[）)])", stripped)
    items: list[VocabItem] = []
    for part in parts:
        token = part.strip()
        if not token:
            continue
        match = VOCAB_ITEM_RE.match(token)
        if not match:
            raise ValueError(f"單字格式無法解析：{token!r}")
        word, kana, meaning, level = (
            match.group(1).strip(),
            match.group(2).strip(),
            match.group(3).strip(),
            match.group(4).strip(),
        )
        if not kana:
            kana = word
        items.append(VocabItem(word=word, kana=kana, meaning=meaning, level=level))
    return items


def _clean_unit_label(label: str) -> str:
    """將內層全形或半形括號轉為頓號／中點分隔，避免巢狀括號 `（...（...））`。"""
    cleaned = re.sub(r"[（(]([^）)]+)[）)]", r"・\1", label).strip()
    return cleaned.strip("・ ")


def _extract_clause_topic(clause: str) -> str:
    body = clause.rstrip("。！？!?. ").strip()
    body = re.sub(r"^復現\s*", "", body)
    if re.search(r"[為表用是]", body):
        m = re.split(r"\s*[為表用是]\s*", body, maxsplit=1)
        if m[0].strip():
            return m[0].strip()
    if " " in body:
        parts = [p for p in body.split(" ") if p]
        if len(parts) == 3 and parts[1] in ("與", "和", "及", "・"):
            return " ".join(parts)
        if len(parts) >= 2 and len(parts[1]) <= 2 and parts[1] not in ("的", "了", "在"):
            return f"{parts[0]} {parts[1]}"
        if parts:
            return parts[0]
    return body[:18]


def build_grammar_items(
    grammar_notes: str,
    grammar_units_raw: str,
    explicit_blocks: list[GrammarPoint],
) -> list[GrammarPoint]:
    """將明確文法條目或 `- 🔍 文法簡析` ＋ `- 📖 文法單元` 轉成與歌詞學習同規格的 `GrammarPoint` 清單。"""
    if explicit_blocks:
        return explicit_blocks

    units: list[tuple[str, str]] = []
    if grammar_units_raw.strip():
        for chunk in re.split(r"、(?![^（(]*[）)])", grammar_units_raw.strip()):
            c = chunk.strip()
            if not c:
                continue
            m = re.match(r"^([US]\d{2})\s*(.*)$", c)
            if m:
                units.append((m.group(1), _clean_unit_label(m.group(2))))

    notes_stripped = grammar_notes.strip()
    split_pat = r"\n+" if "\n" in notes_stripped else r"[；;]+"
    clauses = [
        c.strip()
        for c in re.split(split_pat, notes_stripped)
        if c.strip()
    ]

    if not clauses and not units:
        return []

    if not clauses:
        return [
            GrammarPoint(point=f"{uid} {lbl}".strip(), explain="", refs=[uid])
            for uid, lbl in units
        ]

    # 配對每個分句與其關聯單元
    paired_units: list[list[tuple[str, str]]] = [[] for _ in clauses]
    if len(clauses) == len(units) and units:
        for idx, u in enumerate(units):
            paired_units[idx].append(u)
    elif units:
        assigned: set[int] = set()
        for c_idx, cl in enumerate(clauses):
            for u_idx, (uid, lbl) in enumerate(units):
                if u_idx in assigned:
                    continue
                if uid in cl or any(tok in cl for tok in re.findall(r"[\u4e00-\u9fff\u3040-\u30ff]{1,3}", lbl)):
                    paired_units[c_idx].append((uid, lbl))
                    assigned.add(u_idx)
        for u_idx, u in enumerate(units):
            if u_idx not in assigned:
                paired_units[min(u_idx, len(clauses) - 1)].append(u)

    items: list[GrammarPoint] = []
    for cl, cl_units in zip(clauses, paired_units):
        paren_wrap = re.fullmatch(r"([^（(]+?)[（(]([^）)]+)[）)][。！？!?.]*", cl)
        if "：" in cl or ":" in cl:
            sep = "：" if "：" in cl else ":"
            pt, exp = [x.strip() for x in cl.split(sep, 1)]
        elif paren_wrap:
            pt = paren_wrap.group(1).strip()
            exp = paren_wrap.group(2).strip()
            if cl_units:
                lbl = cl_units[0][1]
                if lbl and lbl not in pt:
                    pt = f"{pt}（{lbl}）"
        else:
            pt = _extract_clause_topic(cl)
            exp = cl
            if cl_units:
                lbl = cl_units[0][1]
                if lbl and lbl not in pt:
                    pt = f"{pt}（{lbl}）"
        if exp and exp[-1] not in "。！？!?.":
            exp += "。"
        items.append(GrammarPoint(point=pt, explain=exp, refs=[uid for uid, _ in cl_units]))
    return items


def parse_lesson_text(
    text: str,
    source_file: str = "",
    block_size: int = 3,
    lesson_id: str = "",
    category: str = "",
    title: str = "",
    default_category: str = "未分類",
    default_title: str = "",
    tags: list[str] | None = None,
) -> RawLesson:
    """解析單份日語教材純文字，支援 `# 分類：`、`# 標題：`、`# 標籤：`、`# 小節：` 註解並切塊為 RawLesson。"""
    if block_size < 1:
        raise ValueError(f"block_size 必須 >= 1，收到：{block_size}")

    resolved_id = lesson_id or (Path(source_file).stem if source_file else "")
    header_cat = ""
    header_title = ""
    header_tags: list[str] = []
    active_section = ""
    lines: list[DialogueLine] = []
    current: dict | None = None

    def flush_current() -> None:
        nonlocal current
        if current is not None:
            missing = [
                label
                for key, label in (("jp_text", "日文"), ("kana_text", "假名"), ("cn_text", "中文"))
                if not current[key]
            ]
            if missing:
                raise ValueError(
                    f"對話第 {current['line_id']} 句（{current['speaker']}）欄位不完整，缺少：{'、'.join(missing)}"
                )
            current["grammar_notes"] = current["grammar_notes"].strip()
            current.pop("in_grammar_bullets", None)
            current["ruby_segments"] = build_ruby_segments(current["jp_text"], current["kana_text"])
            current["grammar"] = build_grammar_items(
                current["grammar_notes"],
                current.pop("grammar_units_raw", ""),
                current.pop("explicit_grammar", []),
            )
            lines.append(DialogueLine(**current))
            current = None

    for raw_line in text.splitlines():
        line = _strip_md_line(raw_line)
        if not line or HR_RE.match(line):
            continue

        cat_match = CATEGORY_RE.match(line)
        if cat_match and current is None:
            header_cat = header_cat or cat_match.group(1).strip()
            continue

        title_match = TITLE_RE.match(line)
        if title_match and current is None:
            header_title = header_title or title_match.group(1).strip()
            continue

        tags_match = TAGS_RE.match(line)
        if tags_match and current is None:
            for t in parse_tags_str(tags_match.group(1)):
                if t not in header_tags:
                    header_tags.append(t)
            continue

        sec_match = SECTION_RE.match(line) or MD_SECTION_RE.match(line)
        if sec_match:
            flush_current()
            active_section = sec_match.group(1).strip()
            continue

        md_title_match = MD_TITLE_RE.match(line)
        if md_title_match and current is None:
            header_title = header_title or md_title_match.group(1).strip()
            continue

        if current is None and (INTRO_RE.match(line) or NOTE_LINE_RE.match(line)):
            continue

        header_match = HEADER_RE.match(line)
        if header_match:
            flush_current()
            current = {
                "line_id": header_match.group(1),
                "speaker": _clean_speaker(header_match.group(2)),
                "jp_text": header_match.group(3).strip(),
                "kana_text": header_match.group(4).strip(),
                "cn_text": header_match.group(5).strip(),
                "grammar_notes": "",
                "grammar_refs": [],
                "grammar_units_raw": "",
                "explicit_grammar": [],
                "ruby_segments": [],
                "vocab_drills": [],
                "section": active_section,
                "in_grammar_bullets": False,
            }
            continue

        ml_header_match = MULTILINE_HEADER_RE.match(line)
        if ml_header_match:
            flush_current()
            current = {
                "line_id": ml_header_match.group(1),
                "speaker": _clean_speaker(ml_header_match.group(2)),
                "jp_text": "",
                "kana_text": "",
                "cn_text": "",
                "grammar_notes": "",
                "grammar_refs": [],
                "grammar_units_raw": "",
                "explicit_grammar": [],
                "ruby_segments": [],
                "vocab_drills": [],
                "section": active_section,
                "in_grammar_bullets": False,
            }
            continue

        if current is None:
            raise ValueError(f"在任何對話標題列之前出現未預期的內容：{line!r}")

        jp_match = JP_FIELD_RE.match(line)
        if jp_match and not current["jp_text"]:
            current["jp_text"] = jp_match.group(1).strip()
            continue

        kana_match = KANA_FIELD_RE.match(line)
        if kana_match and not current["kana_text"]:
            current["kana_text"] = kana_match.group(1).strip()
            continue

        cn_match = CN_FIELD_RE.match(line)
        if cn_match and not current["cn_text"]:
            current["cn_text"] = cn_match.group(1).strip()
            continue

        note_match = GRAMMAR_NOTE_RE.match(line)
        if note_match:
            note_text = note_match.group(1).strip()
            if note_text:
                current["grammar_notes"] = (
                    f"{current['grammar_notes']}\n{note_text}" if current["grammar_notes"] else note_text
                )
            current["in_grammar_bullets"] = True
            continue

        block_match = GRAMMAR_BLOCK_RE.match(line)
        if block_match:
            current["in_grammar_bullets"] = False
            body = block_match.group(1).strip()
            refs_found: list[str] = []
            ref_tail = re.search(r"\s*\[([US\d,\s]+)\]\s*$", body)
            if ref_tail:
                refs_found = GRAMMAR_REF_RE.findall(ref_tail.group(1))
                for r in refs_found:
                    if r not in current["grammar_refs"]:
                        current["grammar_refs"].append(r)
                body = body[: ref_tail.start()].strip()
            if "｜" in body or "|" in body:
                sep = "｜" if "｜" in body else "|"
                pt, exp = [x.strip() for x in body.split(sep, 1)]
            else:
                pt, exp = _extract_clause_topic(body), body
            current["explicit_grammar"].append(GrammarPoint(point=pt, explain=exp, refs=refs_found))
            current["grammar_notes"] = (
                f"{current['grammar_notes']}；{pt}：{exp}" if current["grammar_notes"] else f"{pt}：{exp}"
            )
            continue

        unit_match = GRAMMAR_UNIT_RE.match(line)
        if unit_match:
            current["in_grammar_bullets"] = False
            raw_u = unit_match.group(1).strip()
            if raw_u:
                current["grammar_units_raw"] = (
                    f"{current['grammar_units_raw']}、{raw_u}" if current["grammar_units_raw"] else raw_u
                )
            for ref in GRAMMAR_REF_RE.findall(raw_u):
                if ref not in current["grammar_refs"]:
                    current["grammar_refs"].append(ref)
            continue

        vocab_match = VOCAB_LINE_RE.match(line)
        if vocab_match:
            current["in_grammar_bullets"] = False
            current["vocab_drills"].extend(parse_vocab_list(vocab_match.group(1)))
            continue

        if current.get("in_grammar_bullets"):
            sub_match = SUB_BULLET_RE.match(line)
            if sub_match:
                sub_text = sub_match.group(1).strip()
                if sub_text:
                    current["grammar_notes"] = (
                        f"{current['grammar_notes']}\n{sub_text}" if current["grammar_notes"] else sub_text
                    )
                continue

        raise ValueError(f"無法識別的教材列格式：{line!r}")

    flush_current()

    if not lines:
        raise ValueError("教材文本中未解析到任何對話句子。")

    blocks = [
        RawBlock(block_id=idx + 1, dialogue_lines=lines[offset : offset + block_size])
        for idx, offset in enumerate(range(0, len(lines), block_size))
    ]
    merged_tags: list[str] = []
    for t in (header_tags + (tags or [])):
        clean = t.strip()
        if clean and clean not in merged_tags:
            merged_tags.append(clean)
    return RawLesson(
        lesson_id=resolved_id,
        category=category or header_cat or default_category or "未分類",
        title=title or header_title or default_title or resolved_id or "untitled",
        tags=merged_tags,
        source_file=source_file,
        block_size=block_size,
        blocks=blocks,
    )


def parse_lesson_files(
    inputs: list[Path],
    block_size: int = 3,
    lesson_id: str = "",
    category: str = "",
    title: str = "",
    input_root: Path | None = None,
    tags: list[str] | None = None,
) -> RawLesson:
    """讀取一個或多個 .txt 檔（或資料夾）並合併成單一課程：多檔時自動補上小節名稱並連續重編 line_id。"""
    files = expand_input_paths(inputs)
    inferred_cat, inferred_title, inferred_slug = infer_lesson_metadata(files, input_root=input_root)
    resolved_id = lesson_id or inferred_slug

    merged_lines: list[DialogueLine] = []
    first_file_cat = ""
    first_file_title = ""
    collected_tags: list[str] = []

    for f_idx, fpath in enumerate(files):
        parsed = parse_lesson_text(
            fpath.read_text(encoding="utf-8"),
            source_file=str(fpath),
            block_size=block_size,
            lesson_id=resolved_id,
            default_category=inferred_cat,
            default_title="",
        )
        if f_idx == 0:
            first_file_cat = parsed.category
            if parsed.title != resolved_id:
                first_file_title = parsed.title
        for t in parsed.tags:
            if t not in collected_tags:
                collected_tags.append(t)

        file_section = parsed.title if (parsed.title and parsed.title != resolved_id) else fpath.stem
        for block in parsed.blocks:
            for line in block.dialogue_lines:
                if len(files) > 1 and not line.section:
                    line = line.model_copy(update={"section": file_section})
                merged_lines.append(line)

    if len(files) > 1:
        merged_lines = [
            ln.model_copy(update={"line_id": f"{idx:03d}"})
            for idx, ln in enumerate(merged_lines, start=1)
        ]

    blocks = [
        RawBlock(block_id=idx + 1, dialogue_lines=merged_lines[offset : offset + block_size])
        for idx, offset in enumerate(range(0, len(merged_lines), block_size))
    ]
    resolved_cat = category or first_file_cat or inferred_cat or "未分類"
    resolved_title = title or (inferred_title if len(files) > 1 else (first_file_title or inferred_title)) or resolved_id
    resolved_tags = list(tags) if tags else collected_tags

    return RawLesson(
        lesson_id=resolved_id,
        category=resolved_cat,
        title=resolved_title,
        tags=resolved_tags,
        source_file=", ".join(str(f) for f in files),
        block_size=block_size,
        blocks=blocks,
    )


def parse_lesson_file(
    input_path: Path,
    block_size: int = 3,
    lesson_id: str = "",
    category: str = "",
    title: str = "",
    tags: list[str] | None = None,
) -> RawLesson:
    """從單一檔案（或資料夾）讀取日語教材文本並解析為 RawLesson。"""
    return parse_lesson_files(
        [input_path],
        block_size=block_size,
        lesson_id=lesson_id,
        category=category,
        title=title,
        tags=tags,
    )


BREAKDOWN_HINT_RE = re.compile(r"[＋→＝①②③]|變成|變化|去る|去い|接續|接在|詞幹|語幹|て形|た形|ない形|原形|辭書形")
MIN_EXPLAIN_CHARS = 30


def lint_grammar_quality(lesson: RawLesson) -> list[str]:
    """文法講解品質健檢：回傳警告清單（不阻擋流程），標出過於簡略、缺少變化拆解或未涵蓋單元的句子。

    標準對照歌詞學習：每張卡 `point` 為「句型（用途）」，`explain` 需從變化／接續一步步拆到本句語意。
    """
    warnings: list[str] = []
    for block in lesson.blocks:
        for line in block.dialogue_lines:
            tag = f"{line.line_id}（{line.speaker}）"
            if not line.grammar:
                warnings.append(f"{tag}：沒有任何文法卡片")
                continue
            covered_refs = {r for g in line.grammar for r in g.refs}
            uncovered = [r for r in line.grammar_refs if r not in covered_refs]
            if uncovered:
                warnings.append(f"{tag}：文法單元 {'、'.join(uncovered)} 尚未對應到任何文法卡片，可能漏講")
            for g in line.grammar:
                if len(g.explain) < MIN_EXPLAIN_CHARS:
                    warnings.append(f"{tag}：「{g.point}」講解僅 {len(g.explain)} 字，過於簡略")
                elif not BREAKDOWN_HINT_RE.search(g.explain):
                    warnings.append(f"{tag}：「{g.point}」講解缺少變化／接續拆解（如 A→B＋C）")
                if "（" not in g.point and "(" not in g.point:
                    warnings.append(f"{tag}：「{g.point}」標題缺少用途標籤（建議「句型（用途）」）")
    return warnings
