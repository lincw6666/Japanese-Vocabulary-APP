#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把對話學習課程與單句語音打包成單一累計包 conversation_pack.zip，供手機 App「💬 對話學習」分頁匯入。

用法：python3 pack_conversations.py [輸出路徑]    （預設：專案根目錄 conversation_pack.zip）
- 內含：manifest.json（index.json）、lessons/<slug>/lesson.json、lessons/<slug>/lines/*.mp3
- 目前僅打包單句對話語音（不含 Podcast 整課音檔），mp3 以 ZIP_STORED 寫入，手機解壓最省記憶體與時間。
- 輸出已列入 .gitignore，不進 git；傳到手機（AirDrop / iCloud Drive）→ App「💬 對話學習」→ 選擇檔案匯入。
"""
import datetime
import json
import os
import sys
import time
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_ROOT = os.path.join(BASE, "conversation_audio_pipeline", "jp_audio_pipeline", "output")


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "conversation_pack.zip")
    index_path = os.path.join(OUT_ROOT, "index.json")
    if not os.path.isfile(index_path):
        raise SystemExit("❌ 找不到對話課程目錄：%s（請先至少編譯一課）" % index_path)

    t0 = time.time()
    with open(index_path, encoding="utf-8") as f:
        index = json.load(f)

    lessons = index.get("lessons") or []
    if not lessons:
        raise SystemExit("❌ index.json 內沒有任何已編譯課程，無法打包。")

    clean_index_lessons = [
        {**item, "podcast_audio": "", "duration_ms": 0}
        for item in lessons
    ]
    manifest = {
        "format": "conversation-pack-v1",
        "createdAt": datetime.datetime.now().isoformat(timespec="seconds"),
        "index": {"lessons": clean_index_lessons},
    }

    audio_count = 0
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            compress_type=zipfile.ZIP_DEFLATED,
        )
        for item in lessons:
            slug = item["id"]
            lesson_json = os.path.join(OUT_ROOT, item["lesson_file"])
            if not os.path.isfile(lesson_json):
                raise SystemExit("❌ 缺少課程 JSON：%s" % lesson_json)
            with open(lesson_json, encoding="utf-8") as f:
                lesson_data = json.load(f)

            clean_lesson = {
                **lesson_data,
                "podcast_audio": "",
                "total_duration_ms": 0,
                "lines": [
                    {**ln, "step_a": None, "step_b": None}
                    for ln in (lesson_data.get("lines") or [])
                ],
            }
            zf.writestr(
                f"lessons/{slug}/lesson.json",
                json.dumps(clean_lesson, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                compress_type=zipfile.ZIP_DEFLATED,
            )

            for ln in lesson_data.get("lines") or []:
                rel_line = ln.get("line_audio")
                if not rel_line:
                    continue
                line_mp3 = os.path.join(OUT_ROOT, slug, rel_line)
                if not os.path.isfile(line_mp3):
                    raise SystemExit("❌ 缺少單句音檔：%s" % line_mp3)
                zf.write(
                    line_mp3,
                    f"lessons/{slug}/{rel_line}",
                    compress_type=zipfile.ZIP_STORED,
                )
                audio_count += 1

    mb = os.path.getsize(out) / 1048576
    print("✅ %d 課・%d 個單句音檔 → %s（%.2f MB，%.2fs）" % (len(lessons), audio_count, out, mb, time.time() - t0))


if __name__ == "__main__":
    main()
