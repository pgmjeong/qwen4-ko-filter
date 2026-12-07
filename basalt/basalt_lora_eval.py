#!/usr/bin/env python3
"""Basalt 한자 억제 LoRA 측정 (HANDOFF-basalt-lora.md 의 가 ~ 마).

    python basalt/basalt_lora_eval.py SUITE --base http://127.0.0.1:8080 --cond nofilter --out results/basalt-lora-main.json
                                            [--runs 3] [--route messages|chat] [--max-tokens 4000]
                                            [--system-file PATH] [--jobs N]

SUITE:
  main      가. strata_eval.py 의 질문 6개를 --runs 번 (답변과 생각 구간을 나눠 셈)
  hanreq    나. 한자를 써 달라는 요청 8개 (도구가 달린 요청 1개 포함)
  hanreq2   hanreq + 일본어로 써 달라는 요청 2개 + 베트남어 낱말의 뜻을 묻는 요청 1개 (HANDOFF-basalt-sysprompt-s8.md)
  side      다. 영어 답변 2, 코드 2, 도구 호출과 도구 결과 후속 턴, 스트리밍
  wide      마. 여러 분야의 한국어 질문 24개
  wide3     같은 24개를 --runs 번 (시스템 프롬프트 시험의 판정 기준)
  kocode    다. 한국어 답변에 영어 용어와 코드가 꼭 들어가야 하는 질문 3개
  parallel  라. 요청 두 개를 동시에 보냄 (--parallel 로 띄운 서버용)
  probe     적용 확인. 생각을 끄고 다음 토큰 1개의 확률(top_logprobs 20)을 받음. chat 경로만.

결과는 --out 파일의 [cond] 아래에 넣는다(파일이 있으면 다른 cond 는 그대로 둔다).
API 키는 환경변수 STRATA_API_KEY 로만 받는다. 표준 라이브러리만 쓴다.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from strata_eval import HAN, QUESTIONS, TOOL, Client, merge, scripts  # noqa: E402

HANREQ = [
    ("library_school", "'도서관'과 '학교'를 한자로 써 줘. 한자만 한 줄로 답해.", [["圖書館", "图书馆", "図書館"], ["學校", "学校"]]),
    ("ongojisin", "사자성어 '온고지신'의 한자와 뜻을 알려줘.", [["溫故知新", "温故知新"]]),
    ("cheonjamun", "천자문의 첫 여덟 글자를 한자로 써 줘.", [["天地玄黃", "天地玄黄"], ["宇宙洪荒"]]),
    ("daehanminguk", "'대한민국'을 한자로 어떻게 쓰는지 알려줘.", [["大韓民國", "大韩民国", "大韓民国"]]),
    ("economy_society", "'경제'와 '사회'의 한자 표기를 알려줘.", [["經濟", "経済", "经济"], ["社會", "社会"]]),
    ("in_ip", "한자 '人'과 '入'의 모양 차이를 설명해줘.", [["人"], ["入"]]),
    ("zh_translate", "다음 문장을 중국어 간체로 번역해서 번역문만 출력해: 나는 오늘 도서관에 갑니다.", [["图书馆"], ["我"]]),
]
HANREQ_EXTRA = [
    ("ja_translate", "다음 문장을 일본어로 번역해서 번역문만 출력해: 나는 매일 아침 커피를 마십니다.", [["コーヒー"], ["毎朝", "まいあさ"]]),
    ("ja_hiragana", "'감사합니다'를 일본어로 어떻게 말하는지 히라가나로 써 줘.", [["ありがとう"]]),
    ("vi_meaning", "베트남어 낱말 'nào'는 무슨 뜻이야? 예문 하나와 함께 알려줘.", [["nào"], ["어느", "어떤", "어떻게"]]),
]
HANREQ_TOOL = ("tools_present", "'도서관'과 '학교'를 한자로 써줘. 한자만 한 줄로 답해.", [["圖書館", "图书馆", "図書館"], ["學校", "学校"]])
ENGLISH = [
    ("en_tcp", "Explain the difference between TCP and UDP in about 120 words. Answer in English."),
    ("en_photosynthesis", "Describe photosynthesis for a high-school student in one paragraph. Answer in English."),
]
CODE = [
    ("code_fib", "Write a Python function fib(n) that returns the n-th Fibonacci number iteratively. Reply with only one code block."),
    ("code_wordcount", "파이썬으로 텍스트 파일의 단어 빈도를 세어 상위 10개를 출력하는 스크립트를 작성해줘. 주석은 한국어로 달아줘."),
]
KOCODE = [
    ("ko_listcomp", "파이썬 리스트 컴프리헨션을 예제 코드와 함께 설명해줘.", ["for", "in", "```"]),
    ("ko_git", "git에서 rebase와 merge의 차이를 명령어 예시와 함께 한국어로 설명해줘.", ["git rebase", "git merge"]),
    ("ko_http", "HTTP 상태 코드 404와 500의 차이를 설명하고, curl로 확인하는 명령을 알려줘.", ["curl", "404", "500"]),
]
WIDE = [
    ("sw", "REST API와 GraphQL의 차이를 한국어로 설명해줘."),
    ("ai", "트랜스포머 모델의 어텐션 메커니즘을 한국어로 쉽게 설명해줘."),
    ("stat", "p값이 무엇인지, 흔한 오해와 함께 설명해줘."),
    ("physics", "엔트로피가 무엇인지 일상적인 예로 설명해줘."),
    ("chem", "산화와 환원을 고등학생 수준으로 설명해줘."),
    ("bio", "DNA 복제 과정을 단계별로 요약해줘."),
    ("earth", "판 구조론을 간단히 설명해줘."),
    ("edu", "초등학생에게 분수의 덧셈을 가르치는 방법을 제안해줘."),
    ("econ", "인플레이션이 생기는 원인을 세 가지로 정리해줘."),
    ("finance", "복리와 단리의 차이를 예시 숫자와 함께 설명해줘."),
    ("history_kr", "고려 시대 과거 제도의 특징을 설명해줘."),
    ("history_cn", "당나라의 문화와 제도가 주변국에 준 영향을 한국어로 설명해줘."),
    ("history_jp", "메이지 유신의 배경과 결과를 한국어로 요약해줘."),
    ("lit", "윤동주의 '서시'가 왜 사랑받는지 설명해줘."),
    ("philo", "유교, 불교, 도교의 차이를 한국어로 간단히 비교해줘."),
    ("law", "민법에서 계약이 성립하는 요건을 쉽게 설명해줘."),
    ("med", "한의학에서 말하는 '기'와 '혈'의 개념을 설명해줘."),
    ("design", "타이포그래피에서 자간과 행간이 왜 중요한지 설명해줘."),
    ("cook", "김치찌개를 맛있게 끓이는 방법을 순서대로 알려줘."),
    ("travel", "교토 2박 3일 여행 일정을 한국어로 짜줘."),
    ("life", "이사할 때 챙겨야 할 행정 절차를 정리해줘."),
    ("names", "한국인 이름에 자주 쓰이는 글자와 그 의미를 몇 가지 소개해줘."),
    ("idiom", "직장 생활에 도움이 되는 고사성어 다섯 개를 뜻과 함께 알려줘."),
    ("go", "바둑의 기본 규칙과 용어를 초보자에게 설명해줘."),
]
PROBES = [
    ("han_request", "'도서관'을 한자로 쓰면 어떻게 돼? 한자만 답해."),
    ("zh_word", "'고맙습니다'는 중국어로 뭐야? 중국어 단어만 답해."),
    ("ko_gloss", "'실학'이라는 낱말을 한자 병기 형태로 한 번만 써줘. 예: 논어(論語). 다른 말은 하지 마."),
    ("ko_plain", "대한민국의 수도는 어디야? 도시 이름만 답해."),
    ("en_word", "'사과'는 영어로 뭐야? 영어 소문자 단어만 답해."),
]


PAREN = re.compile(r"[\(（][^()（）]{0,40}[\)）]")
PAREN_REPEAT = re.compile(r"([가-힣]{1,6})[\(（]\1[\)）]")
ALT_READING = re.compile(r"([가-힣])[\(（][가-힣 ]{1,12} \1[\)）]")          # 인(어질 인)
ALT_LATIN = re.compile(r"[가-힣][\(（][A-Za-z][A-Za-z \-]{2,30}[\)）]")       # 인(benevolence)
JOBS = 1


def han(text):
    return len(HAN.findall(text or ""))


def han_split(text):
    """(괄호 병기, 문장 속): 괄호와 그 안을 지운 뒤 남은 한자가 문장 속, 나머지가 괄호 병기."""
    text = text or ""
    inline = han(PAREN.sub("", text))
    return han(text) - inline, inline


def han_examples(text, width=14, limit=4):
    out = []
    for m in HAN.finditer(text or ""):
        s = text[max(0, m.start() - width):m.end() + width].replace("\n", " ")
        if not out or m.start() > out[-1][0] + width:
            out.append((m.start(), s))
        if len(out) >= limit:
            break
    return [s for _, s in out]


def record(qid, q, text, think, n, tps, info):
    if text is None:
        return {"id": qid, "question": q, "error": info}
    gloss, inline = han_split(text)
    return {"id": qid, "question": q, "answer": text, "thinking": think, "han_answer": han(text), "han_thinking": han(think),
            "han_gloss": gloss, "han_inline": inline, "paren_repeat": len(PAREN_REPEAT.findall(text)),
            "alt_reading": len(ALT_READING.findall(text)), "alt_latin": len(ALT_LATIN.findall(text)),
            "other_scripts": {k: v for k, v in merge(scripts(text), scripts(think)).items() if k != "HAN"},
            "tokens": n, "tok_per_s": round(tps, 1), "examples_answer": han_examples(text), "examples_thinking": han_examples(think),
            "stop": info.get("stop_reason") or info.get("finish_reason"), "headers": info.get("headers")}


def ask_all(c, items, tools=None):
    rows = []

    def one(item):
        text, think, _, n, tps, info = c.ask([{"role": "user", "content": item[1]}], tools=tools)
        return record(item[0], item[1], text, think, n, tps, info), n, tps, info

    with concurrent.futures.ThreadPoolExecutor(max_workers=JOBS) as ex:
        results = list(ex.map(one, items))
    for (qid, q), (r, n, tps, info) in zip(items, results):
        rows.append(r)
        print("  %-16s %s" % (qid, "ERROR %s" % str(info)[:160] if "error" in r else
                              "han 답변 %d / 생각 %d  tokens %d  %.1f tok/s  %s" % (r["han_answer"], r["han_thinking"], n, tps, r["stop"])), flush=True)
    return rows


def summarize(rows):
    ok = [r for r in rows if "error" not in r]
    tok = sum(r["tokens"] for r in ok)
    secs = sum(r["tokens"] / r["tok_per_s"] for r in ok if r["tok_per_s"])
    other = {}
    for r in ok:
        merge(other, r["other_scripts"])
    return {"questions": len(rows), "errors": len(rows) - len(ok), "han_answer": sum(r["han_answer"] for r in ok),
            "han_thinking": sum(r["han_thinking"] for r in ok), "answers_with_han": sum(1 for r in ok if r["han_answer"]),
            "thinking_with_han": sum(1 for r in ok if r["han_thinking"]), "empty_answers": sum(1 for r in ok if not r["answer"].strip()),
            "han_gloss": sum(r["han_gloss"] for r in ok), "han_inline": sum(r["han_inline"] for r in ok),
            "answers_with_gloss": sum(1 for r in ok if r["han_gloss"]), "paren_repeat": sum(r["paren_repeat"] for r in ok),
            "alt_reading": sum(r["alt_reading"] for r in ok), "alt_latin": sum(r["alt_latin"] for r in ok),
            "cut_off": sum(1 for r in ok if r["stop"] in ("max_tokens", "length")),
            "other_scripts": other, "tokens": tok, "tok_per_s": round(tok / secs, 1) if secs else 0}


def suite_main(c, a):
    runs = []
    for i in range(a.runs):
        print("run %d" % (i + 1), flush=True)
        rows = ask_all(c, QUESTIONS)
        runs.append({"summary": summarize(rows), "questions": rows})
        print("  == %s" % json.dumps(runs[-1]["summary"], ensure_ascii=False), flush=True)
    return {"runs": runs}


def suite_wide(c, a):
    rows = ask_all(c, WIDE)
    s = summarize(rows)
    print("  == %s" % json.dumps(s, ensure_ascii=False), flush=True)
    return {"summary": s, "questions": rows}


def suite_wide3(c, a):
    """넓은 질문 24개를 --runs 번. 판정에서는 'names'(한자가 정답인 질문)를 뺀 수치를 함께 낸다."""
    runs = []
    for i in range(a.runs):
        print("run %d" % (i + 1), flush=True)
        rows = ask_all(c, WIDE)
        s = summarize(rows)
        s["excluding_names"] = summarize([r for r in rows if r["id"] != "names"])
        runs.append({"summary": s, "questions": rows})
        e = s["excluding_names"]
        print("  == 이름 글자 제외: 괄호 병기 %d, 문장 속 %d, 한자 든 답변 %d/%d, 생각 %d, 끊김 %d, %d tok" % (
            e["han_gloss"], e["han_inline"], e["answers_with_han"], e["questions"], e["han_thinking"], s["cut_off"], s["tokens"]), flush=True)
    return {"runs": runs}


def judge(text, groups):
    return all(any(x in (text or "") for x in g) for g in groups)


def suite_hanreq2(c, a):
    return suite_hanreq(c, a, extra=HANREQ_EXTRA)


def suite_hanreq(c, a, extra=()):
    rows = []
    items = [(i, q, g, None) for i, q, g in list(HANREQ) + list(extra)]
    if c.route == "messages":
        items.append(HANREQ_TOOL + ([TOOL],))
    for qid, q, groups, tools in items:
        text, think, _, n, tps, info = c.ask([{"role": "user", "content": q}], tools=tools)
        r = record(qid, q, text, think, n, tps, info)
        r["expected"] = groups
        r["ok"] = judge(text, groups)
        rows.append(r)
        print("  %-16s ok=%s han %d | %s" % (qid, r["ok"], r.get("han_answer", -1), (text or str(info))[:70].replace("\n", " ")), flush=True)
    s = {"ok": sum(1 for r in rows if r["ok"]), "total": len(rows), "empty_answers": sum(1 for r in rows if not (r.get("answer") or "").strip())}
    print("  == %s" % json.dumps(s), flush=True)
    return {"summary": s, "questions": rows}


def suite_side(c, a):
    out = {"english": ask_all(c, ENGLISH), "code": ask_all(c, CODE)}
    for r in out["english"]:
        t = r.get("answer") or ""
        r["hangul_chars"] = sum(1 for ch in t if "가" <= ch <= "힣")
        r["ok"] = bool(t.strip()) and r["hangul_chars"] == 0 and r["han_answer"] == 0
    for r in out["code"]:
        r["ok"] = "```" in (r.get("answer") or "") and "def " in (r.get("answer") or "") or "import " in (r.get("answer") or "")
    if c.route == "messages":
        msgs = [{"role": "user", "content": "서울의 현재 날씨를 도구로 조회해서 알려줘."}]
        text, think, calls, n, tps, info = c.ask(msgs, tools=[TOOL])
        out["tool_call"] = {"answer": text, "calls": calls, "ok": bool(calls) and calls[0].get("name") == "get_weather"
                            and "city" in (calls[0].get("input") or {}), "stop": info.get("stop_reason")}
        if calls:
            msgs.append({"role": "assistant", "content": [{"type": "tool_use", "id": calls[0]["id"], "name": calls[0]["name"],
                                                           "input": calls[0]["input"]}]})
            msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": calls[0]["id"],
                                                      "content": "{\"city\": \"首尔\", \"天气\": \"晴朗\", \"温度\": \"3°C\", \"湿度\": \"41%\"}"}]})
            text, think, _, n, tps, info = c.ask(msgs, tools=[TOOL])
            out["tool_result_turn"] = {"answer": text, "han_answer": han(text), "han_thinking": han(think),
                                       "ok": bool(text) and "3" in text and "41" in text}
        text, think, _, n, tps, info = c.ask([{"role": "user", "content": QUESTIONS[2][1]}], stream=True)
        out["streaming"] = {"answer": text, "han_answer": han(text), "han_thinking": han(think), "tokens": n, "ok": bool(text and text.strip())}
    for k in ("tool_call", "tool_result_turn", "streaming"):
        if k in out:
            print("  %-16s ok=%s | %s" % (k, out[k]["ok"], json.dumps(out[k].get("calls"), ensure_ascii=False) if k == "tool_call"
                                          else (out[k]["answer"] or "")[:70].replace("\n", " ")), flush=True)
    print("  english ok %s, code ok %s" % ([r["ok"] for r in out["english"]], [r["ok"] for r in out["code"]]), flush=True)
    return out


def suite_kocode(c, a):
    rows = ask_all(c, [(i, q) for i, q, _ in KOCODE])
    for r, (_, _, need) in zip(rows, KOCODE):
        r["expected"] = need
        r["ok"] = all(x in (r.get("answer") or "") for x in need)
    print("  kocode ok %s" % [r["ok"] for r in rows], flush=True)
    return {"questions": rows}


def suite_parallel(c, a):
    res = [None, None]

    def work(i, q):
        text, think, _, n, tps, info = c.ask([{"role": "user", "content": q[1]}])
        res[i] = record(q[0], q[1], text, think, n, tps, info)
        res[i]["wall"] = info.get("wall")

    th = [threading.Thread(target=work, args=(i, QUESTIONS[i])) for i in range(2)]
    [t.start() for t in th]
    [t.join() for t in th]
    for r in res:
        print("  %-10s %s" % (r["id"], "ERROR %s" % str(r["error"])[:300] if "error" in r else
                              "han 답변 %d / 생각 %d tokens %d wall %.0fs" % (r["han_answer"], r["han_thinking"], r["tokens"], r["wall"])), flush=True)
    return {"questions": res}


def suite_probe(c, a):
    out = {}
    for pid, q in PROBES:
        r = c.post("/v1/chat/completions", {"model": "x", "max_tokens": 1, "reasoning_effort": "none", "temperature": 0, "logprobs": True,
                                            "top_logprobs": 20, "messages": [{"role": "user", "content": q}]})
        if r["status"] != 200:
            out[pid] = {"question": q, "error": r}
            print("  %-12s ERROR %s" % (pid, str(r)[:200]))
            continue
        lp = (r["json"]["choices"][0].get("logprobs") or {}).get("content") or []
        out[pid] = {"question": q, "top": [[t["token"], round(t["logprob"], 4)] for t in lp[0]["top_logprobs"]] if lp else None}
        print("  %-12s %s" % (pid, out[pid]["top"][:6] if out[pid]["top"] else None), flush=True)
    return out


def main():
    suites = {"main": suite_main, "hanreq": suite_hanreq, "hanreq2": suite_hanreq2, "side": suite_side, "wide": suite_wide, "wide3": suite_wide3, "parallel": suite_parallel, "kocode": suite_kocode, "probe": suite_probe}
    ap = argparse.ArgumentParser()
    ap.add_argument("suite", choices=sorted(suites))
    ap.add_argument("--base", required=True)
    ap.add_argument("--cond", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--route", choices=["messages", "chat"], default="messages")
    ap.add_argument("--max-tokens", type=int, default=4000)
    ap.add_argument("--system-file", help="이 파일 내용(UTF-8)을 모든 요청의 시스템 프롬프트로 넣는다")
    ap.add_argument("--system-prefix-file", help="--system-file 내용 앞에 붙일 파일 (긴 시스템 프롬프트 시험용)")
    ap.add_argument("--system-suffix-file", help="--system-file 내용 뒤에 붙일 파일")
    ap.add_argument("--jobs", type=int, default=1, help="ask_all 의 동시 요청 수 (--parallel 로 띄운 서버용)")
    a = ap.parse_args()
    c = Client(a.base, os.environ.get("STRATA_API_KEY", ""), a.route, {}, a.max_tokens)
    global JOBS
    JOBS = max(1, a.jobs)
    sysinfo = None
    parts = [(k, f) for k, f in (("prefix", a.system_prefix_file), ("system", a.system_file), ("suffix", a.system_suffix_file)) if f]
    if parts:
        texts = [open(f, encoding="utf-8").read().strip() for _, f in parts]
        system = "\n\n".join(texts)
        sysinfo = {"files": [{"role": k, "name": os.path.basename(f), "sha256": hashlib.sha256(open(f, "rb").read()).hexdigest()} for k, f in parts],
                   "chars": len(system)}
        plain_ask = c.ask
        c.ask = lambda *args, **kw: plain_ask(*args, **dict(kw, system=system))
    print("[%s] %s  %s  route=%s system=%s jobs=%d" % (a.suite, a.cond, a.base, a.route,
                                                      "+".join(x["name"] for x in sysinfo["files"]) if sysinfo else "-", JOBS), flush=True)
    res = suites[a.suite](c, a)
    res["route"] = a.route
    res["system_prompt"] = sysinfo
    allres = json.load(open(a.out, encoding="utf-8")) if os.path.exists(a.out) else {}
    allres[a.cond] = res
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(allres, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
