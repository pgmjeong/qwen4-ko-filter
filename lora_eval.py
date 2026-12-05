"""LoRA / 프록시 비교: 같은 질문을 네 조건으로 보내 글자 체계별 수와 영어 혼입을 센다."""
import collections
import json
import re
import sys
import time
import unicodedata
import urllib.request

OUT = sys.argv[1]
DIRECT, PROXY = "http://127.0.0.1:18081", "http://127.0.0.1:18080"
CONDS = [("none", DIRECT, 0.0), ("proxy", PROXY, 0.0), ("lora", DIRECT, 1.0), ("lora+proxy", PROXY, 1.0)]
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
HYB1 = re.compile(r"[가-힣][A-Za-z]{2,}")           # 한글 바로 뒤에 붙은 로마자: 거울처럼flat
LOWER = re.compile(r"(?<![A-Za-z0-9_./\-`'])[a-z]{3,}(?![A-Za-z0-9_./\-`(=])")
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)


def ask(base, scale, q, max_tokens=1500):
    body = {"model": "x", "max_tokens": max_tokens, "messages": [{"role": "user", "content": q}],
            "lora": [{"id": 0, "scale": scale}]}
    req = urllib.request.Request(base + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        o = json.loads(r.read())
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


result = {}
log = open(OUT + ".log", "w", encoding="utf-8")
for name, base, scale in CONDS:
    tot = collections.Counter()
    rows, toks, secs = [], 0, 0.0
    for qid, q in QUESTIONS:
        try:
            text, think, n, tps, fin = ask(base, scale, q)
        except Exception as e:
            rows.append({"id": qid, "error": repr(e)})
            log.write("%s %s ERROR %r\n" % (name, qid, e)); log.flush()
            continue
        sc = scripts(text) + scripts(think)
        prose = CODE.sub(" ", text)
        hyb = HYB1.findall(prose)
        low = LOWER.findall(prose) if qid != "python" else []
        tot.update(sc)
        tot["hybrid"] += len(hyb)
        tot["lower_en"] += len(low)
        tot["empty"] += 0 if text.strip() else 1
        toks += n
        secs += n / tps if tps else 0
        rows.append({"id": qid, "answer": text, "thinking": think, "scripts": dict(sc), "hybrids": hyb, "lower_en": low,
                     "tokens": n, "tok_per_s": round(tps, 1), "finish": fin})
        log.write("%s %s han=%d other=%s hyb=%s low=%s tok=%d\n" % (name, qid, sc.get("HAN", 0),
                  {k: v for k, v in sc.items() if k != "HAN"}, hyb, low[:8], n)); log.flush()
    try:
        ctext, cthink, _, _, cfin = ask(base, scale, CONTROL[1], 600)
        control = {"answer": ctext, "han_in_answer": scripts(ctext).get("HAN", 0), "finish": cfin}
    except Exception as e:
        control = {"error": repr(e)}
    result[name] = {"summary": {"han": tot.get("HAN", 0),
                                "other_scripts": {k: v for k, v in tot.items() if k.isupper() and k != "HAN"},
                                "hybrids": tot["hybrid"], "lower_en": tot["lower_en"], "empty_answers": tot["empty"],
                                "tokens": toks, "tok_per_s": round(toks / secs, 1) if secs else 0},
                    "control_zh": control, "rows": rows}
    log.write("== %s %s\n" % (name, json.dumps(result[name]["summary"], ensure_ascii=False))); log.flush()
    json.dump(result, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
log.write("DONE\n")
