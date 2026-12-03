#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「GitHub 舊語音包（audio_packages/*.zip）以外」的所有本機語音，打成一個累計包 audio_extra.zip。

用法：python3 pack_audio_import.py [輸出路徑]    （預設：專案根目錄 audio_extra.zip）

- 基準 = audio_packages/*.zip 目前的內容（之後不再更新）。本機 audio/ 與 audio/grammar/ 內
  「基準裡沒有」或「內容和基準不同（CRC 不同，例如重新生成過）」的 mp3 都會進包。
- 每次都是累計全部額外語音：手機只要匯入「最新的一包」，重複匯入無害（同檔名覆蓋）。
- 沒有任何狀態檔；輸出已列入 .gitignore，不進 git。
- 傳到手機：AirDrop / iCloud Drive → App「設定」→「匯入額外語音包」。
"""
import glob, os, sys, time, zipfile, zlib

BASE = os.path.dirname(os.path.abspath(__file__))
AUDIO = os.path.join(BASE, "audio")
PKG_DIR = os.path.join(BASE, "audio_packages")


def crc_of(path):
    c = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b: break
            c = zlib.crc32(b, c)
    return c & 0xFFFFFFFF


def baseline():
    base = {}
    for z in sorted(glob.glob(os.path.join(PKG_DIR, "*.zip"))):
        with zipfile.ZipFile(z) as zf:
            for i in zf.infolist():
                if i.filename.endswith(".mp3"):
                    base[i.filename] = i.CRC
    return base


def local_files():
    out = {}
    for f in sorted(os.listdir(AUDIO)):
        if f.endswith(".mp3"): out[f] = os.path.join(AUDIO, f)
    gdir = os.path.join(AUDIO, "grammar")
    if os.path.isdir(gdir):
        for f in sorted(os.listdir(gdir)):
            if f.endswith(".mp3"): out["grammar/" + f] = os.path.join(gdir, f)
    return out


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "audio_extra.zip")
    t0 = time.time()
    base = baseline()
    local = local_files()
    extra, changed = [], 0
    for name, path in local.items():
        if name not in base: extra.append(name)
        elif crc_of(path) != base[name]: extra.append(name); changed += 1
    if not extra:
        print("沒有額外語音（本機與基準 zip 完全相同），不產生檔案。")
        return
    # mp3 已壓縮，用 STORED 不浪費時間，手機端解壓也最省記憶體
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zf:
        for name in extra:
            zf.write(local[name], name)
    mb = os.path.getsize(out) / 1048576
    print("✅ 額外語音 %d 個（其中 %d 個與基準不同）→ %s（%.1f MB，%.1fs）" % (len(extra), changed, out, mb, time.time() - t0))
    print("   基準 zip 內 %d 個、本機 %d 個。傳到手機後在 App 設定頁匯入。" % (len(base), len(local)))


if __name__ == "__main__":
    main()
