#!/usr/bin/env python3
"""llama-server 앞단 프록시: 모든 생성 요청에 '한자(및 외국 문자) 토큰 금지' logit_bias 를 붙인다.

가중치는 건드리지 않는다. GGUF 어휘에서 한자가 들어간 토큰을 찾아
요청 JSON 에 "logit_bias": [[id, false], ...] 를 추가할 뿐이다.
(false = 해당 토큰이 절대 뽑히지 않음)

사용 예 (llama.cpp):
  python ko_filter_proxy.py --model X.gguf --listen-port 8080 --upstream-port 8081
사용 예 (Strata: pack 의 tokenizer 폴더에서 어휘를 읽고, /v1/messages 에는 변환 없이 바로 주입):
  python ko_filter_proxy.py --tokenizer /path/to/pack/tokenizer --messages-mode inject \
      --listen-port 8080 --upstream-port 8081

표준 라이브러리만 사용한다. --model 로 GGUF 에서 어휘를 읽을 때만 gguf 패키지가 필요하다(캐시가 있으면 불필요).
"""
import argparse
import http.client
import json
import os
import re
import socket
import sys
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 한자(Script=Han) 범위. 한글(U+AC00~)·가나·문장부호(、。「」)는 포함하지 않는다.
HAN = re.compile(
    "[⺀-⺙⺛-⻳⼀-⿕々〇〡-〩〸-〻"
    "㐀-䶿一-鿿豈-龎\U00020000-\U0003347F]"
)
# 유니코드 문자 이름의 첫 단어 -> 문자 체계. 한글·라틴·그리스(수식용)는 여기에 없다.
SCRIPT_WORDS = {
    "HIRAGANA": "kana", "KATAKANA": "kana", "KATAKANA-HIRAGANA": "kana", "BOPOMOFO": "bopomofo",
    "CYRILLIC": "cyrillic", "THAI": "thai", "LAO": "lao", "ARABIC": "arabic", "HEBREW": "hebrew",
    "DEVANAGARI": "indic", "BENGALI": "indic", "TAMIL": "indic", "TELUGU": "indic", "KANNADA": "indic",
    "MALAYALAM": "indic", "GUJARATI": "indic", "GURMUKHI": "indic", "SINHALA": "indic", "ORIYA": "indic",
    "MYANMAR": "myanmar", "KHMER": "khmer", "TIBETAN": "tibetan", "GEORGIAN": "georgian",
    "ARMENIAN": "armenian", "ETHIOPIC": "ethiopic", "MONGOLIAN": "mongolian",
}
ALL_SCRIPTS = sorted(set(SCRIPT_WORDS.values()) | {"han"})
_script_cache = {}


def char_script(ch):
    """금지 후보 문자 체계 이름. 해당 없으면 None."""
    if ch < "Ͱ":
        return None
    r = _script_cache.get(ch, 0)
    if r == 0:
        if HAN.match(ch):
            r = "han"
        elif unicodedata.category(ch)[0] in "LM":
            r = SCRIPT_WORDS.get(unicodedata.name(ch, "").split(" ")[0])
        else:
            r = None
        _script_cache[ch] = r
    return r


def parse_ban(spec):
    names = set()
    for part in spec.lower().replace(" ", "").split(","):
        if part in ("foreign", "all"):
            names.update(ALL_SCRIPTS)
        elif part in ALL_SCRIPTS:
            names.add(part)
        elif part:
            raise SystemExit("[ko-filter] 알 수 없는 문자 체계: %s (가능: foreign, %s)" % (part, ", ".join(ALL_SCRIPTS)))
    return names or {"han"}


# logit_bias 를 붙일 생성 엔드포인트 (count_tokens, tokenize 등은 제외)
GEN_PATHS = (
    "/v1/messages",
    "/v1/chat/completions",
    "/chat/completions",
    "/v1/completions",
    "/completions",
    "/completion",
    "/v1/responses",
)
HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length", "host",
}


def gpt2_char_to_byte():
    """GPT-2 방식 byte-level BPE 가 바이트를 표시하는 데 쓰는 문자 -> 원래 바이트."""
    bs = list(range(33, 127)) + list(range(161, 173)) + list(range(174, 256))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


def vocab_file(path):
    """--tokenizer 값(폴더 또는 파일)에서 실제로 읽을 어휘 파일 경로."""
    if os.path.isdir(path):
        for name in ("vocab.json", "tokenizer.json"):
            if os.path.exists(os.path.join(path, name)):
                return os.path.join(path, name)
        raise SystemExit("[ko-filter] %s 에 vocab.json 이나 tokenizer.json 이 없습니다" % path)
    return path


def read_json_vocab(path):
    """vocab.json({토큰 문자열: id}) 또는 Hugging Face tokenizer.json 에서 (id 순 토큰 문자열 목록, byte-level 여부)."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    byte_level = True
    if isinstance(data.get("model"), dict) and isinstance(data["model"].get("vocab"), dict):   # tokenizer.json
        vocab = dict(data["model"]["vocab"])
        for t in data.get("added_tokens") or []:
            vocab.setdefault(t["content"], t["id"])
        byte_level = "ByteLevel" in json.dumps([data.get("pre_tokenizer"), data.get("decoder")])
    else:                                                                                        # vocab.json
        vocab = data
    tokens = [""] * (max(vocab.values()) + 1)
    for text, tid in vocab.items():
        tokens[tid] = text
    return tokens, byte_level


def read_gguf_vocab(model_path):
    from gguf import GGUFReader  # 지연 import: 캐시가 있거나 --tokenizer 를 쓰면 필요 없음

    reader = GGUFReader(model_path)
    tok_model = bytes(reader.fields["tokenizer.ggml.model"].parts[-1]).decode()
    field = reader.fields["tokenizer.ggml.tokens"]
    return [bytes(field.parts[idx]).decode("utf-8", "replace") for idx in field.data], tok_model == "gpt2"


def token_bytes(vocab_path):
    """id 순으로 각 토큰의 원래 바이트열. <|im_start|> 같은 특수 토큰은 None."""
    if vocab_path.lower().endswith(".json"):
        tokens, byte_level = read_json_vocab(vocab_path)
    else:
        tokens, byte_level = read_gguf_vocab(vocab_path)
    c2b = gpt2_char_to_byte()
    out = []
    for s in tokens:
        if byte_level:
            try:
                out.append(bytes(c2b[ch] for ch in s))
            except KeyError:
                out.append(None)
        else:
            out.append(s.replace("▁", " ").encode("utf-8"))
    return out


def find_banned_ids(vocab_path, ban, raws=None):
    raws = token_bytes(vocab_path) if raws is None else raws
    ids = []
    for tid, raw in enumerate(raws):
        if raw is None:
            continue
        text = raw.decode("utf-8", "ignore")
        if any(char_script(ch) in ban for ch in text):
            ids.append(tid)
            continue
        if "han" not in ban:
            continue
        # 문자 중간에서 잘린 토큰: 끝이 미완성이고 선두 바이트가 E4~E9 이면
        # 이어질 문자는 U+4000~U+9FFF(한자)뿐이다. 한글은 EA~ED 라 영향 없음.
        tail = raw[-2:]
        for k, b in enumerate(tail):
            if 0xE4 <= b <= 0xE9 and all(0x80 <= x <= 0xBF for x in tail[k + 1:]):
                ids.append(tid)
                break
    return ids, len(raws)


def export_ids(vocab_path, ban, ban_spec, out_path, n_probe=40):
    """금지 목록을 어휘 파일 없이 쓸 수 있는 JSON 으로 저장한다 (--ids-file 로 읽음).

    probes 는 [id, 그 토큰의 글자] 표본이다. 다른 엔진의 /detokenize 결과와 맞춰 보면
    이 목록을 만든 어휘와 실제로 돌아가는 모델의 어휘가 같은지 확인할 수 있다.
    """
    raws = token_bytes(vocab_path)
    ids, vocab = find_banned_ids(vocab_path, ban, raws)
    banned = set(ids)

    def whole(i):   # 온전한 UTF-8 이고 눈에 보이는 글자가 있는 토큰만 표본으로 쓴다
        try:
            return raws[i] is not None and raws[i].decode("utf-8").strip() != ""
        except UnicodeDecodeError:
            return False

    def sample(pool):
        pool = [i for i in pool if whole(i)]
        step = max(len(pool) // n_probe, 1)
        return [[i, raws[i].decode("utf-8")] for i in pool[::step][:n_probe]]

    data = {"source": os.path.basename(vocab_path), "ban": ban_spec, "vocab": vocab,
            "probes_banned": sample(ids),
            "probes_allowed": sample([i for i in range(vocab) if i not in banned]),
            "ids": ids}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return len(ids), vocab


def read_ids_file(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return [int(i) for i in data], 0
    return [int(i) for i in data["ids"]], int(data.get("vocab") or 0)


def load_banned_ids(model_path, ban, cache_dir):
    st = os.stat(model_path)
    tag = "foreign" if ban == set(ALL_SCRIPTS) else "+".join(sorted(ban))
    base = os.path.basename(model_path)
    if base.lower().endswith(".json"):   # pack 마다 vocab.json 이름이 같으므로 상위 폴더 이름을 붙인다
        base = "-".join(os.path.abspath(model_path).replace("\\", "/").split("/")[-3:])
    name = "%s.%s.json" % (base, tag)
    cache = os.path.join(cache_dir, name)
    if os.path.exists(cache):
        try:
            with open(cache, encoding="utf-8") as f:
                data = json.load(f)
            if data.get("size") == st.st_size and data.get("mtime") == int(st.st_mtime):
                return data["ids"], data["vocab"], True
        except (OSError, ValueError, KeyError):
            pass
    ids, vocab = find_banned_ids(model_path, ban)
    os.makedirs(cache_dir, exist_ok=True)
    with open(cache, "w", encoding="utf-8") as f:
        json.dump({"size": st.st_size, "mtime": int(st.st_mtime), "vocab": vocab, "ids": ids}, f)
    return ids, vocab, False


# ---------------------------------------------------------------------------
# Anthropic Messages <-> OpenAI Chat Completions 변환
#
# llama-server 의 /v1/messages 는 logit_bias 같은 확장 필드를 버린다.
# 그래서 프록시가 /v1/messages 요청을 /v1/chat/completions 로 바꿔 보내고
# (여기에는 logit_bias 가 먹는다) 응답을 다시 Anthropic 형식으로 되돌린다.
# ---------------------------------------------------------------------------
STOP_REASON = {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use"}


def _text_of(content):
    """문자열 또는 블록 배열에서 텍스트만 모은다."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") == "text")
    return "" if content is None else str(content)


def _image_part(block):
    src = block.get("source") or {}
    if src.get("type") == "base64":
        url = "data:%s;base64,%s" % (src.get("media_type", "image/png"), src.get("data", ""))
    elif src.get("type") == "url":
        url = src.get("url", "")
    else:
        return None
    return {"type": "image_url", "image_url": {"url": url}}


def anthropic_to_openai(req):
    msgs = []
    system = _text_of(req.get("system"))
    if system:
        msgs.append({"role": "system", "content": system})

    for m in req.get("messages") or []:
        role, content = m.get("role"), m.get("content")
        if isinstance(content, str):
            msgs.append({"role": role, "content": content})
            continue
        blocks = [b for b in (content or []) if isinstance(b, dict)]
        if role == "assistant":
            out = {"role": "assistant"}
            text, thinking, calls = [], [], []
            for b in blocks:
                t = b.get("type")
                if t == "text":
                    text.append(b.get("text", ""))
                elif t == "thinking":
                    thinking.append(b.get("thinking", ""))
                elif t == "tool_use":
                    calls.append({"id": b.get("id"), "type": "function",
                                  "function": {"name": b.get("name"),
                                               "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)}})
            out["content"] = "".join(text)
            if thinking:
                out["reasoning_content"] = "".join(thinking)
            if calls:
                out["tool_calls"] = calls
            msgs.append(out)
        else:
            parts, extra_images = [], []
            for b in blocks:
                t = b.get("type")
                if t == "tool_result":
                    inner = b.get("content")
                    body = _text_of(inner)
                    if isinstance(inner, list):
                        extra_images += [p for p in map(_image_part, (x for x in inner if isinstance(x, dict)
                                                                      and x.get("type") == "image")) if p]
                    if b.get("is_error"):
                        body = "[tool error]\n" + body
                    # tool 결과는 assistant 의 tool_calls 바로 뒤에 와야 한다.
                    msgs.append({"role": "tool", "tool_call_id": b.get("tool_use_id"), "content": body})
                elif t == "text":
                    parts.append({"type": "text", "text": b.get("text", "")})
                elif t == "image":
                    p = _image_part(b)
                    if p:
                        parts.append(p)
            parts = extra_images + parts
            if parts:
                if all(p["type"] == "text" for p in parts):
                    msgs.append({"role": "user", "content": "\n".join(p["text"] for p in parts)})
                else:
                    msgs.append({"role": "user", "content": parts})

    out = {"model": req.get("model"), "messages": msgs}
    for src, dst in (("max_tokens", "max_tokens"), ("temperature", "temperature"), ("top_p", "top_p"),
                     ("top_k", "top_k"), ("stop_sequences", "stop")):
        if req.get(src) is not None:
            out[dst] = req[src]
    tools = [{"type": "function", "function": {"name": t.get("name"), "description": t.get("description", ""),
                                               "parameters": t.get("input_schema")}}
             for t in req.get("tools") or [] if isinstance(t, dict) and t.get("input_schema") is not None]
    if tools:
        out["tools"] = tools
        tc = req.get("tool_choice") or {}
        kind = tc.get("type")
        if kind == "any":
            out["tool_choice"] = "required"
        elif kind == "tool":
            out["tool_choice"] = {"type": "function", "function": {"name": tc.get("name")}}
        elif kind == "none":
            out["tool_choice"] = "none"
        if tc.get("disable_parallel_tool_use"):
            out["parallel_tool_calls"] = False
    if req.get("stream"):
        out["stream"] = True
        out["stream_options"] = {"include_usage": True}
    return out


def _usage(u):
    u = u or {}
    cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
    return {"input_tokens": max((u.get("prompt_tokens", 0) or 0) - cached, 0),
            "cache_read_input_tokens": cached,
            "output_tokens": u.get("completion_tokens", 0) or 0}


def openai_to_anthropic(resp):
    choice = (resp.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = []
    if msg.get("reasoning_content"):
        content.append({"type": "thinking", "thinking": msg["reasoning_content"], "signature": ""})
    if msg.get("content"):
        content.append({"type": "text", "text": msg["content"]})
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {}
        content.append({"type": "tool_use", "id": tc.get("id"), "name": fn.get("name"), "input": args})
    out = {"id": resp.get("id"), "type": "message", "role": "assistant", "content": content,
           "model": resp.get("model"), "stop_reason": STOP_REASON.get(choice.get("finish_reason"), "end_turn"),
           "stop_sequence": None, "usage": _usage(resp.get("usage"))}
    if "timings" in resp:
        out["timings"] = resp["timings"]
    return out


def anthropic_error(status, payload):
    err = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(err, dict):
        err = {"message": str(payload)}
    kind = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error",
            404: "not_found_error", 413: "request_too_large", 429: "rate_limit_error",
            529: "overloaded_error"}.get(status, "api_error")
    return {"type": "error", "error": {"type": kind, "message": err.get("message", "")}}


class StreamTranslator:
    """OpenAI chat.completion.chunk 들을 Anthropic SSE 이벤트로 바꾼다."""

    def __init__(self):
        self.started = False
        self.index = -1
        self.kind = None  # 현재 열려 있는 블록: thinking / text / tool_use
        self.finish = None
        self.usage = None
        self.timings = None

    @staticmethod
    def _ev(name, data):
        return ("event: %s\ndata: %s\n\n" % (name, json.dumps(data, ensure_ascii=False))).encode("utf-8")

    def _close(self):
        if self.kind is None:
            return b""
        out = b""
        if self.kind == "thinking":
            out += self._ev("content_block_delta", {"type": "content_block_delta", "index": self.index,
                                                    "delta": {"type": "signature_delta", "signature": ""}})
        out += self._ev("content_block_stop", {"type": "content_block_stop", "index": self.index})
        self.kind = None
        return out

    def _open(self, kind, block):
        out = self._close()
        self.index += 1
        self.kind = kind
        return out + self._ev("content_block_start", {"type": "content_block_start", "index": self.index,
                                                      "content_block": block})

    def _delta(self, delta):
        return self._ev("content_block_delta", {"type": "content_block_delta", "index": self.index, "delta": delta})

    def feed(self, chunk):
        out = b""
        if "error" in chunk and not chunk.get("choices"):
            return self._ev("error", anthropic_error(500, chunk))
        if not self.started:
            self.started = True
            out += self._ev("message_start", {"type": "message_start", "message": {
                "id": chunk.get("id"), "type": "message", "role": "assistant", "content": [],
                "model": chunk.get("model"), "stop_reason": None, "stop_sequence": None,
                "usage": {"cache_read_input_tokens": 0, "input_tokens": 0, "output_tokens": 0}}})
        if chunk.get("usage"):
            self.usage = chunk["usage"]
        if chunk.get("timings"):
            self.timings = chunk["timings"]
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("reasoning_content"):
                if self.kind != "thinking":
                    out += self._open("thinking", {"type": "thinking", "thinking": ""})
                out += self._delta({"type": "thinking_delta", "thinking": delta["reasoning_content"]})
            if delta.get("content"):
                if self.kind != "text":
                    out += self._open("text", {"type": "text", "text": ""})
                out += self._delta({"type": "text_delta", "text": delta["content"]})
            for tc in delta.get("tool_calls") or []:
                fn = tc.get("function") or {}
                if tc.get("id") or (fn.get("name") and self.kind != "tool_use"):
                    out += self._open("tool_use", {"type": "tool_use", "id": tc.get("id"),
                                                   "name": fn.get("name"), "input": {}})
                if fn.get("arguments"):
                    out += self._delta({"type": "input_json_delta", "partial_json": fn["arguments"]})
            if choice.get("finish_reason"):
                self.finish = choice["finish_reason"]
        return out

    def finish_events(self):
        if not self.started:
            return b""
        out = self._close()
        md = {"type": "message_delta",
              "delta": {"stop_reason": STOP_REASON.get(self.finish, "end_turn"), "stop_sequence": None},
              "usage": _usage(self.usage)}
        if self.timings:
            md["timings"] = self.timings
        return out + self._ev("message_delta", md) + self._ev("message_stop", {"type": "message_stop"})


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    upstream = ("127.0.0.1", 8081)
    bias_json = b"[]"  # 미리 직렬화해 둔 [[id,false],...] 또는 {"id":-100,...}
    verbose = False
    # /v1/messages 처리: translate = chat/completions 로 변환(llama.cpp), inject = 그대로 두고 logit_bias 만 붙임(Strata),
    # pass = 손대지 않고 전달(필터 없음)
    messages_mode = "translate"
    no_bias = False        # True: logit_bias 를 붙이지 않는다 (--no-bias). Basalt 의 --parallel 처럼 logit_bias 를 못 받는 서버용
    system_append = ""     # 비어 있지 않으면 모든 생성 요청의 시스템 프롬프트 뒤에 붙인다 (--system-append)

    def log_message(self, fmt, *args):
        if self.verbose:
            sys.stderr.write("[ko-filter] " + (fmt % args) + "\n")

    def _inject(self, body):
        """요청 JSON 끝에 logit_bias 를 이어 붙인다. 이미 있으면 그대로 둔다."""
        try:
            obj = json.loads(body)
        except ValueError:
            return body, False
        if not isinstance(obj, dict) or "logit_bias" in obj:
            return body, False
        if "ko_filter" in obj:   # 요청별 끄기: "ko_filter": "off" (또는 false). 이 필드는 upstream 에 넘기지 않는다.
            off = obj.pop("ko_filter") in ("off", False)
            if off:
                return json.dumps(obj, ensure_ascii=False).encode("utf-8"), False
        head = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        sep = b"" if head == b"{}" else b","
        return head[:-1] + sep + b'"logit_bias":' + self.bias_json + b"}", True

    def _add_system(self, body, path):
        """시스템 프롬프트 뒤에 system_append 를 붙인다. 없으면 새로 넣는다. (바꾼 본문, 붙였는지)
        요청에 "ko_system": "off" (또는 false) 가 있으면 붙이지 않는다. 이 필드는 upstream 에 넘기지 않는다."""
        text = self.system_append
        try:
            obj = json.loads(body)
        except ValueError:
            return body, False
        if not isinstance(obj, dict):
            return body, False
        if "ko_system" in obj:
            if obj.pop("ko_system") in ("off", False):
                return json.dumps(obj, ensure_ascii=False).encode("utf-8"), False
        if path == "/v1/messages":
            cur = obj.get("system")
            if isinstance(cur, list):
                # Basalt 는 system 블록을 구분자 없이 이어 붙인다. 앞 블록 끝 줄(예: 작업 디렉터리)에 붙지 않게 빈 줄을 둔다.
                obj["system"] = cur + [{"type": "text", "text": "\n\n" + text}]
            elif isinstance(cur, str) and cur.strip():
                obj["system"] = cur.rstrip() + "\n\n" + text
            else:
                obj["system"] = text
        elif path == "/v1/chat/completions":
            msgs = obj.get("messages")
            if not isinstance(msgs, list):
                return body, False
            last = -1                         # 맨 앞에 이어진 system/developer 메시지 중 마지막
            for i, m in enumerate(msgs):
                if isinstance(m, dict) and m.get("role") in ("system", "developer"):
                    last = i
                else:
                    break
            if last < 0:
                obj["messages"] = [{"role": "system", "content": text}] + msgs
            else:
                m = dict(msgs[last])
                c = m.get("content")
                if isinstance(c, list):
                    # 위 /v1/messages 와 같은 까닭으로 빈 줄을 둔다.
                    m["content"] = c + [{"type": "text", "text": "\n\n" + text}]
                elif isinstance(c, str) and c.strip():
                    m["content"] = c.rstrip() + "\n\n" + text
                else:
                    m["content"] = text
                obj["messages"] = msgs[:last] + [m] + msgs[last + 1:]
        elif path == "/v1/responses":
            cur = obj.get("instructions")
            obj["instructions"] = (cur.rstrip() + "\n\n" + text) if isinstance(cur, str) and cur.strip() else text
        else:
            return body, False                # /v1/completions 등: 시스템 프롬프트 자리가 없다
        return json.dumps(obj, ensure_ascii=False).encode("utf-8"), True

    def _send_json(self, status, obj, extra=None):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def _messages(self, body):
        """/v1/messages 를 /v1/chat/completions 로 바꿔 보내고 응답을 되돌린다.
        변환하지 않고 그대로 넘겨야 하면 False 를 돌려준다."""
        try:
            req = json.loads(body)
            if not isinstance(req, dict) or "logit_bias" in req or req.get("ko_filter") in ("off", False):
                return False
            oai = anthropic_to_openai(req)
        except Exception as e:  # 예상 못 한 요청 형태: 원래 경로로 넘긴다(필터 없이)
            sys.stderr.write("[ko-filter] /v1/messages 변환 실패, 그대로 전달: %r\n" % (e,))
            return False
        head = json.dumps(oai, ensure_ascii=False).encode("utf-8")
        payload = head[:-1] + b',"logit_bias":' + self.bias_json + b"}"
        headers = {"Content-Type": "application/json", "Content-Length": str(len(payload)),
                   "Host": "%s:%d" % self.upstream}
        auth = self.headers.get("Authorization") or self.headers.get("x-api-key")
        if auth:
            headers["Authorization"] = auth if auth.lower().startswith("bearer ") else "Bearer " + auth

        conn = http.client.HTTPConnection(*self.upstream, timeout=None)
        try:
            try:
                conn.request("POST", "/v1/chat/completions", body=payload, headers=headers)
                resp = conn.getresponse()
            except OSError as e:
                self._send_json(502, anthropic_error(502, {"error": {"message": "ko-filter proxy: upstream 연결 실패: %s" % e}}))
                return True
            ctype = resp.getheader("Content-Type") or ""
            if resp.status != 200 or "text/event-stream" not in ctype:
                raw = resp.read()
                try:
                    obj = json.loads(raw)
                except ValueError:
                    obj = {"error": {"message": raw.decode("utf-8", "replace")}}
                if resp.status == 200:
                    self._send_json(200, openai_to_anthropic(obj), {"X-Ko-Filter": "on"})
                else:
                    self._send_json(resp.status, anthropic_error(resp.status, obj))
                return True

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Ko-Filter", "on")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            tr = StreamTranslator()

            def emit(data):
                if data:
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                    self.wfile.flush()

            while True:
                line = resp.readline()
                if not line:
                    break
                line = line.strip()
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                try:
                    emit(tr.feed(json.loads(data)))
                except ValueError:
                    continue
            emit(tr.finish_events())
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionError, socket.timeout):
            self.close_connection = True
        finally:
            conn.close()
        return True

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        path = self.path.split("?", 1)[0].rstrip("/")
        sys_added = False
        if self.command == "POST" and path in GEN_PATHS and body and self.system_append:
            body, sys_added = self._add_system(body, path)
        if self.command == "POST" and path == "/v1/messages" and body and self.messages_mode == "translate" and not self.no_bias:
            if self._messages(body):
                return
        injected = False
        if self.command == "POST" and path in GEN_PATHS and body and not self.no_bias and not (
                path == "/v1/messages" and self.messages_mode == "pass"):
            body, injected = self._inject(body)

        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS}
        headers["Host"] = "%s:%d" % self.upstream
        if body or self.command in ("POST", "PUT", "PATCH"):
            headers["Content-Length"] = str(len(body))

        conn = http.client.HTTPConnection(*self.upstream, timeout=None)
        try:
            conn.request(self.command, self.path, body=body or None, headers=headers)
            resp = conn.getresponse()
        except OSError as e:
            conn.close()
            msg = json.dumps({"error": {"message": "ko-filter proxy: upstream 연결 실패: %s" % e,
                                        "type": "proxy_error"}}).encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return

        try:
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                if k.lower() not in HOP_HEADERS:
                    self.send_header(k, v)
            if injected:
                self.send_header("X-Ko-Filter", "on")
            if sys_added:
                self.send_header("X-Ko-System", "on")
            no_body = self.command == "HEAD" or resp.status in (204, 304)
            clen = resp.getheader("Content-Length")
            if no_body:
                if clen is not None:
                    self.send_header("Content-Length", clen)
                self.end_headers()
            elif clen is not None:
                self.send_header("Content-Length", clen)
                self.end_headers()
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            else:
                # 스트리밍(SSE): 도착하는 대로 chunked 로 흘려보낸다.
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                while True:
                    chunk = resp.read1(65536)
                    if not chunk:
                        break
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionError, socket.timeout):
            # 클라이언트가 끊으면 upstream 도 끊어 생성을 취소시킨다.
            self.close_connection = True
        finally:
            conn.close()

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _handle


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # 리눅스: 프록시를 끄고 바로 다시 켤 때 남은 연결(TIME_WAIT) 때문에 포트를 못 여는 일을 막는다.
    # 윈도우에서는 SO_REUSEADDR 가 이미 열린 포트를 가로챌 수 있어 끈 채로 둔다.
    allow_reuse_address = os.name != "nt"
    request_queue_size = 64


def main():
    ap = argparse.ArgumentParser(description="llama-server 한자 혼입 억제 프록시")
    ap.add_argument("--model", help="어휘를 읽을 GGUF 경로 (분할 파일이면 00001 번). gguf 패키지 필요")
    ap.add_argument("--tokenizer", help="GGUF 대신 어휘를 읽을 곳: vocab.json / tokenizer.json 파일, 또는 그것이 든 폴더 "
                                        "(Strata pack 의 tokenizer 폴더)")
    ap.add_argument("--ids-file", help="--export-ids 로 만든 금지 목록 JSON. 어휘 파일 없이 쓸 때 (예: Basalt 의 .basalt 팩). "
                                       "--ban 은 무시됨")
    ap.add_argument("--export-ids", metavar="PATH", help="금지 목록을 PATH 에 저장하고 종료 (--model 또는 --tokenizer 필요)")
    ap.add_argument("--listen-host", default="127.0.0.1")
    ap.add_argument("--listen-port", type=int, default=8080)
    ap.add_argument("--upstream-host", default="127.0.0.1")
    ap.add_argument("--upstream-port", type=int, default=8081)
    ap.add_argument("--ban", default="foreign",
                    help="금지할 문자 체계(쉼표 구분). foreign = 한글·라틴·그리스 외 전부. 가능: " + ", ".join(ALL_SCRIPTS))
    ap.add_argument("--cache-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "ko_filter_cache"))
    ap.add_argument("--dump-ids", action="store_true", help="금지 토큰 수만 출력하고 종료")
    ap.add_argument("--messages-mode", choices=["translate", "inject", "pass"], default="translate",
                    help="/v1/messages 처리. translate(기본): /v1/chat/completions 로 변환해 보냄 (llama.cpp 는 /v1/messages 의 "
                         "logit_bias 를 버림). inject: 변환 없이 logit_bias 만 붙임 (Strata 는 /v1/messages 에서도 받음). "
                         "pass: 그대로 전달 (이 경로에는 필터 미적용)")
    ap.add_argument("--no-translate", action="store_true", help="--messages-mode pass 와 같음 (이전 버전 호환)")
    ap.add_argument("--bias-format", choices=["pairs", "object"], default="pairs",
                    help="logit_bias 형식. pairs(기본): [[id,false],...] (llama.cpp, Strata). object: {\"id\":-100,...} (OpenAI 표준, Strata)")
    ap.add_argument("--system-append", metavar="FILE",
                    help="이 파일 내용(UTF-8)을 모든 생성 요청의 시스템 프롬프트 뒤에 붙임 (없으면 새로 넣음). "
                         "/v1/messages, /v1/chat/completions, /v1/responses. 요청에 \"ko_system\": \"off\" 를 넣으면 그 요청은 건너뜀")
    ap.add_argument("--no-bias", action="store_true",
                    help="logit_bias 를 붙이지 않음. 어휘나 금지 목록이 필요 없고 /v1/messages 도 변환 없이 그대로 넘김. "
                         "logit_bias 를 못 받는 서버(Basalt 의 --parallel)에서 --system-append 만 쓸 때")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if args.system_append:
        try:
            with open(args.system_append, encoding="utf-8") as f:
                Proxy.system_append = f.read().strip()
        except OSError as e:
            print("[ko-filter] 시스템 프롬프트 파일을 읽지 못했습니다: %s (%s)" % (args.system_append, e))
            return 1
        if not Proxy.system_append:
            print("[ko-filter] 시스템 프롬프트 파일이 비어 있습니다: %s" % args.system_append)
            return 1
        print("[ko-filter] 시스템 프롬프트 뒤에 붙일 지시 %d 자 (%s)" % (len(Proxy.system_append), os.path.basename(args.system_append)))
    ids = []
    if args.no_bias:
        if args.model or args.tokenizer or args.ids_file or args.export_ids or args.dump_ids:
            ap.error("--no-bias 는 --model, --tokenizer, --ids-file, --export-ids, --dump-ids 와 함께 쓸 수 없습니다")
        if not args.system_append:
            ap.error("--no-bias 는 --system-append 와 함께 쓰세요 (둘 다 없으면 프록시가 하는 일이 없습니다)")
        Proxy.no_bias = True
        print("[ko-filter] logit_bias 없음 (--no-bias): 요청을 변환하지 않고 넘깁니다")
    elif sum(bool(x) for x in (args.model, args.tokenizer, args.ids_file)) != 1:
        ap.error("--model, --tokenizer, --ids-file 중 하나만 지정하세요")
    elif args.ids_file:
        if args.export_ids:
            ap.error("--export-ids 는 --model 또는 --tokenizer 와 함께 쓰세요")
        try:
            ids, vocab = read_ids_file(args.ids_file)
        except (OSError, ValueError, KeyError, TypeError) as e:
            print("[ko-filter] 금지 목록 파일을 읽지 못했습니다: %s (%s)" % (args.ids_file, e))
            return 1
        print("[ko-filter] 금지 토큰 %d 개 (목록 파일: %s, 어휘 %d 개 기준)" % (len(ids), os.path.basename(args.ids_file), vocab))
    else:
        ban = parse_ban(args.ban)
        source = args.model or vocab_file(args.tokenizer)
        if args.export_ids:
            n, vocab = export_ids(source, ban, args.ban, args.export_ids)
            print("[ko-filter] 어휘 %d 개 중 금지 토큰 %d 개를 %s 에 저장했습니다 (대상: %s)" % (vocab, n, args.export_ids, args.ban))
            return 0
        ids, vocab, cached = load_banned_ids(source, ban, args.cache_dir)
        print("[ko-filter] 어휘 %d 개 중 금지 토큰 %d 개 (%s, 대상: %s)" % (vocab, len(ids), "캐시" if cached else "새로 분석", args.ban))
    if args.dump_ids:
        return 0

    Proxy.upstream = (args.upstream_host, args.upstream_port)
    if args.bias_format == "object":
        Proxy.bias_json = ("{" + ",".join('"%d":-100' % i for i in ids) + "}").encode("ascii")
    else:
        Proxy.bias_json = ("[" + ",".join("[%d,false]" % i for i in ids) + "]").encode("ascii")
    Proxy.verbose = args.verbose
    Proxy.messages_mode = "pass" if args.no_translate else args.messages_mode
    try:
        srv = Server((args.listen_host, args.listen_port), Proxy)
    except OSError as e:
        print("[ko-filter] %s:%d 를 열 수 없습니다: %s" % (args.listen_host, args.listen_port, e))
        return 1
    print("[ko-filter] http://%s:%d -> http://%s:%d" % (args.listen_host, args.listen_port,
                                                       args.upstream_host, args.upstream_port))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
