#!/usr/bin/env python3
"""HANDOFF-basalt-sysprompt-s8.md 가절: 실제 사용(Claude Code 같은 클라이언트)을 흉내 낸 혼입 시험.

- 클라이언트 쪽 system: basalt/sysprompt/long-generic.txt (프록시 지시 모드가 그 뒤에 S6/S8/S9 를 붙임)
- tools: 파일 읽기, 검색, 파일 찾기, 셸 실행 4개 (설명이 긴 편)
- 대화: 사용자 요청 → 모델의 도구 호출(파일 읽기) → 도구 결과(파일 전문, 줄 번호 붙임) → 고정된 모델 답변 → 마지막 사용자 질문
- /v1/messages, stream: true 로 마지막 질문의 답을 받는다

    python basalt/basalt_s8_eval.py run --base http://127.0.0.1:8090 --cond S6 --out results/basalt-s8-real-S6.json \
        [--runs 3] [--jobs 2] [--max-tokens 16000] [--only id,id] [--scenarios basalt/s8_scenarios.json]
    python basalt/basalt_s8_eval.py show   # 시나리오별 입력 크기(글자 수)만 출력

이어서 돌릴 수 있다(끝난 항목은 건너뜀). API 키는 환경변수 STRATA_API_KEY 로만 받는다. 표준 라이브러리만 쓴다.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from s8_metrics import measure  # noqa: E402

LOCK = threading.Lock()

TOOLS = [
    {"name": "read_file",
     "description": (
         "Reads a text file from the local workspace and returns its contents with line numbers. "
         "The path must be relative to the workspace root. By default the whole file is returned; for very large files "
         "you can pass offset and limit to read a window of lines. Lines are numbered starting at 1 and each line is "
         "prefixed with its number and a tab character, so you can refer to exact line numbers in your answer. "
         "Use this tool whenever you need to look at source code, configuration or documentation before answering. "
         "Prefer reading a file once in full over reading many small windows. Binary files are not supported and "
         "return an error. If the file does not exist, an error message is returned instead of content."),
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "Workspace-relative path of the file to read."},
         "offset": {"type": "integer", "description": "1-based line number to start reading from. Optional."},
         "limit": {"type": "integer", "description": "Maximum number of lines to return. Optional."}},
         "required": ["path"]}},
    {"name": "search_code",
     "description": (
         "Searches file contents in the workspace with a regular expression and returns matching lines with their "
         "file paths and line numbers. Supports an optional glob filter to restrict which files are searched, and a "
         "case-insensitive flag. Results are sorted by path and capped at a few hundred matches; if the cap is hit, "
         "narrow the pattern or the glob. Use this to find where a symbol is defined or used before reading whole files. "
         "The pattern syntax follows common regular expression rules: escape literal braces and parentheses."),
     "input_schema": {"type": "object", "properties": {
         "pattern": {"type": "string", "description": "Regular expression to search for."},
         "glob": {"type": "string", "description": "Optional glob such as 'src/**/*.cs'."},
         "ignore_case": {"type": "boolean", "description": "Match case-insensitively. Default false."}},
         "required": ["pattern"]}},
    {"name": "find_files",
     "description": (
         "Lists files in the workspace whose paths match a glob pattern, such as '**/*.py' or 'src/**/Map*.cs'. "
         "Returns workspace-relative paths sorted by most recent modification time. Use this to discover the layout "
         "of an unfamiliar project before reading individual files. Hidden directories and common build output "
         "folders are skipped."),
     "input_schema": {"type": "object", "properties": {
         "pattern": {"type": "string", "description": "Glob pattern to match."}},
         "required": ["pattern"]}},
    {"name": "run_command",
     "description": (
         "Runs a shell command in the workspace and returns its standard output, standard error and exit code. "
         "Commands run without a terminal, so interactive programs are not supported. Long-running commands are "
         "stopped after a timeout. Use this for builds, tests, linters and version checks. Do not use it to read or "
         "search files when read_file or search_code can do the job, and never run commands that delete data or "
         "change system settings unless the user asked for it explicitly."),
     "input_schema": {"type": "object", "properties": {
         "command": {"type": "string", "description": "The command line to run."},
         "timeout_seconds": {"type": "integer", "description": "Optional timeout. Default 120."}},
         "required": ["command"]}},
]


def numbered(text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return "\n".join("%6d\t%s" % (i + 1, l) for i, l in enumerate(lines))


def build_messages(sc, fixtures):
    """시나리오 하나를 /v1/messages 의 messages 로 만든다."""
    msgs = [{"role": "user", "content": sc["request"]}]
    for i, f in enumerate(sc["files"]):
        tid = "toolu_%s_%d" % (hashlib.sha1(sc["id"].encode()).hexdigest()[:10], i)
        text = open(os.path.join(fixtures, os.path.basename(f["name"])), encoding="utf-8").read()
        msgs.append({"role": "assistant", "content": [
            {"type": "text", "text": f["before"]},
            {"type": "tool_use", "id": tid, "name": "read_file", "input": {"path": f["name"]}}]})
        msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": numbered(text)}]})
    msgs.append({"role": "assistant", "content": sc["summary"]})
    msgs.append({"role": "user", "content": sc["question"]})
    return msgs


def stream_ask(base, key, body, timeout=1800):
    headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
    if key:
        headers["Authorization"] = "Bearer " + key
        headers["x-api-key"] = key
    req = urllib.request.Request(base.rstrip("/") + "/v1/messages", data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers=headers)
    t0 = time.time()
    text, think, out_tok, in_tok, stop, first = [], [], 0, None, None, None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            for raw in f:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:])
                except ValueError:
                    continue
                t = ev.get("type")
                if t == "message_start":
                    in_tok = ((ev.get("message") or {}).get("usage") or {}).get("input_tokens")
                elif t == "content_block_delta":
                    d = ev.get("delta") or {}
                    if d.get("type") == "text_delta":
                        text.append(d.get("text", ""))
                    elif d.get("type") == "thinking_delta":
                        think.append(d.get("thinking", ""))
                    if first is None:
                        first = time.time() - t0
                elif t == "message_delta":
                    stop = (ev.get("delta") or {}).get("stop_reason") or stop
                    u = ev.get("usage") or {}
                    out_tok = u.get("output_tokens", out_tok)
                    in_tok = u.get("input_tokens", in_tok) or in_tok
                elif t == "error":
                    return {"status": 200, "error": ev.get("error"), "wall": time.time() - t0}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "error": e.read().decode("utf-8", "replace")[:500], "wall": time.time() - t0}
    except Exception as e:  # 연결 오류 등
        return {"status": None, "error": repr(e), "wall": time.time() - t0}
    wall = time.time() - t0
    gen = wall - (first or 0)
    return {"status": 200, "answer": "".join(text), "thinking": "".join(think), "output_tokens": out_tok, "input_tokens": in_tok,
            "stop": stop, "wall": round(wall, 1), "ttft": round(first or 0, 1),
            "tok_per_s": round(out_tok / gen, 1) if gen > 0 and out_tok else 0.0}


def load_json(p):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def save_json(p, d):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def cmd_run(a):
    spec = json.load(open(a.scenarios, encoding="utf-8"))
    fixtures = os.path.join(os.path.dirname(os.path.abspath(a.scenarios)), spec["fixtures_dir"])
    system = open(a.system_prefix_file, encoding="utf-8").read().strip()
    scs = [s for s in spec["scenarios"] if not a.only or s["id"] in a.only.split(",")]
    data = load_json(a.out) or {"cond": a.cond, "items": {}}
    data.update({"cond": a.cond, "runs": a.runs, "max_tokens": a.max_tokens,
                 "system_prefix": {"name": os.path.basename(a.system_prefix_file),
                                   "sha256": hashlib.sha256(open(a.system_prefix_file, "rb").read()).hexdigest()},
                 "scenarios_sha256": hashlib.sha256(open(a.scenarios, "rb").read()).hexdigest(),
                 "tools": [t["name"] for t in TOOLS]})
    key = os.environ.get("STRATA_API_KEY", "")
    todo = [(s, r) for r in range(1, a.runs + 1) for s in scs
            if (data["items"].get("%s#%d" % (s["id"], r)) or {}).get("status") != 200]
    print("[run] %s: %d requests (jobs %d)" % (a.cond, len(todo), a.jobs), flush=True)

    def one(item):
        sc, r = item
        body = {"model": "eval", "max_tokens": a.max_tokens, "stream": True, "system": system, "tools": TOOLS,
                "messages": build_messages(sc, fixtures)}
        res = stream_ask(a.base, key, body)
        k = "%s#%d" % (sc["id"], r)
        rec = {"scenario": sc["id"], "run": r, **res}
        if res.get("status") == 200 and "error" not in res:
            rec["metrics"] = measure(res["answer"], res["thinking"])
        else:
            rec["status"] = res.get("status") if "error" not in res else "error"
        with LOCK:
            data["items"][k] = rec
            save_json(a.out, data)
        m = rec.get("metrics")
        print("  %-22s run %d  in %s out %s  %.1f tok/s  %s  %s" % (
            sc["id"], r, rec.get("input_tokens"), rec.get("output_tokens"), rec.get("tok_per_s") or 0, rec.get("stop"),
            "ERROR %s" % str(rec.get("error"))[:120] if not m else "answer mix %d (kana %d acc %d han %d) / think mix %d" % (
                m["answer"]["total"], m["answer"]["kana"], m["answer"]["latin_acc"], m["answer"]["han"] + m["answer"]["han_ext"],
                m["thinking"]["total"])), flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        list(ex.map(one, todo))
    save_json(a.out, data)


def cmd_show(a):
    spec = json.load(open(a.scenarios, encoding="utf-8"))
    fixtures = os.path.join(os.path.dirname(os.path.abspath(a.scenarios)), spec["fixtures_dir"])
    sys_chars = len(open(a.system_prefix_file, encoding="utf-8").read())
    tool_chars = len(json.dumps(TOOLS))
    for s in spec["scenarios"]:
        chars = len(json.dumps(build_messages(s, fixtures), ensure_ascii=False))
        print("%-22s files=%-40s msg chars %6d  + system %d + tools %d" % (s["id"], ",".join(f["name"] for f in s["files"]), chars,
                                                                        sys_chars, tool_chars))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "show"):
        p = sub.add_parser(name)
        p.add_argument("--scenarios", default=os.path.join(HERE, "s8_scenarios.json"))
        p.add_argument("--system-prefix-file", default=os.path.join(HERE, "sysprompt", "long-generic.txt"))
        if name == "run":
            p.add_argument("--base", required=True)
            p.add_argument("--cond", required=True)
            p.add_argument("--out", required=True)
            p.add_argument("--runs", type=int, default=3)
            p.add_argument("--jobs", type=int, default=2)
            p.add_argument("--max-tokens", type=int, default=16000)
            p.add_argument("--only")
    a = ap.parse_args()
    {"run": cmd_run, "show": cmd_show}[a.cmd](a)


if __name__ == "__main__":
    main()
