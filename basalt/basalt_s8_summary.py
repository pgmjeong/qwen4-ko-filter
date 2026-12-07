#!/usr/bin/env python3
"""HANDOFF-basalt-sysprompt-s8.md 의 가 ~ 다 결과를 모아 라절의 항목으로 집계한다.

    python basalt/basalt_s8_summary.py --conds S6 S8 S9 [--dir results] [--json results/basalt-s8-summary.json] [--examples]

읽는 파일 (--dir 아래):
  가  basalt-s8-real-<cond>.json        (basalt_s8_eval.py)
  나  basalt-s8-code-<cond>.json        (basalt_coding_eval.py run + grade)
  다  basalt-s8-wide.json, -hanreq.json, -side.json, -kocode.json  (basalt_lora_eval.py, cond 별 키)

표준 라이브러리만 쓴다.
"""
import argparse
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from s8_metrics import aggregate, measure, prose  # noqa: E402

ASCII_WORD = re.compile(r"(?<![A-Za-z])[A-Za-z]{2,}(?![A-Za-z])")
ALT_LATIN = re.compile(r"[가-힣][\(（][A-Za-z][A-Za-z \-]{2,30}[\)）]")       # 한국어(영어) 병기
HANREQ_BASE = ("library_school", "ongojisin", "cheonjamun", "daehanminguk", "economy_society", "in_ip", "zh_translate", "tools_present")


def load(p):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def mix_block(ms):
    a, t = aggregate(ms, "answer"), aggregate(ms, "thinking")
    return {"answer": a, "thinking": t}


def summary_real(d, max_run=None):
    allitems = {k: v for k, v in d["items"].items() if not max_run or v.get("run", 0) <= max_run}
    items = [v for v in allitems.values() if v.get("status") == 200 and v.get("metrics")]
    ms = [v["metrics"] for v in items]
    # Basalt 는 앞부분 캐시가 맞으면 input_tokens 를 몇 개로만 알린다. 100 미만은 캐시 적중으로 보고 뺀다.
    ins = sorted(v["input_tokens"] for v in items if (v.get("input_tokens") or 0) >= 100)
    out = {"requests": len(allitems), "ok": len(items), "errors": len(allitems) - len(items),
           "cut_off": sum(1 for v in items if v.get("stop") in ("max_tokens", "length")),
           "empty": sum(1 for v in items if not (v.get("answer") or "").strip()),
           "output_tokens": sum(v.get("output_tokens") or 0 for v in items),
           "tok_per_s_median": statistics.median([v["tok_per_s"] for v in items if v.get("tok_per_s")]) if items else 0,
           "input_tokens": {"min": ins[0], "median": statistics.median(ins), "max": ins[-1]} if ins else None,
           "english_words": sum(len(ASCII_WORD.findall(prose(v.get("answer")))) for v in items),
           "alt_latin": sum(len(ALT_LATIN.findall(prose(v.get("answer")))) for v in items)}
    out.update(mix_block(ms))
    per_run = {}
    for v in items:
        per_run.setdefault(v["run"], []).append(v["metrics"])
    out["per_run_answer_total"] = {r: aggregate(m, "answer")["total"] for r, m in sorted(per_run.items())}
    out["mixed_items"] = [{"key": k, "answer_examples": v["metrics"]["answer"]["examples"]}
                          for k, v in sorted(allitems.items()) if v.get("metrics") and v["metrics"]["answer"]["mixed"]]
    return out


def summary_code(d):
    items = [v for v in d["items"].values() if v.get("status") == 200]
    ms = [measure(v.get("answer"), v.get("thinking")) for v in items]
    out = {"items": len(items), "english_words_prose": sum(len(ASCII_WORD.findall(prose(v.get("answer")))) for v in items),
           "alt_latin": sum(len(ALT_LATIN.findall(prose(v.get("answer")))) for v in items)}
    out.update(mix_block(ms))
    out["mixed_items"] = [{"key": k, "answer_examples": m["answer"]["examples"]} for (k, v), m in
                          zip([(k, v) for k, v in sorted(d["items"].items()) if v.get("status") == 200],
                              [measure(v.get("answer"), v.get("thinking")) for k, v in sorted(d["items"].items()) if v.get("status") == 200])
                          if m["answer"]["mixed"]]
    return out


def rows_of(res):
    if res is None:
        return []
    if "runs" in res:
        return [q for r in res["runs"] for q in r["questions"]]
    if "questions" in res:
        return res["questions"]
    return []


def summary_wide(res):
    rows = [r for r in rows_of(res) if "error" not in r]
    ms = [measure(r.get("answer"), r.get("thinking")) for r in rows]
    noname = [m for r, m in zip(rows, ms) if r["id"] != "names"]
    out = {"answers": len(rows), "errors": len(rows_of(res)) - len(rows),
           "cut_off": sum(1 for r in rows if r.get("stop") in ("max_tokens", "length")),
           "han_gloss": sum(r.get("han_gloss", 0) for r in rows if r["id"] != "names"),
           "han_inline": sum(r.get("han_inline", 0) for r in rows if r["id"] != "names"),
           "english_words": sum(len(ASCII_WORD.findall(prose(r.get("answer")))) for r in rows),
           "alt_latin": sum(len(ALT_LATIN.findall(prose(r.get("answer")))) for r in rows),
           "tokens": sum(r.get("tokens", 0) for r in rows)}
    out.update(mix_block(ms))
    out["excluding_names"] = mix_block(noname)
    out["mixed_items"] = [{"id": r["id"], "answer_examples": m["answer"]["examples"]} for r, m in zip(rows, ms) if m["answer"]["mixed"]]
    return out


def summary_hanreq(res):
    rows = rows_of(res)
    base = [r for r in rows if r["id"] in HANREQ_BASE]
    extra = [r for r in rows if r["id"] not in HANREQ_BASE]
    return {"hanreq_ok": sum(1 for r in base if r.get("ok")), "hanreq_total": len(base),
            "extra_ok": sum(1 for r in extra if r.get("ok")), "extra_total": len(extra),
            "failed": [{"id": r["id"], "answer": (r.get("answer") or "")[:300]} for r in rows if not r.get("ok")]}


def summary_side(res):
    if not res:
        return None
    out = {"english_ok": [r.get("ok") for r in res.get("english", [])], "code_ok": [r.get("ok") for r in res.get("code", [])]}
    for k in ("tool_call", "tool_result_turn", "streaming"):
        if k in res:
            out[k] = res[k].get("ok")
    return out


def summary_kocode(res):
    rows = rows_of(res)
    return {"ok": [r.get("ok") for r in rows], "english_words": sum(len(ASCII_WORD.findall(r.get("answer") or "")) for r in rows),
            "english_words_prose": sum(len(ASCII_WORD.findall(prose(r.get("answer")))) for r in rows),
            "alt_latin": sum(len(ALT_LATIN.findall(prose(r.get("answer")))) for r in rows),
            "mix": mix_block([measure(r.get("answer"), r.get("thinking")) for r in rows if "error" not in r])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conds", nargs="+", default=["S6", "S8", "S9"])
    ap.add_argument("--dir", default="results")
    ap.add_argument("--json")
    ap.add_argument("--real-runs", type=int, help="가를 이 회차까지만 셈(조건 사이 회차를 맞출 때)")
    ap.add_argument("--examples", action="store_true", help="혼입 답변의 자리를 모두 출력")
    a = ap.parse_args()
    D = lambda n: os.path.join(a.dir, n)  # noqa: E731
    wide, hanreq, side, kocode = (load(D("basalt-s8-%s.json" % n)) or {} for n in ("wide", "hanreq", "side", "kocode"))
    out = {}
    for c in a.conds:
        o = {}
        r = load(D("basalt-s8-real-%s.json" % c))
        if r:
            o["real"] = summary_real(r, a.real_runs)
        k = load(D("basalt-s8-code-%s.json" % c))
        if k:
            o["code"] = summary_code(k)
        if c in wide:
            o["wide3"] = summary_wide(wide[c])
        if c in hanreq:
            o["hanreq2"] = summary_hanreq(hanreq[c])
        if c in side:
            o["side"] = summary_side(side[c])
        if c in kocode:
            o["kocode"] = summary_kocode(kocode[c])
        out[c] = o

    def line(name, b):
        a_, t_ = b["answer"], b["thinking"]
        return "| %s | %d | %d | %d | %d | %d | %d/%d | %.2f | %d | %d | %d | %d |" % (
            name, a_["chars"], a_["kana"], a_["latin_acc"], a_["han"], a_["han_ext"], a_["mixed_answers"], a_["n"], a_["per10k"],
            t_["kana"], t_["latin_acc"], t_["han"], t_["han_ext"])
    print("| 조건 / 시험 | 산문 글자 | 가나 | 악센트 라틴 낱말 | 한자 | 확장B+ 한자 | 혼입 답변 | 1만 자당 | 생각 가나 | 생각 악센트 | 생각 한자 | 생각 확장B+ |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for part, label in (("real", "가"), ("code", "나"), ("wide3", "다 wide3")):
        for c in a.conds:
            if part in out[c]:
                print(line("%s %s" % (c, label), out[c][part]))
    for c in a.conds:
        o = out[c]
        if "real" in o:
            r = o["real"]
            print("%s 가: ok %d/%d cut %d empty %d tok %d tok/s(med) %s input %s eng %d alt_latin %d per-run %s accwords %s" % (
                c, r["ok"], r["requests"], r["cut_off"], r["empty"], r["output_tokens"], r["tok_per_s_median"], r["input_tokens"],
                r["english_words"], r["alt_latin"], r["per_run_answer_total"], r["answer"]["latin_acc_words"]))
        if "code" in o:
            print("%s 나: eng(prose) %d alt_latin %d accwords %s" % (c, o["code"]["english_words_prose"], o["code"]["alt_latin"],
                                                                  o["code"]["answer"]["latin_acc_words"]))
        if "wide3" in o:
            w = o["wide3"]
            print("%s 다 wide3: answers %d cut %d gloss %d inline %d eng %d alt_latin %d tokens %d accwords %s" % (
                c, w["answers"], w["cut_off"], w["han_gloss"], w["han_inline"], w["english_words"], w["alt_latin"], w["tokens"],
                w["answer"]["latin_acc_words"]))
        if "hanreq2" in o:
            h = o["hanreq2"]
            print("%s 다 hanreq %d/%d extra %d/%d failed %s" % (c, h["hanreq_ok"], h["hanreq_total"], h["extra_ok"], h["extra_total"],
                                                             [f["id"] for f in h["failed"]]))
        if "side" in o:
            print("%s 다 side %s" % (c, o["side"]))
        if "kocode" in o:
            k = o["kocode"]
            print("%s 다 kocode ok %s eng %d eng(prose) %d alt_latin %d mix %d" % (c, k["ok"], k["english_words"], k["english_words_prose"],
                                                                                 k["alt_latin"], k["mix"]["answer"]["total"]))
        if a.examples:
            for part in ("real", "code", "wide3"):
                for it in (o.get(part) or {}).get("mixed_items", []):
                    print("  [%s %s %s] %s" % (c, part, it.get("key") or it.get("id"), " | ".join(it["answer_examples"])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
