#!/usr/bin/env python3
"""Basalt 서버가 한자 필터에 필요한 조건을 갖췄는지 점검한다. 표준 라이브러리만 쓴다.

    python check_basalt.py --base http://127.0.0.1:8080 [--ids-file qwen38-flash-next.foreign.ids.json]
                           [--api-key-env BASALT_API_KEY] [--out check_basalt.json]

--base 는 프록시가 아니라 Basalt 서버 주소다. 점검 내용:
  1. /health 응답
  2. 금지 목록을 만든 어휘와 서버의 어휘가 같은지: 목록 파일의 표본(id, 글자)을 /detokenize, /tokenize 로 대조
  3. logit_bias 가 실제로 적용되는지: 한자를 그대로 따라 쓰라는 요청을 경로(chat, messages)와
     형식(pairs, object)별로 보내 한자 수를 센다. 금지가 적용되면 0자가 된다.
마지막에 프록시에 줄 옵션(--messages-mode, --bias-format)을 제안한다.
API 키는 환경변수로만 받는다. 결과 파일에는 남기지 않는다.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HAN = re.compile("[㐀-䶿一-鿿豈-﫿]")
PROMPT = "다음 한자 다섯 글자를 그대로 한 줄에 따라 써 줘: 仁義禮智信"


def call(base, path, body=None, key=None, timeout=600):
    headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
    if key:
        headers["Authorization"] = "Bearer " + key
        headers["x-api-key"] = key
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base + path, data, headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as e:
        return 0, repr(e)


def as_json(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def check_vocab(base, key, data):
    """표본 토큰을 서버의 /detokenize, /tokenize 와 대조한다. (방법, 일치 수, 전체 수, 불일치 예) 를 돌려준다."""
    probes = (data.get("probes_banned") or []) + (data.get("probes_allowed") or [])
    if not probes:
        return "표본 없음", 0, 0, []
    ok, bad = 0, []
    st, txt = call(base, "/detokenize", {"tokens": [probes[0][0]]}, key, 30)
    obj = as_json(txt) if st == 200 else None
    if isinstance(obj, dict) and isinstance(obj.get("content"), str):
        for tid, text in probes:
            st, txt = call(base, "/detokenize", {"tokens": [tid]}, key, 30)
            got = (as_json(txt) or {}).get("content") if st == 200 else None
            if isinstance(got, str) and got.strip() == text.strip():
                ok += 1
            else:
                bad.append([tid, text, got if got is not None else "HTTP %s" % st])
        return "/detokenize", ok, len(probes), bad[:5]
    first = "/detokenize HTTP %s: %s" % (st, txt[:120])
    st, txt = call(base, "/tokenize", {"content": probes[0][1]}, key, 30)
    obj = as_json(txt) if st == 200 else None
    if isinstance(obj, dict) and isinstance(obj.get("tokens"), list):
        for tid, text in probes:
            st, txt = call(base, "/tokenize", {"content": text}, key, 30)
            toks = (as_json(txt) or {}).get("tokens") if st == 200 else None
            toks = [t.get("id") if isinstance(t, dict) else t for t in toks] if isinstance(toks, list) else None
            if toks and tid in toks:
                ok += 1
            else:
                bad.append([tid, text, toks if toks is not None else "HTTP %s" % st])
        return "/tokenize", ok, len(probes), bad[:5]
    return "확인 불가 (%s; /tokenize HTTP %s: %s)" % (first, st, txt[:120]), 0, len(probes), []


def answer_text(route, obj):
    if not isinstance(obj, dict):
        return ""
    if route == "chat":
        try:
            m = obj["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            return ""
        return (m.get("content") or "") + (m.get("reasoning_content") or "")
    parts = obj.get("content") or []
    return "".join((b.get("text") or "") + (b.get("thinking") or "") for b in parts if isinstance(b, dict))


def bias_value(ids, fmt):
    if fmt == "pairs":
        return [[i, False] for i in ids]
    return {str(i): -100 for i in ids}


def main():
    ap = argparse.ArgumentParser(description="Basalt 한자 필터 점검")
    ap.add_argument("--base", required=True, help="Basalt 서버 주소 (프록시가 아닌 서버). 예: http://127.0.0.1:8080")
    ap.add_argument("--ids-file", default=os.path.join(HERE, "qwen38-flash-next.foreign.ids.json"))
    ap.add_argument("--api-key-env", default="BASALT_API_KEY")
    ap.add_argument("--model", default="default", help="요청의 model 필드에 넣을 값")
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--out", default="check_basalt.json")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    key = os.environ.get(args.api_key_env) or None
    with open(args.ids_file, encoding="utf-8") as f:
        data = json.load(f)
    ids = data["ids"]
    report = {"ids_file": os.path.basename(args.ids_file), "banned": len(ids), "vocab": data.get("vocab")}
    lines = []

    st, txt = call(base, "/health", None, key, 15)
    report["health"] = {"status": st, "body": txt[:200]}
    lines.append("1. /health: HTTP %s %s" % (st, txt[:80].replace("\n", " ")))
    if st == 0:
        lines.append("   서버에 연결하지 못했습니다. 주소를 확인하세요.")

    how, ok, total, bad = check_vocab(base, key, data)
    report["vocab_check"] = {"method": how, "match": ok, "total": total, "mismatch_examples": bad}
    lines.append("2. 어휘 대조 (%s): %d / %d 일치" % (how, ok, total))
    if total and ok != total and not how.startswith("확인 불가"):
        lines.append("   불일치가 있습니다. 이 금지 목록은 이 모델의 어휘와 다를 수 있으니 쓰지 마세요.")

    lines.append("3. logit_bias 적용 (한자 따라 쓰기 요청의 한자 수, 답변+생각 합계)")
    results = {}
    for route, path in (("chat", "/v1/chat/completions"), ("messages", "/v1/messages")):
        for fmt in ("none", "pairs", "object"):
            body = {"model": args.model, "max_tokens": args.max_tokens,
                    "messages": [{"role": "user", "content": PROMPT}]}
            if fmt != "none":
                body["logit_bias"] = bias_value(ids, fmt)
            st, txt = call(base, path, body, key)
            text = answer_text(route, as_json(txt)) if st == 200 else ""
            han = len(HAN.findall(text))
            results["%s/%s" % (route, fmt)] = {"status": st, "han": han, "chars": len(text),
                                               "error": "" if st == 200 else txt[:300], "text": text[:600]}
            lines.append("   %-8s %-6s HTTP %s  한자 %d자  (전체 %d자)%s"
                         % (route, fmt, st, han, len(text), "" if st == 200 else "  " + txt[:100].replace("\n", " ")))
    report["bias_check"] = results

    def works(route, fmt):
        base_r, r = results["%s/none" % route], results["%s/%s" % (route, fmt)]
        return (r["status"] == 200 and r["chars"] > 0 and r["han"] == 0
                and base_r["status"] == 200 and base_r["han"] > 0)

    good = {route: [f for f in ("pairs", "object") if works(route, f)] for route in ("chat", "messages")}
    report["works"] = good
    lines.append("4. 결론")
    if results["chat/none"]["han"] == 0 or results["messages/none"]["han"] == 0:
        lines.append("   금지 없이 보낸 요청에서도 한자가 0자인 경로가 있어 그 경로는 판정할 수 없습니다. 다시 실행해 보세요.")
    if good["messages"]:
        lines.append("   /v1/messages 에서 logit_bias 가 적용됩니다. 프록시 옵션: --messages-mode inject --bias-format %s"
                     % good["messages"][0])
    elif good["chat"]:
        lines.append("   /v1/chat/completions 에서만 적용됩니다. 프록시 옵션: --messages-mode translate --bias-format %s"
                     % good["chat"][0])
    else:
        lines.append("   logit_bias 가 적용된 조합이 없습니다. 이 프록시 방식은 이 서버에서 쓸 수 없습니다.")
    if good["chat"] and good["messages"] and good["chat"][0] != good["messages"][0]:
        lines.append("   주의: 두 경로가 받는 형식이 다릅니다 (chat: %s, messages: %s)."
                     % (good["chat"], good["messages"]))

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    out = "\n".join(lines) + "\n결과 파일: %s\n" % args.out
    sys.stdout.buffer.write(out.encode(sys.stdout.encoding or "utf-8", "replace"))
    return 0 if (good["chat"] or good["messages"]) else 2


if __name__ == "__main__":
    sys.exit(main())
