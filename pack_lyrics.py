#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 lyrics/index.json 與 lyrics/s_*.json 打包成 lyrics_pack.json.gz，供手機 App「匯入歌詞包」使用。

用法：python3 pack_lyrics.py [輸出路徑]    （預設：專案根目錄 lyrics_pack.json.gz）
注意：歌詞受著作權保護，輸出檔已列入 .gitignore，絕不可 commit / 公開。
傳到手機：AirDrop 或 iCloud Drive → App「歌詞學習」→ 選擇歌詞包匯入。
"""
import gzip, json, os, sys, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
LY = os.path.join(BASE, "lyrics")

def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "lyrics_pack.json.gz")
    with open(os.path.join(LY, "index.json"), encoding="utf-8") as f:
        index = json.load(f)
    songs = {}
    for s in index["songs"]:
        with open(os.path.join(LY, s["file"]), encoding="utf-8") as f:
            songs[s["file"]] = json.load(f)
    pack = {"format": "lyrics-pack-v1", "createdAt": datetime.datetime.now().isoformat(timespec="seconds"),
            "index": index, "songs": songs}
    raw = json.dumps(pack, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.open(out, "wb", compresslevel=9) as f:
        f.write(raw)
    print("✅ %d 首 → %s（原始 %.1f MB → 壓縮 %.1f MB）" % (len(songs), out, len(raw) / 1e6, os.path.getsize(out) / 1e6))

if __name__ == "__main__":
    main()
