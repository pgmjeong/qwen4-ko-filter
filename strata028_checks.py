#!/usr/bin/env python3
"""Strata 0.2.28 서버의 logit_bias 처리를 확인한다 (HANDOFF-strata-0.2.28.md 3번).

    python strata028_checks.py --base http://127.0.0.1:8080 --out results/strata028-checks.json [--ids-file IDS.json]

- /v1/chat/completions 와 /v1/messages 각각에서 'Hello'(토큰 9419) 하나를 막아 답이 바뀌는지 (object, pairs 두 형식)
- 어휘 밖 ID 를 보내면 HTTP 400 인지
- --ids-file 을 주면 그 금지 목록 전체(수만 개)를 /v1/messages 에 실어 보내 받는지
- /health 와 /v1/models 의 내용
API 키는 환경변수 STRATA_API_KEY 로만 받는다. 표준 라이브러리만 쓴다.
"""
import argparse
import json
import os
import time
import urllib.error
import urllib.request

PROMPT = "Reply with one English greeting, one word only."


def call(base, path, body=None, key=""):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, headers=headers, method="POST" if body is not None else "GET")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=600) as f:
            return {"status": f.status, "json": json.loads(f.read()), "wall": round(time.time() - t0, 2)}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "error": e.read().decode("utf-8", "replace")[:400], "wall": round(time.time() - t0, 2)}


def chat_text(r):
    return r["json"]["choices"][0]["message"].get("content") if r.get("status") == 200 else None


def msg_text(r):
    return "".join(b.get("text", "") for b in r["json"].get("content", []) if b.get("type") == "text") if r.get("status") == 200 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ids-file")
    a = ap.parse_args()
    key = os.environ.get("STRATA_API_KEY", "")
    base = a.base.rstrip("/")
    out = {"health": call(base, "/health", key=key), "models": call(base, "/v1/models", key=key)}
    chat = {"model": "x", "max_tokens": 8, "temperature": 0, "reasoning_effort": "none", "messages": [{"role": "user", "content": PROMPT}]}
    msgs = {"model": "x", "max_tokens": 8, "temperature": 0, "thinking": {"type": "disabled"}, "messages": [{"role": "user", "content": PROMPT}]}
    cases = [
        ("chat_none", "/v1/chat/completions", chat, None, chat_text),
        ("chat_object", "/v1/chat/completions", chat, {"9419": -100}, chat_text),
        ("chat_pairs", "/v1/chat/completions", chat, [[9419, False]], chat_text),
        ("chat_out_of_vocab", "/v1/chat/completions", chat, {"999999": -100}, chat_text),
        ("messages_none", "/v1/messages", msgs, None, msg_text),
        ("messages_object", "/v1/messages", msgs, {"9419": -100}, msg_text),
        ("messages_pairs", "/v1/messages", msgs, [[9419, False]], msg_text),
        ("messages_out_of_vocab", "/v1/messages", msgs, {"999999": -100}, msg_text),
    ]
    if a.ids_file:
        with open(a.ids_file) as f:
            d = json.load(f)
        ids = d["ids"] if isinstance(d, dict) else d
        cases.append(("messages_full_ban_list", "/v1/messages", dict(msgs, max_tokens=60, messages=[{"role": "user", "content": "'도서관'을 한자로 써 줘. 한자만 답해."}]),
                      [[i, False] for i in ids], msg_text))
    for name, path, body, bias, fn in cases:
        b = dict(body)
        if bias is not None:
            b["logit_bias"] = bias
        r = call(base, path, b, key)
        out[name] = {"status": r["status"], "text": fn(r), "error": r.get("error"), "wall": r["wall"],
                     "bias_entries": len(bias) if bias is not None else 0}
        print("%-24s %s %r %s" % (name, r["status"], out[name]["text"], (r.get("error") or "")[:120]), flush=True)
    if a.ids_file:
        # 동시 요청: 금지 목록을 실은 요청 두 개를 한꺼번에 보낸다 (messages 하나, chat 하나)
        import threading
        conc = {}
        q = "'고맙습니다'를 한자 섞어서 써 줘."
        jobs = [("messages", "/v1/messages", dict(msgs, max_tokens=60, messages=[{"role": "user", "content": q}], logit_bias=[[i, False] for i in ids]), msg_text),
                ("chat", "/v1/chat/completions", dict(chat, max_tokens=60, messages=[{"role": "user", "content": q}], logit_bias={str(i): -100 for i in ids}), chat_text)]

        def run(name, path, body, fn):
            r = call(base, path, body, key)
            conc[name] = {"status": r["status"], "text": fn(r), "error": r.get("error"), "wall": r["wall"]}
        th = [threading.Thread(target=run, args=j) for j in jobs]
        t0 = time.time()
        for t in th:
            t.start()
        for t in th:
            t.join()
        out["concurrent_full_ban_list"] = {"total_wall": round(time.time() - t0, 2), **conc}
        print("concurrent", json.dumps(out["concurrent_full_ban_list"], ensure_ascii=False)[:300], flush=True)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
