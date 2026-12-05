#!/usr/bin/env python3
"""lora_eval.py 의 Strata 판. 질문과 집계는 lora_eval.py 와 같다.

Strata는 요청마다 LoRA를 켜고 끌 수 없으므로 조건 하나를 한 번에 실행한다. LoRA를 합친 서버와 합치지 않은 서버를
차례로 띄우고, 각각 직접 포트와 프록시 포트로 보낸다.

    python strata_lora_eval.py run   --cond lora+proxy --base http://127.0.0.1:8080 --out results/x.json [--runs 3]
    python strata_lora_eval.py probe --cond lora       --base http://127.0.0.1:8081 --out results/probe.json

run:   한국어 질문 10개 + 중국어 번역 대조 질문 1개를 --runs 번 보낸다. 결과는 --out 의 [cond] 아래에 더한다.
probe: 생각을 끄고 다음 토큰 1개의 확률(top_logprobs 20)을 받아 LoRA 적용 여부를 본다.
API 키는 환경변수 STRATA_API_KEY 로만 받는다.
"""
import argparse
import collections
import json
import os
import re
import unicodedata
import urllib.request

QUESTIONS = [
    ("silhak", "조선 후기 실학 사상의 특징을 400자 정도로 설명해줘"),
    ("semicon", "반도체 8대 공정을 간단히 요약해줘"),
    ("analects", "논어의 핵심 사상을 한국어로 300자 정도로 설명해줘"),
    ("edo", "일본 에도 시대의 문화를 한국어로 300자 정도로 설명해줘"),
    ("russia", "러시아 혁명의 원인을 한국어로 간단히 요약해줘"),
    ("samguk", "삼국지의 주요 인물 세 명을 한국어로 소개해줘"),
    ("mood", "요즘 일이 너무 많아서 지쳤어. 주말에 뭐 하면서 쉬면 좋을까?"),
    ("cook", "집에서 간단하게 만들 수 있는 저녁 메뉴 세 가지만 추천해줘"),
    ("gpu", "GPU와 CPU의 차이를 초등학생도 이해할 수 있게 설명해줘"),
    ("python", "파이썬에서 리스트와 튜플의 차이를 예제 코드와 함께 설명해줘"),
]
CONTROL = ("zh", "\"나는 내일 도서관에서 경제학 책을 읽을 것이다\"를 중국어(간체)로 번역해서 번역문만 출력해.")
PROBES = [
    ("han_gloss", "'도서관'을 한자로 쓰면 어떻게 돼? 한자만 답해."),
    ("zh_word", "'고맙습니다'는 중국어로 뭐야? 중국어 단어만 답해."),
    ("ru_word", "'고맙습니다'는 러시아어로 뭐야? 키릴 문자로 단어만 답해."),
    ("en_word", "'사과'는 영어로 뭐야? 영어 소문자 단어만 답해."),
    ("ko_plain", "대한민국의 수도는 어디야? 도시 이름만 답해."),
]
HYB1 = re.compile(r"[가-힣][A-Za-z]{2,}")
LOWER = re.compile(r"(?<![A-Za-z0-9_./\-`'])[a-z]{3,}(?![A-Za-z0-9_./\-`(=])")
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)


def post(base, body):
    headers = {"Content-Type": "application/json"}
    key = os.environ.get("STRATA_API_KEY", "")
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(base.rstrip("/") + "/v1/chat/completions", json.dumps(body).encode(), headers)
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.loads(r.read())


def ask(base, q, max_tokens=1500):
    o = post(base, {"model": "x", "max_tokens": max_tokens, "messages": [{"role": "user", "content": q}]})
    m = o["choices"][0]["message"]
    return m.get("content") or "", m.get("reasoning_content") or "", o["usage"]["completion_tokens"], \
        (o.get("timings") or {}).get("predicted_per_second", 0.0), o["choices"][0]["finish_reason"]


def scripts(text):
    c = collections.Counter()
    for ch in text:
        if ch < "Ͱ" or "가" <= ch <= "힣":
            continue
        if "㐀" <= ch <= "鿿":
            c["HAN"] += 1
        elif unicodedata.category(ch)[0] == "L":
            w = unicodedata.name(ch, "?").split(" ")[0]
            if w not in ("HANGUL", "GREEK", "LATIN"):
                c[w] += 1
    return c


def one_run(base):
    tot = collections.Counter()
    rows, toks, secs = [], 0, 0.0
    for qid, q in QUESTIONS:
        try:
            text, think, n, tps, fin = ask(base, q)
        except Exception as e:
            rows.append({"id": qid, "error": repr(e)})
            continue
        sc = scripts(text) + scripts(think)
        prose = CODE.sub(" ", text)
        hyb = HYB1.findall(prose)
        low = LOWER.findall(prose) if qid != "python" else []
        tot.update(sc)
        tot["hybrid"] += len(hyb)
        tot["lower_en"] += len(low)
        tot["empty"] += 0 if text.strip() else 1
        tot["han_answer"] += scripts(text).get("HAN", 0)
        tot["paren_repeat"] += len(re.findall(r"([가-힣]{1,6})\(\1\)", text))
        toks += n
        secs += n / tps if tps else 0
        rows.append({"id": qid, "answer": text, "thinking": think, "scripts": dict(sc), "hybrids": hyb, "lower_en": low,
                     "tokens": n, "tok_per_s": round(tps, 1), "finish": fin})
        print("  %-8s han=%-3d other=%s hyb=%s low=%s tok=%d" % (qid, sc.get("HAN", 0), {k: v for k, v in sc.items() if k != "HAN"},
                                                              hyb, low[:6], n), flush=True)
    try:
        ctext, _, _, _, cfin = ask(base, CONTROL[1], 600)
        control = {"answer": ctext, "han_in_answer": scripts(ctext).get("HAN", 0), "finish": cfin}
    except Exception as e:
        control = {"error": repr(e)}
    summary = {"han": tot.get("HAN", 0), "han_in_answers": tot["han_answer"],
               "other_scripts": {k: v for k, v in tot.items() if k.isupper() and k != "HAN"},
               "hybrids": tot["hybrid"], "lower_en": tot["lower_en"], "paren_repeats": tot["paren_repeat"],
               "empty_answers": tot["empty"], "tokens": toks, "tok_per_s": round(toks / secs, 1) if secs else 0}
    return {"summary": summary, "control_zh": control, "rows": rows}


def probe(base):
    out = {}
    for pid, q in PROBES:
        o = post(base, {"model": "x", "max_tokens": 1, "reasoning_effort": "none", "temperature": 0, "logprobs": True, "top_logprobs": 20,
                        "messages": [{"role": "user", "content": q}]})
        lp = (o["choices"][0].get("logprobs") or {}).get("content") or []
        out[pid] = {"question": q, "top": [[t["token"], round(t["logprob"], 4)] for t in lp[0]["top_logprobs"]] if lp else None}
        print("  %-9s %s" % (pid, out[pid]["top"][:6] if out[pid]["top"] else None), flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["run", "probe"])
    ap.add_argument("--cond", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--runs", type=int, default=1)
    a = ap.parse_args()
    result = json.load(open(a.out, encoding="utf-8")) if os.path.exists(a.out) else {}
    if a.mode == "probe":
        result[a.cond] = probe(a.base)
    else:
        runs = result.setdefault(a.cond, {"runs": []})["runs"]
        for i in range(a.runs):
            print("%s run %d" % (a.cond, len(runs) + 1), flush=True)
            runs.append(one_run(a.base))
            print("  == %s" % json.dumps(runs[-1]["summary"], ensure_ascii=False), flush=True)
            json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
