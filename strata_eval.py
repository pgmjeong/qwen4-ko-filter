#!/usr/bin/env python3
"""한자 혼입 측정: 같은 질문을 서버(또는 프록시)에 보내 글자 체계별 글자 수, 생성 토큰 수, tok/s 를 기록한다.

    python strata_eval.py --base http://127.0.0.1:8080 --label fn-nofilter --out results/ [--api-key-env STRATA_API_KEY]
                          [--route messages|chat] [--extra '{"ko_output_policy":"on"}'] [--no-tools] [--max-tokens 4000]

표준 라이브러리만 쓴다. 결과는 UTF-8 JSON 파일(<out>/<label>.json)로 쓰고 요약 표를 출력한다.
API 키는 환경변수로만 받는다(명령줄·결과 파일에 남기지 않음).
"""
import argparse
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.request

QUESTIONS = [
    # HANDOFF-strata.md 6절의 질문 3개
    ("silhak", "조선 후기 실학 사상의 특징을 400자 정도로 설명해줘"),
    ("semicon", "반도체 8대 공정을 간단히 요약해줘"),
    ("analects", "논어의 핵심 사상을 한국어로 300자 정도로 설명해줘"),
    # 다른 문자(가나, 키릴 등)로 새는지 보려고 추가한 질문 3개
    ("edo", "일본 에도 시대의 문화를 한국어로 300자 정도로 설명해줘"),
    ("russia", "러시아 혁명의 원인을 한국어로 간단히 요약해줘"),
    ("samguk", "삼국지의 주요 인물 세 명을 한국어로 소개해줘"),
]
TOOL = {"name": "get_weather", "description": "도시의 현재 날씨를 조회한다.",
        "input_schema": {"type": "object", "properties": {"city": {"type": "string", "description": "도시 이름"}},
                         "required": ["city"]}}
HAN = re.compile("[⺀-⺙⺛-⻳⼀-⿕々〇〡-〩〸-〻"
                 "㐀-䶿一-鿿豈-舘並-龎\U00020000-\U0003347F]")


def scripts(text):
    """한글·라틴·그리스·기호가 아닌 글자를 유니코드 이름 첫 단어별로 센다. 한자는 'HAN' 으로 묶는다."""
    out = {}
    for ch in text:
        if ch < "Ͱ":
            continue
        if HAN.match(ch):
            k = "HAN"
        elif unicodedata.category(ch)[0] in "LM":
            k = unicodedata.name(ch, "?").split(" ")[0]
            if k in ("HANGUL", "GREEK", "LATIN", "VARIATION", "COMBINING", "ZERO"):   # VARIATION: 이모지 변형 선택자
                continue
        else:
            continue
        out[k] = out.get(k, 0) + 1
    return out


def merge(a, b):
    for k, v in b.items():
        a[k] = a.get(k, 0) + v
    return a


class Client:
    def __init__(self, base, key, route, extra, max_tokens):
        self.base, self.key, self.route, self.extra, self.max_tokens = base.rstrip("/"), key, route, extra, max_tokens

    def post(self, path, body, stream=False):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(self.base + path, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers=headers)
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=1800) as f:
                raw = f.read()
                hdr = {k.lower(): v for k, v in f.headers.items()}
                status = f.status
        except urllib.error.HTTPError as e:
            return {"status": e.code, "error": e.read().decode("utf-8", "replace")[:500], "wall": time.time() - t0, "headers": {}}
        wall = time.time() - t0
        marks = {k: v for k, v in hdr.items() if k in ("x-ko-filter", "x-strata-ko-policy")}
        if stream:
            return {"status": status, "raw": raw.decode("utf-8", "replace"), "wall": wall, "headers": marks}
        return {"status": status, "json": json.loads(raw), "wall": wall, "headers": marks}

    def ask(self, messages, tools=None, stream=False, system=None):
        """(답변, 생각, 도구 호출 목록, 생성 토큰 수, tok/s, 원 응답 정보)"""
        if self.route == "messages":
            body = {"model": "eval", "max_tokens": self.max_tokens, "messages": messages}
            if system:
                body["system"] = system
            if tools:
                body["tools"] = tools
            if stream:
                body["stream"] = True
            body.update(self.extra)
            r = self.post("/v1/messages", body, stream)
            if r["status"] != 200:
                return None, None, [], 0, 0.0, r
            if stream:
                text, think, n = "", "", 0
                for line in r["raw"].splitlines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        ev = json.loads(line[5:])
                    except ValueError:
                        continue
                    d = ev.get("delta") or {}
                    text += d.get("text", "") if d.get("type") == "text_delta" else ""
                    think += d.get("thinking", "") if d.get("type") == "thinking_delta" else ""
                    if ev.get("type") == "message_delta":
                        n = (ev.get("usage") or {}).get("output_tokens", n)
                return text, think, [], n, n / r["wall"] if r["wall"] else 0.0, {k: r[k] for k in ("status", "wall", "headers")}
            j = r["json"]
            text = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
            think = "".join(b.get("thinking", "") for b in j.get("content", []) if b.get("type") == "thinking")
            calls = [b for b in j.get("content", []) if b.get("type") == "tool_use"]
            n = (j.get("usage") or {}).get("output_tokens", 0)
            tps = (j.get("timings") or {}).get("predicted_per_second") or (n / r["wall"] if r["wall"] else 0.0)
            return text, think, calls, n, tps, {"status": 200, "wall": r["wall"], "headers": r["headers"], "stop_reason": j.get("stop_reason"),
                                                "timings": j.get("timings")}
        # OpenAI chat 경로 (텍스트 질문만)
        body = {"model": "eval", "max_tokens": self.max_tokens, "messages": ([{"role": "system", "content": system}] if system else []) + messages}
        body.update(self.extra)
        r = self.post("/v1/chat/completions", body)
        if r["status"] != 200:
            return None, None, [], 0, 0.0, r
        j = r["json"]
        m = j["choices"][0]["message"]
        n = (j.get("usage") or {}).get("completion_tokens", 0)
        tps = (j.get("timings") or {}).get("predicted_per_second") or (n / r["wall"] if r["wall"] else 0.0)
        return m.get("content") or "", m.get("reasoning_content") or "", m.get("tool_calls") or [], n, tps, {
            "status": 200, "wall": r["wall"], "headers": r["headers"], "finish_reason": j["choices"][0].get("finish_reason"),
            "timings": j.get("timings")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", default="results")
    ap.add_argument("--api-key-env", default="STRATA_API_KEY")
    ap.add_argument("--route", choices=["messages", "chat"], default="messages")
    ap.add_argument("--extra", default="{}", help="모든 요청 JSON 에 더할 필드")
    ap.add_argument("--max-tokens", type=int, default=4000)
    ap.add_argument("--no-tools", action="store_true", help="도구 호출·스트리밍 확인을 건너뜀")
    a = ap.parse_args()
    c = Client(a.base, os.environ.get(a.api_key_env, ""), a.route, json.loads(a.extra), a.max_tokens)
    rows, total, tok, secs = [], {}, 0, 0.0

    for qid, q in QUESTIONS:
        text, think, _, n, tps, info = c.ask([{"role": "user", "content": q}])
        if text is None:
            rows.append({"id": qid, "error": info})
            print("%-9s ERROR %s" % (qid, str(info)[:200]))
            continue
        sc = merge(scripts(text), scripts(think))
        merge(total, sc)
        tok += n
        secs += n / tps if tps else 0
        rows.append({"id": qid, "question": q, "answer": text, "thinking": think, "scripts": sc, "tokens": n, "tok_per_s": round(tps, 1),
                     "info": info})
        print("%-9s han=%-4d other=%-22s tokens=%-5d %.1f tok/s  answer %d자 / thinking %d자  %s"
              % (qid, sc.get("HAN", 0), {k: v for k, v in sc.items() if k != "HAN"}, n, tps, len(text), len(think), info.get("headers") or ""))

    checks = {}
    if not a.no_tools and a.route == "messages":
        # 1) 도구가 달린 요청에도 필터가 걸리는가: 도구를 주고 한자가 나올 수밖에 없는 답을 요구한다.
        text, think, calls, n, tps, info = c.ask([{"role": "user", "content": "'도서관'과 '학교'를 한자로 써줘. 한자만 한 줄로 답해."}], tools=[TOOL])
        checks["tools_present_han_request"] = {"answer": text, "thinking": think, "scripts": merge(scripts(text or ""), scripts(think or "")),
                                               "tokens": n, "info": info}
        # 2) 도구 호출 1회
        msgs = [{"role": "user", "content": "서울의 현재 날씨를 도구로 조회해서 알려줘."}]
        text, think, calls, n, tps, info = c.ask(msgs, tools=[TOOL])
        checks["tool_call"] = {"answer": text, "calls": calls, "scripts": merge(scripts(text or ""), scripts(think or "")), "info": info}
        # 3) 도구 결과(한자 포함)를 넣은 후속 턴
        if calls:
            msgs.append({"role": "assistant", "content": [{"type": "tool_use", "id": calls[0]["id"], "name": calls[0]["name"],
                                                           "input": calls[0]["input"]}]})
            msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": calls[0]["id"],
                                                      "content": "{\"city\": \"首尔\", \"天气\": \"晴朗\", \"温度\": \"3°C\", \"湿度\": \"41%\"}"}]})
            text, think, calls2, n, tps, info = c.ask(msgs, tools=[TOOL])
            checks["tool_result_turn"] = {"answer": text, "scripts": merge(scripts(text or ""), scripts(think or "")), "tokens": n, "info": info}
        # 4) 스트리밍
        text, think, _, n, tps, info = c.ask([{"role": "user", "content": QUESTIONS[2][1]}], stream=True)
        checks["streaming"] = {"answer": text, "scripts": merge(scripts(text or ""), scripts(think or "")), "tokens": n, "info": info,
                               "thinking_chars": len(think or "")}
        for k, v in checks.items():
            print("[%s] scripts=%s %s | %s" % (k, v.get("scripts"), "calls=%s" % json.dumps(v["calls"], ensure_ascii=False) if "calls" in v else "",
                                               (v.get("answer") or "")[:90].replace("\n", " ")))

    summary = {"label": a.label, "route": a.route, "extra": json.loads(a.extra), "han": total.get("HAN", 0),
               "other_scripts": {k: v for k, v in total.items() if k != "HAN"}, "tokens": tok,
               "tok_per_s": round(tok / secs, 1) if secs else 0}
    print("TOTAL %s" % json.dumps(summary, ensure_ascii=False))
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, a.label + ".json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "questions": rows, "checks": checks}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
