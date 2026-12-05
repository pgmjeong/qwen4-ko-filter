#!/usr/bin/env python3
"""results/basalt-lora-*.json 을 읽어 조건별 표를 출력한다. 저장된 답변에서 영어 혼입과 괄호 반복도 다시 센다.

    python basalt/basalt_lora_summary.py [--results results]

영어 소문자 단어, 한글에 붙은 로마자 조각, 괄호 반복의 집계 방법은 lora_eval.py / strata_lora_eval.py 와 같다
(코드 블록과 백틱 안은 빼고 센다).
"""
import argparse
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):  # 윈도우 콘솔(CP949)에서 한자를 출력하다 멈추지 않게
    sys.stdout.reconfigure(encoding="utf-8")

HYB = re.compile(r"[가-힣][A-Za-z]{2,}")
LOWER = re.compile(r"(?<![A-Za-z0-9_./\-`'])[a-z]{3,}(?![A-Za-z0-9_./\-`(=])")
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
PAREN = re.compile(r"([가-힣]{1,6})\(\1\)")


def extra(rows):
    hyb = low = par = 0
    for r in rows:
        prose = CODE.sub(" ", r.get("answer") or "")
        hyb += len(HYB.findall(prose))
        low += len(LOWER.findall(prose))
        par += len(PAREN.findall(r.get("answer") or ""))
    return hyb, low, par


def load(d, name):
    p = os.path.join(d, name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def line(cond, s, rows):
    hyb, low, par = extra(rows)
    return "| %s | %d | %d | %d/%d | %d/%d | %s | %d | %d | %d | %d | %.1f |" % (
        cond, s["han_answer"], s["han_thinking"], s["answers_with_han"], s["questions"], s["thinking_with_han"], s["questions"],
        s["other_scripts"] or "0", low, hyb, par, s["tokens"], s["tok_per_s"])


HEAD = ("| 조건 | 한자(답변) | 한자(생각) | 한자 든 답변 | 한자 든 생각 | 다른 문자 | 영어 소문자 단어 | 로마자 조각 | 괄호 반복 | 토큰 | tok/s |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results")
    a = ap.parse_args()
    order = ["nofilter", "proxy", "loraA", "loraB", "loraA+proxy", "loraB+proxy"]

    m = load(a.results, "basalt-lora-main.json")
    print("## 가. 질문 6개 (회별)\n\n" + HEAD)
    for c in order:
        for i, run in enumerate(m.get(c, {}).get("runs", [])):
            print(line("%s #%d" % (c, i + 1), run["summary"], run["questions"]))
    print("\n## 가. 질문 6개 (3회 합계)\n\n" + HEAD)
    for c in order:
        runs = m.get(c, {}).get("runs", [])
        if not runs:
            continue
        rows = [q for r in runs for q in r["questions"]]
        s = {k: sum(r["summary"][k] for r in runs) for k in ("han_answer", "han_thinking", "answers_with_han", "thinking_with_han", "questions", "tokens")}
        other = {}
        for r in runs:
            for k, v in r["summary"]["other_scripts"].items():
                other[k] = other.get(k, 0) + v
        secs = sum(r["summary"]["tokens"] / r["summary"]["tok_per_s"] for r in runs if r["summary"]["tok_per_s"])
        s.update(other_scripts=other, tok_per_s=s["tokens"] / secs if secs else 0)
        print(line(c, s, rows))

    w = load(a.results, "basalt-lora-wide.json")
    print("\n## 마. 넓은 질문 24개\n\n" + HEAD)
    for c in order:
        if c in w:
            print(line(c, w[c]["summary"], w[c]["questions"]))

    h = load(a.results, "basalt-lora-hanreq.json")
    print("\n## 나. 한자 요청\n\n| 조건 | 맞게 답함 | 빈 답변 |\n|---|---|---|")
    for c in order:
        if c in h:
            print("| %s | %d/%d | %d |" % (c, h[c]["summary"]["ok"], h[c]["summary"]["total"], h[c]["summary"]["empty_answers"]))

    sd = load(a.results, "basalt-lora-side.json")
    kc = load(a.results, "basalt-lora-kocode.json")
    print("\n## 다. 부작용\n\n| 조건 | 영어 답변 | 코드 | 도구 호출 | 도구 결과 턴 | 스트리밍 | 한국어+코드 |\n|---|---|---|---|---|---|---|")
    for c in order:
        if c in sd:
            x = sd[c]
            k = kc.get(c, {}).get("questions", [])
            print("| %s | %d/%d | %d/%d | %s | %s | %s | %s |" % (
                c, sum(r["ok"] for r in x["english"]), len(x["english"]), sum(bool(r["ok"]) for r in x["code"]), len(x["code"]),
                x.get("tool_call", {}).get("ok"), x.get("tool_result_turn", {}).get("ok"), x.get("streaming", {}).get("ok"),
                "%d/%d" % (sum(r["ok"] for r in k), len(k)) if k else "-"))

    print("\n## 남은 한자의 예 (가, 마)")
    for c in ("nofilter", "loraA", "loraB"):
        ex_a, ex_t = [], []
        rows = [q for r in m.get(c, {}).get("runs", []) for q in r["questions"]] + w.get(c, {}).get("questions", [])
        for r in rows:
            ex_a += r.get("examples_answer", [])[:2]
            ex_t += r.get("examples_thinking", [])[:1]
        print("- %s 답변: %s" % (c, " / ".join(ex_a[:8])))
        print("- %s 생각: %s" % (c, " / ".join(ex_t[:5])))

    p = load(a.results, "basalt-lora-probe.json")
    if p:
        print("\n## 적용 확인 (다음 토큰 logprob: 원본 → A, B)")
        base = p.get("nofilter", {})
        for k, v in base.items():
            if not isinstance(v, dict) or not v.get("top"):
                continue
            da = dict(map(tuple, p.get("loraA", {}).get(k, {}).get("top") or []))
            db = dict(map(tuple, p.get("loraB", {}).get(k, {}).get("top") or []))
            print("- %s: %s" % (k, ", ".join("%s %.2f → %s, %s" % (t, lp, "%.2f" % da[t] if t in da else "top20 밖",
                                                                    "%.2f" % db[t] if t in db else "top20 밖") for t, lp in v["top"][:6])))


if __name__ == "__main__":
    main()
