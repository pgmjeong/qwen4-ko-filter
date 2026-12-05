#!/usr/bin/env python3
"""output.weight 에만 붙는 LoRA(GGUF)를 원본 GGUF 사본의 output.weight 에 합친다. (Strata처럼 --lora 가 없는 엔진용)

    python strata_lora_merge.py --base BASE_SHARD.gguf --lora LORA.gguf --out MERGED_SHARD.gguf \
                                --ggml /path/to/llama.cpp/build/bin/libggml-base.so [--scale 1.0]

하는 일:
  1. BASE 를 OUT 으로 복사한다(원본은 열기만 한다).
  2. output.weight 를 풀어(dequantize) W' = W + scale * (alpha / rank) * (B @ A) 를 계산한다.
  3. W' 를 원래와 같은 양자화 형식으로 다시 양자화해 OUT 의 같은 자리에 덮어쓴다(바이트 수가 같으므로 헤더는 그대로).
     변화가 없는 행(B 의 행이 모두 0)은 원래 바이트를 그대로 둔다.
  4. 다시 양자화하며 생긴 오차를 출력한다.

필요한 것: numpy, gguf 패키지, llama.cpp 의 libggml-base (ggml_quantize_chunk 를 ctypes 로 부른다).
"""
import argparse
import ctypes
import json
import shutil

import numpy as np
from gguf import GGUFReader, quants

ap = argparse.ArgumentParser()
ap.add_argument("--base", required=True)
ap.add_argument("--lora", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--ggml", required=True, help="libggml-base.so / ggml-base.dll 경로")
ap.add_argument("--scale", type=float, default=1.0)
ap.add_argument("--tensor", default="output.weight")
ap.add_argument("--report", help="오차 요약을 쓸 JSON 파일")
a = ap.parse_args()

lr = GGUFReader(a.lora)
alpha = float(lr.fields["adapter.lora.alpha"].contents())
lt = {t.name: t for t in lr.tensors}
A = np.asarray(lt[a.tensor + ".lora_a"].data, dtype=np.float32)     # (rank, in)
B = np.asarray(lt[a.tensor + ".lora_b"].data, dtype=np.float32)     # (out, rank)
rank = A.shape[0]
assert B.shape[1] == rank, (A.shape, B.shape)
k = a.scale * alpha / rank
print("lora: A %s B %s alpha %g rank %d -> scale %g" % (A.shape, B.shape, alpha, rank, k))

br = GGUFReader(a.base)
bt = next(t for t in br.tensors if t.name == a.tensor)
qtype, offset, nbytes = bt.tensor_type, int(bt.data_offset), int(bt.n_bytes)
raw = np.asarray(bt.data, dtype=np.uint8).reshape(-1)
assert raw.size == nbytes
W = quants.dequantize(np.asarray(bt.data), qtype).astype(np.float32)
rows, cols = W.shape
assert (rows, cols) == (B.shape[0], A.shape[1]), (W.shape, A.shape, B.shape)
print("base: %s %s %s, %d bytes at offset %d" % (a.tensor, qtype.name, W.shape, nbytes, offset))

delta = (B @ A) * np.float32(k)
changed = np.flatnonzero(np.abs(B).max(axis=1) > 0)
target = np.ascontiguousarray(W + delta)

lib = ctypes.CDLL(a.ggml)
lib.ggml_quantize_chunk.restype = ctypes.c_size_t
lib.ggml_quantize_chunk.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int64, ctypes.c_int64, ctypes.c_int64,
                                    ctypes.c_void_p]
lib.ggml_quantize_init.argtypes = [ctypes.c_int]
lib.ggml_quantize_init(int(qtype))
buf = np.empty(nbytes, dtype=np.uint8)
n = lib.ggml_quantize_chunk(int(qtype), target.ctypes.data, buf.ctypes.data, 0, rows, cols, None)
assert n == nbytes, (n, nbytes)

row_bytes = nbytes // rows
new = raw.copy().reshape(rows, row_bytes)
new[changed] = buf.reshape(rows, row_bytes)[changed]
got = quants.dequantize(new.reshape(np.asarray(bt.data).shape), qtype).astype(np.float32)


def rms(x):
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))


c = changed
rep = {"tensor": a.tensor, "type": qtype.name, "rows": rows, "cols": cols, "rows_changed": int(c.size), "scale": k,
       "rms_weight": rms(W[c]), "rms_delta": rms(delta[c]), "rms_requant_error": rms(got[c] - target[c]),
       "max_abs_requant_error": float(np.abs(got[c] - target[c]).max()),
       "requant_error_over_delta": rms(got[c] - target[c]) / rms(delta[c]),
       "unchanged_rows_identical": bool(np.array_equal(np.delete(new, c, axis=0), np.delete(raw.reshape(rows, row_bytes), c, axis=0)))}
print(json.dumps(rep, indent=1))
if a.report:
    json.dump(rep, open(a.report, "w"), indent=1)

shutil.copyfile(a.base, a.out)
with open(a.out, "r+b") as f:
    f.seek(offset)
    f.write(new.tobytes())
print("wrote", a.out)
