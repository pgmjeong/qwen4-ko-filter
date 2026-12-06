#!/usr/bin/env python3
"""strata_eval.py 결과 파일(조건 × 회차)을 모아 0.2.25 때와 같은 항목으로 집계한다.

    python strata028_summary.py --dir results --prefix strata028- --conds none proxy s6 lora lora+proxy [--json results/strata028-summary.json]

파일 이름은 <prefix><cond>-r<N>.json (messages 경로)와 <prefix><cond>-chat.json (chat 경로)이다.
항목: 한자, 답변 속 한자, 다른 문자, 한글+로마자, 영어 소문자 단어, 괄호 반복, 빈 답, 잘린 답, 토큰, tok/s.
한글+로마자, 영어 소문자 단어, 괄호 반복은 strata_lora_eval.py 와 같은 정규식으로 답변(코드 블록 제외)에서 센다.
"""
import argparse
import collections
import glob
import json
import os
import re

HYB1 = re.compile(r"[가-힣][A-Za-z]{2,}")
LOWER = re.compile(r"(?<![A-Za-z0-9_./\-`'])[a-z]{3,}(?![A-Za-z0-9_./\-`(=])")
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
PAREN = re.compile(r"([가-힣]{1,6})\(\1\)")
HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿\U00020000-\U0003134f]")


def one(path):
    d = json.load(open(path, encoding="utf-8"))
    t = collections.Counter()
    other = collections.Counter()
    for q in d["questions"]:
        ans = q.get("answer") or ""
        sc = q.get("scripts") or {}
        t["han"] += sc.get("HAN", 0)
        for k, v in sc.items():
            if k != "HAN":
                other[k] += v
        t["han_answer"] += len(HAN.findall(ans))
        prose = CODE.sub(" ", ans)
        t["hybrid"] += len(HYB1.findall(prose))
        t["lower_en"] += len(LOWER.findall(prose))
        t["paren"] += len(PAREN.findall(ans))
        t["empty"] += 0 if ans.strip() else 1
        stop = ((q.get("info") or {}).get("stop_reason") or (q.get("info") or {}).get("finish_reason") or "")
        t["cut"] += 1 if stop in ("max_tokens", "length") else 0
        t["tokens"] += int(q.get("tokens") or 0)
        tps = float(q.get("tok_per_s") or 0)
        t["secs"] += int(q.get("tokens") or 0) / tps if tps else 0
    checks = {}
    for k, v in (d.get("checks") or {}).items():
        if isinstance(v, dict):
            checks[k] = {"han": (v.get("scripts") or {}).get("HAN", 0), "other": {a: b for a, b in (v.get("scripts") or {}).items() if a != "HAN"},
                         "stop": (v.get("info") or {}).get("stop_reason"), "calls": len(v.get("calls") or []), "status": (v.get("info") or {}).get("status")}
    return t, other, checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="results")
    ap.add_argument("--prefix", default="strata028-")
    ap.add_argument("--conds", nargs="+", required=True)
    ap.add_argument("--json")
    a = ap.parse_args()
    out = {}
    print("| 조건 | 경로 | 회차 | 한자 | 답변 속 한자 | 다른 문자 | 한글+로마자 | 영어 소문자 단어 | 괄호 반복 | 빈 답 | 잘린 답 | 생성 토큰 | tok/s |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for c in a.conds:
        files = sorted(glob.glob(os.path.join(a.dir, "%s%s-r*.json" % (a.prefix, c))))
        chat = os.path.join(a.dir, "%s%s-chat.json" % (a.prefix, c))
        groups = [("messages", files)] + ([("chat", [chat])] if os.path.exists(chat) else [])
        out[c] = {}
        for route, fs in groups:
            if not fs:
                continue
            per = [one(f) for f in fs]
            runs = []
            for t, other, checks in per:
                runs.append({"han": t["han"], "han_answer": t["han_answer"], "other": dict(other), "hybrid": t["hybrid"], "lower_en": t["lower_en"],
                             "paren": t["paren"], "empty": t["empty"], "cut": t["cut"], "tokens": t["tokens"],
                             "tok_per_s": round(t["tokens"] / t["secs"], 1) if t["secs"] else 0, "checks": checks})
            n = len(runs)
            avg = lambda k: round(sum(r[k] for r in runs) / n, 1)
            each = lambda k: "" if n == 1 else " (" + ", ".join(str(r[k]) for r in runs) + ")"
            oth = collections.Counter()
            for r in runs:
                oth.update(r["other"])
            oth_s = "%s%s" % (round(sum(oth.values()) / n, 1), (" " + json.dumps(dict(oth), ensure_ascii=False)) if oth else "")
            out[c][route] = {"runs": runs, "files": [os.path.basename(f) for f in fs]}
            print("| %s | %s | %d | %s%s | %s | %s | %s%s | %s%s | %s%s | %d | %d | %s | %s |" % (
                c, route, n, avg("han"), each("han"), avg("han_answer"), oth_s, avg("hybrid"), each("hybrid"), avg("lower_en"), each("lower_en"),
                avg("paren"), each("paren"), sum(r["empty"] for r in runs), sum(r["cut"] for r in runs), avg("tokens"), avg("tok_per_s")))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
