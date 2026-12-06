#!/usr/bin/env python3
"""실행 파일과 DLL 에 박힌 CUDA fatbin 을 찾아 (종류, 아키텍처)별 개수를 센다.

cuobjdump 가 없는 곳이나 윈도우 PE 파일(.exe, .dll)을 리눅스에서 볼 때 쓴다. fatbin 머리(magic 0xBA55ED50)를
파일 안에서 찾고, 그 안의 각 항목 머리에서 종류(ELF=SASS, PTX)와 sm 번호를 읽는다. 압축된 항목도 머리는 압축되지 않으므로
아키텍처 목록은 읽힌다. 리눅스 엔진에서 cuobjdump --list-elf/--list-ptx 와 개수가 같은 것을 확인했다.

    python strata028_fatbin_archs.py FILE... [--json OUT]
"""
import argparse
import collections
import json
import mmap
import os
import struct

MAGIC = struct.pack("<I", 0xBA55ED50)


def scan(path):
    with open(path, "rb") as f:
        if os.fstat(f.fileno()).st_size == 0:
            return 0, {}
        m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    cnt = collections.Counter()
    pos = nfat = 0
    while True:
        i = m.find(MAGIC, pos)
        if i < 0:
            break
        try:
            _ver, hsz, fsz = struct.unpack_from("<HHQ", m, i + 4)
        except struct.error:
            break
        if hsz != 16 or fsz == 0 or fsz > len(m):
            pos = i + 4
            continue
        nfat += 1
        e, end = i + hsz, i + hsz + fsz
        while e < end:
            kind, _, ehsz, psz = struct.unpack_from("<HHIQ", m, e)
            if ehsz == 0:
                break
            arch = struct.unpack_from("<I", m, e + 28)[0]
            cnt["%s sm_%d" % ("PTX" if kind == 1 else "ELF" if kind == 2 else "kind%d" % kind, arch)] += 1
            e += ehsz + psz
        pos = end
    return nfat, dict(sorted(cnt.items()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json")
    a = ap.parse_args()
    out = {}
    for p in a.files:
        n, c = scan(p)
        key = "/".join(p.rstrip("/").split("/")[-2:])
        out[key] = {"bytes": os.path.getsize(p), "fatbins": n, "entries": c}
        print(key, "fatbins", n, c)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
