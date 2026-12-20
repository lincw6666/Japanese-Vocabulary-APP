"""對話教材狀態追蹤：以雙重 MD5（raw_md5 / processed_md5）避免重複分類、重寫文法與編譯。"""

import datetime
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

SUPPORTED_SUFFIXES = {".txt", ".md"}
DEFAULT_INPUT_ROOT = Path("input")
DEFAULT_STATE_PATH = Path("state.json")


def md5_of(path: Path) -> str:
    """串流計算檔案 MD5 摘要。"""
    digest = hashlib.md5()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def load_state(state_path: Path = DEFAULT_STATE_PATH) -> dict[str, dict[str, Any]]:
    """讀取 state.json；檔案不存在時回傳空 dict。"""
    if not state_path.exists():
        return {}
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"state.json 格式錯誤，預期為物件（dict）：{state_path}")
    return data


def save_state(state: dict[str, dict[str, Any]], state_path: Path = DEFAULT_STATE_PATH) -> None:
    """原子寫入 state.json（sort_keys 維持穩定輸出）。"""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".state_", suffix=".json", dir=state_path.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, state_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def record_state_entry(
    state_path: Path,
    key: str,
    processed_path: Path,
    lesson_id: str,
    category: str = "",
    title: str = "",
    tags: list[str] | None = None,
    original_name: str = "",
    raw_md5: str = "",
    status: str = "compiled",
) -> dict[str, Any]:
    """記錄或更新單一對話檔的 raw_md5、processed_md5 與課程中繼資訊。"""
    if not processed_path.is_file():
        raise FileNotFoundError(f"找不到要記錄的對話檔案：{processed_path}")

    state = load_state(state_path)
    prev = state.get(key, {})
    processed_md5 = md5_of(processed_path)
    entry: dict[str, Any] = {
        "original_name": original_name or prev.get("original_name") or Path(key).name,
        "raw_md5": raw_md5 or prev.get("raw_md5") or processed_md5,
        "processed_md5": processed_md5,
        "lesson_id": lesson_id or prev.get("lesson_id") or "",
        "category": category or prev.get("category") or "",
        "title": title or prev.get("title") or "",
        "tags": list(tags) if tags is not None else list(prev.get("tags") or []),
        "status": status,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    state[key] = entry
    save_state(state, state_path)
    return entry


def _iter_input_files(input_root: Path) -> list[Path]:
    """遞迴列出 input/ 下所有支援副檔名且非隱藏的檔案。"""
    if not input_root.is_dir():
        return []
    found: list[Path] = []
    for p in sorted(input_root.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(input_root).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        if p.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        found.append(p)
    return found


def list_existing_categories(input_root: Path = DEFAULT_INPUT_ROOT) -> list[str]:
    """列出 input/ 第一層既有的非隱藏分類資料夾名稱。"""
    if not input_root.is_dir():
        return []
    return sorted(
        p.name for p in input_root.iterdir() if p.is_dir() and not p.name.startswith(".")
    )


def _build_md5_lookup(state: dict[str, dict[str, Any]]) -> dict[str, tuple[str, str]]:
    """建立 md5 -> (state_key, 'raw_md5' | 'processed_md5') 反向索引。"""
    lookup: dict[str, tuple[str, str]] = {}
    for key, info in state.items():
        proc = info.get("processed_md5")
        raw = info.get("raw_md5")
        if proc:
            lookup.setdefault(proc, (key, "processed_md5"))
        if raw:
            lookup.setdefault(raw, (key, "raw_md5"))
    return lookup


def scan_input_dir(
    input_root: Path = DEFAULT_INPUT_ROOT,
    state_path: Path = DEFAULT_STATE_PATH,
) -> dict[str, Any]:
    """掃描 input/ 與 state.json，區分新檔、重複檔、未變動略過、內容異動與未追蹤子目錄檔。"""
    state = load_state(state_path)
    md5_lookup = _build_md5_lookup(state)
    categories = list_existing_categories(input_root)

    new_root: list[dict[str, str]] = []
    duplicate_root: list[dict[str, str]] = []
    untracked_sub: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    changed: list[dict[str, str]] = []

    for fpath in _iter_input_files(input_root):
        rel = fpath.relative_to(input_root).as_posix()
        rel_parts = fpath.relative_to(input_root).parts
        digest = md5_of(fpath)

        if rel in state:
            info = state[rel]
            recorded_md5 = info.get("processed_md5", "")
            base = {
                "path": rel,
                "md5": digest,
                "lesson_id": info.get("lesson_id", ""),
                "category": info.get("category", ""),
                "title": info.get("title", ""),
            }
            if digest == recorded_md5:
                skipped.append(base)
            else:
                changed.append({**base, "old_md5": recorded_md5})
            continue

        if len(rel_parts) == 1:
            if digest in md5_lookup:
                matched_key, matched_by = md5_lookup[digest]
                duplicate_root.append(
                    {
                        "path": rel,
                        "md5": digest,
                        "matched_key": matched_key,
                        "matched_by": matched_by,
                    }
                )
            else:
                new_root.append({"path": rel, "md5": digest})
        else:
            item: dict[str, str] = {"path": rel, "md5": digest}
            if digest in md5_lookup:
                item["duplicate_of"] = md5_lookup[digest][0]
            untracked_sub.append(item)

    return {
        "categories": categories,
        "new_root": new_root,
        "duplicate_root": duplicate_root,
        "untracked_sub": untracked_sub,
        "changed": changed,
        "skipped": skipped,
        "total_tracked": len(state),
    }


def format_scan_report(result: dict[str, Any]) -> str:
    """將掃描結果轉為易讀的繁體中文摘要。"""
    lines: list[str] = []
    cats = result.get("categories") or []
    lines.append(f"📂 既有分類資料夾：{('、'.join(cats)) if cats else '（尚無）'}")

    new_root = result["new_root"]
    duplicate_root = result["duplicate_root"]
    untracked_sub = result["untracked_sub"]
    changed = result["changed"]
    skipped = result["skipped"]

    lines.append(f"🆕 待處理新檔（input/ 根目錄）：{len(new_root)} 個")
    for item in new_root:
        lines.append(f"  - {item['path']}（raw_md5={item['md5']}）")

    if duplicate_root:
        lines.append(f"♻️ 重複檔案（input/ 根目錄，內容與已匯入檔相同）：{len(duplicate_root)} 個")
        for item in duplicate_root:
            lines.append(
                f"  - {item['path']} ≒ {item['matched_key']}（比對 {item['matched_by']}）"
            )

    if untracked_sub:
        lines.append(f"📥 未追蹤子目錄檔案：{len(untracked_sub)} 個")
        for item in untracked_sub:
            dup = f"（內容同 {item['duplicate_of']}）" if item.get("duplicate_of") else ""
            lines.append(f"  - {item['path']}（md5={item['md5']}）{dup}")

    lines.append(f"🔄 內容有變動需重轉：{len(changed)} 個")
    for item in changed:
        lines.append(
            f"  - {item['path']}（{item['lesson_id']}：{item['old_md5'][:8]} → {item['md5'][:8]}）"
        )

    lines.append(f"⏭️ 已轉換略過（MD5 未變）：{len(skipped)} 個")
    for item in skipped:
        tag = f" → {item['lesson_id']}" if item.get("lesson_id") else ""
        lines.append(f"  - {item['path']}{tag}")

    if not new_root and not untracked_sub and not changed:
        lines.append("✅ 全部已是最新，無需處理。")
    return "\n".join(lines)


def format_status_report(state: dict[str, dict[str, Any]]) -> str:
    """將 state.json 轉為清單摘要。"""
    if not state:
        return "目前 state.json 尚無任何已記錄的對話檔案。"
    lines = [f"共記錄 {len(state)} 個對話檔案："]
    for key in sorted(state.keys()):
        info = state[key]
        cat = info.get("category") or "未分類"
        title = info.get("title") or info.get("lesson_id") or ""
        orig = info.get("original_name") or ""
        orig_note = f"（原檔：{orig}）" if orig and orig != Path(key).name else ""
        status = info.get("status") or "compiled"
        updated = info.get("updated_at") or ""
        tags = info.get("tags") or []
        tag_note = f" #{',#'.join(tags)}" if tags else ""
        lines.append(f"  - [{cat}] {key}{orig_note} → {info.get('lesson_id', '')} | {title}{tag_note} [{status}] {updated}")
    return "\n".join(lines)
