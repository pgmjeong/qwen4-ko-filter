#!/usr/bin/env python3
"""output.weight 에만 붙는 LoRA(GGUF)를 .basalt 팩 사본의 출력층에 합친다. (Basalt 에는 --lora 가 없다)

    python basalt_lora_merge.py merge  --pack ORIG.basalt --lora LORA.gguf --out NEW.basalt [--scale 1.0] [--report R.json]
    python basalt_lora_merge.py verify --pack ORIG.basalt --out NEW.basalt [--report R.json]
    python basalt_lora_merge.py info   --pack ANY.basalt

merge 가 하는 일:
  1. ORIG 를 NEW 로 복사한다(NEW 가 이미 같은 크기로 있으면 복사를 건너뛴다). ORIG 는 읽기만 한다.
  2. 팩의 meta 에서 output.weight 의 형식, 자리, 크기를 읽는다. Q8_0 만 다룬다.
  3. LoRA 의 B 행이 0 이 아닌 행만 풀어 W' = W + scale * (alpha / rank) * (B @ A) 를 계산하고,
     Q8_0 으로 다시 양자화해 NEW 의 같은 자리에 덮어쓴다. 크기는 그대로다.
  4. 출력층이 든 `gguf` 구역의 SHA-256 을 다시 계산해 NEW 의 구역 표에 적는다.
  5. 바뀐 행 수와 다시 양자화하며 생긴 오차를 출력한다.

verify 는 두 파일을 처음부터 끝까지 비교해, 다른 바이트가 (가) 구역 표의 `gguf` 해시 32바이트와
(나) output.weight 안에만 있는지 확인하고 바뀐 행 수를 센다.

필요한 것: Python 3.9 이상과 numpy. 그 밖의 패키지나 라이브러리는 쓰지 않는다.
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
import time

import numpy as np

MAGIC = b"BASALTMF"
HEADER_BYTES = 64 << 10
HEADER = struct.Struct("<8sIIQ40s")
ENTRY = struct.Struct("<64sQQ32s16s")
CHUNK = 64 << 20
Q8_0 = 8
BLOCK = 32                      # Q8_0: 값 32개마다 fp16 눈금 1개 + int8 32개 = 34바이트
BLOCK_BYTES = 34


def read_table(path):
    with open(path, "rb") as f:
        head = f.read(HEADER_BYTES)
    magic, version, n, file_bytes, _ = HEADER.unpack_from(head, 0)
    if magic != MAGIC:
        sys.exit("%s: .basalt 팩이 아닙니다" % path)
    if version != 2:
        sys.exit("%s: 팩 버전 %d, 이 스크립트는 버전 2만 다룹니다" % (path, version))
    sec = {}
    for i in range(n):
        name, off, size, digest, _ = ENTRY.unpack_from(head, HEADER.size + i * ENTRY.size)
        sec[name.rstrip(b"\0").decode()] = (off, size, digest, HEADER.size + i * ENTRY.size)
    return sec, file_bytes


def read_section(path, sec, name):
    off, size = sec[name][:2]
    with open(path, "rb") as f:
        f.seek(off)
        return f.read(size)


def head_tensor(path):
    """output.weight 의 (파일 안 절대 위치, 바이트 수, 행 수, 열 수)."""
    sec, _ = read_table(path)
    meta = json.loads(read_section(path, sec, "meta"))
    t = meta["tensors"]["output.weight"]
    if t["type_id"] != Q8_0:
        sys.exit("output.weight 가 %s 형식입니다. 이 스크립트는 Q8_0 만 다룹니다." % t["type"])
    cols, rows = t["shape"]
    if cols % BLOCK or t["bytes"] != rows * (cols // BLOCK) * BLOCK_BYTES:
        sys.exit("output.weight 의 크기가 Q8_0 과 맞지 않습니다: %r" % (t,))
    return sec, meta, sec["gguf"][0] + t["offset"], t["bytes"], rows, cols


# ---- GGUF 를 읽는 최소한의 코드 (LoRA 파일용) ----
_SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_DTYPE = {0: np.float32, 1: np.float16}


def _gguf_value(f, t):
    if t in _SCALAR:
        s = struct.Struct(_SCALAR[t])
        return s.unpack(f.read(s.size))[0]
    if t == 8:
        n, = struct.unpack("<Q", f.read(8))
        return f.read(n).decode("utf-8", "replace")
    if t == 9:
        et, n = struct.unpack("<IQ", f.read(12))
        return [_gguf_value(f, et) for _ in range(n)]
    sys.exit("LoRA GGUF: 모르는 값 형식 %d" % t)


def read_lora(path, tensor):
    with open(path, "rb") as f:
        magic, version, n_t, n_kv = struct.unpack("<4sIQQ", f.read(24))
        if magic != b"GGUF":
            sys.exit("%s: GGUF 파일이 아닙니다" % path)
        kv = {}
        for _ in range(n_kv):
            k = _gguf_value(f, 8)
            t, = struct.unpack("<I", f.read(4))
            kv[k] = _gguf_value(f, t)
        infos = {}
        for _ in range(n_t):
            name = _gguf_value(f, 8)
            nd, = struct.unpack("<I", f.read(4))
            dims = struct.unpack("<%dQ" % nd, f.read(8 * nd))
            ttype, off = struct.unpack("<IQ", f.read(12))
            infos[name] = (dims, ttype, off)
        align = kv.get("general.alignment", 32)
        base = (f.tell() + align - 1) // align * align
        out = {}
        for name, (dims, ttype, off) in infos.items():
            if ttype not in _DTYPE:
                sys.exit("LoRA 텐서 %s: F32/F16 이 아닌 형식 %d" % (name, ttype))
            f.seek(base + off)
            n = int(np.prod(dims))
            a = np.frombuffer(f.read(n * np.dtype(_DTYPE[ttype]).itemsize), dtype=_DTYPE[ttype]).astype(np.float32)
            out[name] = a.reshape(tuple(reversed(dims)))            # GGUF 는 차원을 거꾸로 적는다
    if kv.get("adapter.type") != "lora":
        sys.exit("%s: adapter.type 이 lora 가 아닙니다" % path)
    a_name, b_name = tensor + ".lora_a", tensor + ".lora_b"
    extra = sorted(set(out) - {a_name, b_name})
    if a_name not in out or b_name not in out or extra:
        sys.exit("이 스크립트는 %s 에만 붙는 LoRA 를 다룹니다. 파일의 텐서: %s" % (tensor, sorted(out)))
    return kv, out[a_name], out[b_name]


# ---- Q8_0 (ggml 의 quantize_row_q8_0_ref / dequantize_row_q8_0 과 같은 계산) ----
def q8_decode(raw, cols):
    """raw: (n, 행 바이트) uint8 -> (n, cols) float32"""
    blk = raw.reshape(raw.shape[0], cols // BLOCK, BLOCK_BYTES)
    d = np.ascontiguousarray(blk[:, :, :2]).view("<f2").astype(np.float32)          # (n, nb, 1)
    q = np.ascontiguousarray(blk[:, :, 2:]).view(np.int8).astype(np.float32)        # (n, nb, 32)
    return (q * d).reshape(raw.shape[0], cols)


def q8_encode(x):
    """x: (n, cols) float32 -> (n, 행 바이트) uint8"""
    n, cols = x.shape
    b = x.reshape(n, cols // BLOCK, BLOCK)
    amax = np.abs(b).max(axis=2, keepdims=True)
    d = (amax / np.float32(127.0)).astype(np.float32)
    with np.errstate(divide="ignore"):
        inv = np.where(d != 0, np.float32(1.0) / d, np.float32(0.0)).astype(np.float32)
    v = b * inv
    q = (np.sign(v) * np.floor(np.abs(v) + np.float32(0.5))).astype(np.int8)        # C 의 roundf 와 같다
    out = np.empty((n, cols // BLOCK, BLOCK_BYTES), dtype=np.uint8)
    out[:, :, :2] = d.astype("<f2").view(np.uint8).reshape(n, cols // BLOCK, 2)
    out[:, :, 2:] = q.view(np.uint8)
    return out.reshape(n, -1)


def rms(x):
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))


def sha256_range(path, off, size, label):
    h = hashlib.sha256()
    t0 = time.time()
    with open(path, "rb") as f:
        f.seek(off)
        left = size
        while left > 0:
            b = f.read(min(CHUNK, left))
            if not b:
                sys.exit("%s: 읽다가 끝났습니다" % path)
            h.update(b)
            left -= len(b)
    print("  %s SHA-256 계산 %.0f초" % (label, time.time() - t0))
    return h.digest()


def cmd_info(a):
    sec, meta, off, nbytes, rows, cols = head_tensor(a.pack)
    print("팩 이름: %s" % meta.get("name"))
    print("output.weight: Q8_0, %d행 x %d, %d바이트, 파일 위치 %d" % (rows, cols, nbytes, off))
    g = sec["gguf"]
    print("gguf 구역: 위치 %d, %d바이트, 표의 SHA-256 %s" % (g[0], g[1], g[2].hex()))


def cmd_merge(a):
    sec, meta, off, nbytes, rows, cols = head_tensor(a.pack)
    kv, A, B = read_lora(a.lora, "output.weight")
    rank = A.shape[0]
    if A.shape != (rank, cols) or B.shape != (rows, rank):
        sys.exit("LoRA 모양이 출력층과 맞지 않습니다: A %s, B %s, 출력층 %d x %d" % (A.shape, B.shape, rows, cols))
    alpha = float(kv.get("adapter.lora.alpha", rank))
    k = np.float32(a.scale * alpha / rank)
    changed = np.flatnonzero(np.abs(B).max(axis=1) > 0)
    print("LoRA: A %s, B %s, alpha %g, rank %d -> 배율 %g, B 가 0 이 아닌 행 %d개" % (A.shape, B.shape, alpha, rank, k, changed.size))
    print("출력층: Q8_0, %d행 x %d, 파일 위치 %d" % (rows, cols, off))

    size = os.path.getsize(a.pack)
    if os.path.abspath(a.pack) == os.path.abspath(a.out):
        sys.exit("--out 은 --pack 과 달라야 합니다 (원본은 고치지 않습니다)")
    if os.path.exists(a.out):
        if os.path.getsize(a.out) != size:
            sys.exit("%s 가 이미 있고 크기가 원본과 다릅니다. 지우고 다시 실행하세요." % a.out)
        print("사본이 이미 있어 복사를 건너뜁니다: %s" % a.out)
    else:
        need = size + (1 << 30)
        free = shutil.disk_usage(os.path.dirname(os.path.abspath(a.out)) or ".").free
        if free < need:
            sys.exit("디스크 여유 %.1f GiB, 필요 %.1f GiB" % (free / 2**30, need / 2**30))
        print("원본을 복사합니다 (%.1f GiB)..." % (size / 2**30))
        t0 = time.time()
        shutil.copyfile(a.pack, a.out)
        print("  복사 %.0f초" % (time.time() - t0))

    row_bytes = nbytes // rows
    src = np.memmap(a.pack, dtype=np.uint8, mode="r", offset=off, shape=(rows, row_bytes))
    dst = np.memmap(a.out, dtype=np.uint8, mode="r+", offset=off, shape=(rows, row_bytes))
    s_w = s_d = s_e = 0.0
    n_val = 0
    max_err = 0.0
    rows_bytes_changed = 0
    step = 4096
    for i in range(0, changed.size, step):
        idx = changed[i:i + step]
        raw = np.array(src[idx])
        W = q8_decode(raw, cols)
        delta = (B[idx] @ A) * k
        target = W + delta
        new = q8_encode(target)
        err = q8_decode(new, cols) - target
        s_w += float(np.sum(np.square(W, dtype=np.float64)))
        s_d += float(np.sum(np.square(delta, dtype=np.float64)))
        s_e += float(np.sum(np.square(err, dtype=np.float64)))
        max_err = max(max_err, float(np.abs(err).max()))
        n_val += W.size
        rows_bytes_changed += int((new != raw).any(axis=1).sum())
        dst[idx] = new
    dst.flush()
    del dst, src

    g_off, g_size, g_old, g_entry = sec["gguf"]
    digest = sha256_range(a.out, g_off, g_size, "gguf 구역")
    with open(a.out, "r+b") as f:
        f.seek(g_entry + 64 + 16)                                   # 이름 64 + 위치 8 + 크기 8 다음이 해시
        f.write(digest)
        f.flush()
        os.fsync(f.fileno())

    rep = {"tensor": "output.weight", "type": "Q8_0", "rows": rows, "cols": cols, "lora_rank": rank, "lora_alpha": alpha,
           "scale": float(k), "rows_lora_nonzero": int(changed.size), "rows_bytes_changed": rows_bytes_changed,
           "rms_weight": (s_w / n_val) ** 0.5, "rms_delta": (s_d / n_val) ** 0.5, "rms_requant_error": (s_e / n_val) ** 0.5,
           "max_requant_error": max_err, "gguf_section_sha256_before": g_old.hex(), "gguf_section_sha256_after": digest.hex()}
    rep["requant_error_over_delta"] = rep["rms_requant_error"] / rep["rms_delta"] if rep["rms_delta"] else None
    print(json.dumps(rep, indent=1, ensure_ascii=False))
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1, ensure_ascii=False)
    print("끝. 다음으로 verify 를 돌려 출력층 밖이 원본과 같은지 확인하세요.")


def cmd_verify(a):
    sec, meta, off, nbytes, rows, cols = head_tensor(a.pack)
    sec2, _ = read_table(a.out)
    size = os.path.getsize(a.pack)
    if os.path.getsize(a.out) != size:
        sys.exit("크기가 다릅니다: %d / %d" % (size, os.path.getsize(a.out)))
    row_bytes = nbytes // rows
    g_entry = sec["gguf"][3]
    hash_lo, hash_hi = g_entry + 80, g_entry + 112
    diff_hash = diff_head = diff_other = 0
    changed_rows = set()
    h1, h2 = hashlib.sha256(), hashlib.sha256()
    t0 = time.time()
    with open(a.pack, "rb") as f1, open(a.out, "rb") as f2:
        pos = 0
        while pos < size:
            b1 = f1.read(CHUNK)
            b2 = f2.read(CHUNK)
            h1.update(b1)
            h2.update(b2)
            if b1 != b2:
                x = np.flatnonzero(np.frombuffer(b1, dtype=np.uint8) != np.frombuffer(b2, dtype=np.uint8)) + pos
                in_hash = (x >= hash_lo) & (x < hash_hi)
                in_head = (x >= off) & (x < off + nbytes)
                diff_hash += int(in_hash.sum())
                diff_head += int(in_head.sum())
                diff_other += int((~in_hash & ~in_head).sum())
                changed_rows.update(np.unique((x[in_head] - off) // row_bytes).tolist())
            pos += len(b1)
    print("  비교 %.0f초" % (time.time() - t0))
    g_off, g_size, g_digest, _ = sec2["gguf"]
    table_ok = sha256_range(a.out, g_off, g_size, "새 팩의 gguf 구역") == g_digest
    rep = {"file_bytes": size, "sha256_original": h1.hexdigest(), "sha256_merged": h2.hexdigest(),
           "bytes_differing_in_section_table_hash": diff_hash, "bytes_differing_in_output_weight": diff_head,
           "bytes_differing_elsewhere": diff_other, "rows_changed": len(changed_rows),
           "merged_gguf_section_hash_matches_table": table_ok}
    print(json.dumps(rep, indent=1, ensure_ascii=False))
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1, ensure_ascii=False)
    ok = diff_other == 0 and table_ok and diff_head > 0
    print("결과: %s" % ("정상 (출력층 밖은 원본과 같음)" if ok else "이상 있음"))
    sys.exit(0 if ok else 1)


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sub = ap.add_subparsers(dest="cmd", required=True)
p = sub.add_parser("merge")
p.add_argument("--pack", required=True, help="원본 .basalt (읽기만 함)")
p.add_argument("--lora", required=True, help="LoRA GGUF")
p.add_argument("--out", required=True, help="새로 만들 .basalt")
p.add_argument("--scale", type=float, default=1.0)
p.add_argument("--report")
p.set_defaults(fn=cmd_merge)
p = sub.add_parser("verify")
p.add_argument("--pack", required=True)
p.add_argument("--out", required=True)
p.add_argument("--report")
p.set_defaults(fn=cmd_verify)
p = sub.add_parser("info")
p.add_argument("--pack", required=True)
p.set_defaults(fn=cmd_info)
a = ap.parse_args()
a.fn(a)
