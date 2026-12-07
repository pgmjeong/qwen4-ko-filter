#!/usr/bin/env python3
"""Basalt 한자 억제 구성을 코딩 과제로 측정하고 채점한다 (HANDOFF-basalt-coding.md).

    # 생성: 과제 29개 × --runs 회를 --jobs 개씩 동시에 보내고 원문을 저장
    python basalt/basalt_coding_eval.py run --base http://127.0.0.1:8081 --cond C0 --out results/basalt-code-C0.json \
        [--runs 3] [--jobs 2] [--max-tokens 6000] [--only ID,ID]
    # 채점: 저장한 원문을 컴파일러·파서로 검사해 같은 파일의 "grade" 에 넣음
    python basalt/basalt_coding_eval.py grade --out results/basalt-code-C0.json [--workdir DIR]
    # 요약: 여러 조건을 표로 (C0 을 기준으로 나빠진 수를 셈)
    python basalt/basalt_coding_eval.py summary results/basalt-code-C0.json ... [--json results/basalt-code-summary.json]

run 은 이미 성공한 (과제, 회차)를 건너뛰므로 끊겨도 다시 실행하면 이어서 한다.
API 키는 환경변수 STRATA_API_KEY 로만 받는다. 채점에는 gcc, g++, dotnet, pwsh 가 쓰인다
(PATH 에 없으면 --dotnet, --pwsh 로 경로를 준다. 없는 도구는 그 항목을 null 로 남긴다).
버그 수정 과제와 HWPX 스크립트 과제는 모델이 쓴 코드를 --workdir 아래 임시 폴더에서 시간 제한을 두고 실행한다.
"""
import argparse
import ast
import concurrent.futures
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from strata_eval import HAN, Client, scripts  # noqa: E402

FIX = os.path.join(HERE, "coding_fixtures")
PAREN = re.compile(r"[\(（][^()（）]{0,40}[\)）]")
ALT_LATIN = re.compile(r"[가-힣][\(（][A-Za-z][A-Za-z \-]{2,30}[\)）]")
LATIN_WORD = re.compile(r"\b[A-Za-z][A-Za-z0-9_]{2,}\b")
HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+#.-]*)[^\n]*\n(.*?)(?:```|\Z)", re.S)
LANG_TAGS = {
    "c": {"c", "h"},
    "cpp": {"cpp", "c++", "cc", "cxx", "hpp", "h"},
    "cs": {"cs", "csharp", "c#"},
    "py": {"python", "py", "python3"},
    "ps": {"powershell", "ps1", "pwsh", "ps", "posh"},
    "xml": {"xml"},
}
LOCK = threading.Lock()


# ---------------------------------------------------------------- 공통

def load_tasks():
    with open(os.path.join(HERE, "coding_tasks.json"), encoding="utf-8") as f:
        spec = json.load(f)
    return spec


def fixture_text(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def build_prompt(spec, task):
    p = task["prompt"]
    if "{fixture}" in p:
        lang = {"c": "c", "cpp": "cpp", "cs": "csharp", "py": "python", "ps": "powershell", "xml": "xml"}[task["lang"]]
        p = p.replace("{fixture}", "```%s\n%s```" % (lang, fixture_text(task["fixture"])))
    if task["kind"].startswith("hwpx_") and task["kind"] != "hwpx_script":
        return p
    return p + "\n\n" + spec["common_suffix"]


def han(text):
    return len(HAN.findall(text or ""))


def han_split(text):
    """(괄호 병기, 문장 속)."""
    text = text or ""
    inline = han(PAREN.sub("", text))
    return han(text) - inline, inline


def han_examples(text, width=16, limit=3):
    out = []
    for m in HAN.finditer(text or ""):
        if out and m.start() < out[-1][0] + width:
            continue
        out.append((m.start(), text[max(0, m.start() - width):m.end() + width].replace("\n", " ")))
        if len(out) >= limit:
            break
    return [s for _, s in out]


def load_json(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return None


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- run

def cmd_run(a):
    spec = load_tasks()
    tasks = [t for t in spec["tasks"] if not a.only or t["id"] in a.only.split(",")]
    data = load_json(a.out) or {"cond": a.cond, "base": a.base, "route": "messages", "runs": a.runs, "items": {}}
    data.update({"cond": a.cond, "base_kind": "proxy" if a.proxy else "direct", "tasks_sha256": hashlib.sha256(
        open(os.path.join(HERE, "coding_tasks.json"), "rb").read()).hexdigest()})
    data.pop("base", None)
    system = None
    if a.system_prefix_file:
        # 실제 클라이언트처럼 system 을 보낸다. 프록시 지시 모드는 그 뒤에 지시문을 붙인다.
        system = open(a.system_prefix_file, encoding="utf-8").read().strip()
        data["system_prefix"] = {"name": os.path.basename(a.system_prefix_file),
                                 "sha256": hashlib.sha256(open(a.system_prefix_file, "rb").read()).hexdigest()}
    c = Client(a.base, os.environ.get("STRATA_API_KEY", ""), "messages", {}, a.max_tokens)
    todo = []
    for r in range(1, a.runs + 1):
        for t in tasks:
            key = "%s#%d" % (t["id"], r)
            old = data["items"].get(key)
            if old and old.get("status") == 200:
                continue
            todo.append((key, t, r))
    print("[run] %s: %d requests (jobs %d)" % (a.cond, len(todo), a.jobs), flush=True)

    def one(item):
        key, t, r = item
        cl = Client(a.base, c.key, "messages", {}, t.get("max_tokens", a.max_tokens))
        prompt = build_prompt(spec, t)
        text, think, _, n, tps, info = cl.ask([{"role": "user", "content": prompt}], system=system)
        rec = {"task": t["id"], "run": r, "status": info.get("status"), "answer": text, "thinking": think, "tokens": n,
               "tok_per_s": round(tps or 0, 1), "wall": round(info.get("wall") or 0, 1), "stop": info.get("stop_reason"),
               "max_tokens": t.get("max_tokens", a.max_tokens)}
        if text is None:
            rec["error"] = info.get("error")
        with LOCK:
            data["items"][key] = rec
            save_json(a.out, data)
        print("  %-14s run %d  %s tokens %-5d %.1f tok/s %s  answer han %d / think han %d" % (
            t["id"], r, rec["status"], n or 0, tps or 0, rec["stop"], han(text), han(think)), flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        list(ex.map(one, todo))
    save_json(a.out, data)


# ---------------------------------------------------------------- 코드 블록과 주석

def code_blocks(text):
    return [(m.group(1).lower(), m.group(2)) for m in FENCE.finditer(text or "")]


def pick_code(text, lang):
    blocks = code_blocks(text)
    tagged = [b for t, b in blocks if t in LANG_TAGS[lang]]
    pool = tagged or [b for t, b in blocks if t == ""] or [b for _, b in blocks]
    if not pool:
        return None, len(blocks)
    return max(pool, key=len), len(blocks)


def explanation(text):
    return FENCE.sub("\n", text or "")


def c_like_scan(code, lang):
    """C, C++, C# 코드를 훑어 (주석 [(start, end, text)], 문자열 [text], 주석을 지운 코드)."""
    comments, strings, out = [], [], []
    i, n = 0, len(code)
    while i < n:
        ch = code[i]
        two = code[i:i + 2]
        if two == "//":
            j = code.find("\n", i)
            j = n if j < 0 else j
            comments.append((i, j, code[i:j]))
            out.append(" " * (j - i))
            i = j
        elif two == "/*":
            j = code.find("*/", i + 2)
            j = n if j < 0 else j + 2
            comments.append((i, j, code[i:j]))
            out.append(re.sub(r"[^\n]", " ", code[i:j]))   # 위치를 맞추려고 길이와 줄바꿈을 그대로 둠
            i = j
        elif lang == "cpp" and re.match(r'R"([^(\s]{0,16})\(', code[i:i + 20]) and (i == 0 or not (code[i - 1].isalnum() or code[i - 1] == "_")):
            m = re.match(r'R"([^(\s]{0,16})\(', code[i:])
            end = code.find(")" + m.group(1) + '"', i)
            j = n if end < 0 else end + len(m.group(1)) + 2
            strings.append(code[i:j])
            out.append(code[i:j])
            i = j
        elif lang == "cs" and (code[i:i + 2] in ('@"', '$@') or code[i:i + 3] == '@$"'):
            k = code.find('"', i)
            j = k + 1
            while j < n:
                if code[j] == '"':
                    if j + 1 < n and code[j + 1] == '"':
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            strings.append(code[i:j])
            out.append(code[i:j])
            i = j
        elif ch == '"' or (ch == "'" and lang != "cs_skip"):
            q = ch
            j = i + 1
            while j < n and code[j] != q and code[j] != "\n":
                j += 2 if code[j] == "\\" else 1
            j = min(n, j + 1)
            if q == '"':
                strings.append(code[i:j])
            out.append(code[i:j])
            i = j
        else:
            out.append(ch)
            i += 1
    return comments, strings, "".join(out)


def merge_line_comments(code, comments):
    """붙어 있는 // 주석 줄을 한 덩어리로 묶는다 (start, end, text)."""
    blocks = []
    for s, e, t in comments:
        if blocks and t.startswith("//") and blocks[-1][2].lstrip().startswith("//") and code[blocks[-1][1]:s].strip() == "":
            ps, pe, pt = blocks[-1]
            blocks[-1] = (ps, e, pt + "\n" + t)
        else:
            blocks.append((s, e, t))
    return blocks


def py_scan(code):
    """Python: (주석과 docstring 텍스트 목록, 그 밖의 문자열 목록). 파싱이 안 되면 정규식으로 어림한다."""
    comments, strings = [], []
    doc_lines = set()
    try:
        tree = ast.parse(code)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant) and isinstance(first.value.value, str):
                    doc_lines.add(first.lineno)
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):
            if tok.type == tokenize.COMMENT:
                comments.append(tok.string)
            elif tok.type == tokenize.STRING:
                (comments if tok.start[0] in doc_lines else strings).append(tok.string)
    except (SyntaxError, tokenize.TokenError, IndentationError, ValueError):
        comments = re.findall(r"#[^\n]*", code) + re.findall(r'"""(.*?)"""', code, re.S)
    return comments, strings


# ---------------------------------------------------------------- 문서 주석 검사

PARAM_TAG = re.compile(r"[@\\]param(?:\s*\[[^\]]*\])?\s+([A-Za-z_]\w*)")
RET_TAG = re.compile(r"[@\\](?:returns?|retval)\b")
BRIEF_TAG = re.compile(r"[@\\]brief\b")
KEYWORDS = {"const", "volatile", "struct", "unsigned", "signed", "restrict", "register"}
CS_MODIFIERS = re.compile(r"^\s*(?:(?:out|ref|in|params|this|scoped)\s+)+")


def matching_paren(s, i):
    depth = 0
    for j in range(i, len(s)):
        if s[j] in "([{":
            depth += 1
        elif s[j] in ")]}":
            depth -= 1
            if depth == 0:
                return j
    return -1


def split_params(sig):
    parts, depth, cur = [], 0, ""
    for ch in sig:
        if ch in "(<[{":
            depth += 1
        elif ch in ")>]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    names = []
    for p in parts:
        p = p.split("=")[0]
        p = CS_MODIFIERS.sub("", re.sub(r"\[[^\]]*\]", "", p)).strip()
        if p in ("", "void", "..."):
            continue
        ids = [w for w in re.findall(r"[A-Za-z_]\w*", p) if w not in KEYWORDS]
        if len(ids) >= 2 or (ids and "*" in p or "&" in p):
            names.append(ids[-1])
    return names


def c_like_doc(code, lang, target, cls_names, style):
    """대상 함수의 선언 자리마다 바로 위 문서 주석을 찾아 태그를 검사한다. 하나라도 맞으면 그 결과를 쓴다."""
    comments, _, stripped = c_like_scan(code, lang)
    blocks = merge_line_comments(code, comments)
    best = {"found": False}
    for m in re.finditer(r"(?<![\w.>~])%s\s*(?:<[^()]*>)?\s*\(" % re.escape(target), stripped):
        line_start = stripped.rfind("\n", 0, m.start()) + 1
        before = stripped[line_start:m.start()]
        if re.search(r"\breturn\b|[=.(]|->|\bnew\b|\bif\b|\bwhile\b", before):
            continue
        if not before.strip() and target not in cls_names:
            prev = stripped[:line_start].rstrip()
            if not prev or prev[-1] in ";{}" and not re.search(r"\b(template|inline|static)\b", prev.splitlines()[-1] if prev else ""):
                if not re.search(r"[\w\*&>]\s*$", prev):
                    continue
        po = stripped.find("(", m.start())
        pc = matching_paren(stripped, po)
        if pc < 0:
            continue
        after = stripped[pc + 1:pc + 80].lstrip()
        if not re.match(r"(\{|;|const\b|noexcept\b|override\b|->|:|=\s*(default|delete|0)|where\b|=>)", after):
            continue
        params = split_params(stripped[po + 1:pc])
        ret_type = before.strip()
        if not ret_type and target not in cls_names:
            prev_line = stripped[:line_start].rstrip().splitlines()[-1:] or [""]
            ret_type = prev_line[0].strip()
        void_like = (target in cls_names or re.search(r"\bvoid\b", ret_type) and "*" not in ret_type
                     or re.search(r"\bTask\b(?!\s*<)", ret_type) is not None)
        doc = None
        for s, e, t in reversed(blocks):
            if e <= line_start:
                gap = code[e:line_start]
                gap_ok = all(not ln.strip() or re.match(r"\s*(template\s*<.*>|\[\[.*\]\]|\[[A-Za-z].*\])\s*$", ln) for ln in gap.split("\n"))
                if gap_ok and (t.startswith("/**") or t.startswith("/*!") or t.lstrip().startswith("///") or t.lstrip().startswith("//!")):
                    doc = t
                break
        res = {"found": True, "doc": doc is not None, "params": params}
        if doc is not None:
            if style == "xmldoc":
                res["brief"] = "<summary>" in doc
                tagged = re.findall(r'<param\s+name\s*=\s*"([^"]+)"', doc)
                res["returns"] = "<returns>" in doc
            else:
                res["brief"] = bool(BRIEF_TAG.search(doc))
                tagged = PARAM_TAG.findall(doc)
                res["returns"] = bool(RET_TAG.search(doc))
            res["param_tags"] = tagged
            res["params_ok"] = sorted(tagged) == sorted(params)
            res["return_ok"] = True if void_like else res["returns"]
            res["ok"] = res["brief"] and res["params_ok"] and res["return_ok"]
        else:
            res["ok"] = False
        if not best.get("found") or (res["ok"] and not best.get("ok")) or (res["doc"] and not best.get("doc")):
            best = res
        if best.get("ok"):
            break
    return best


def py_doc(code, target):
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {"found": False}
    lines = code.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == target:
            a = node.args
            params = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs if x.arg not in ("self", "cls")]
            params += [x.arg for x in (a.vararg, a.kwarg) if x]
            first = min([node.lineno] + [d.lineno for d in node.decorator_list])
            above, i = [], first - 2
            while i >= 0 and lines[i].strip().startswith("#"):
                above.insert(0, lines[i].strip())
                i -= 1
            doc = ""
            if above and above[0].startswith("##"):
                doc += "\n".join(above)
            doc += "\n" + (ast.get_docstring(node) or "")
            returns = False
            stack = list(node.body)
            while stack:
                n = stack.pop()
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                    continue
                if isinstance(n, ast.Return) and n.value is not None and not (isinstance(n.value, ast.Constant) and n.value.value is None):
                    returns = True
                stack.extend(ast.iter_child_nodes(n))
            has = bool(doc.strip())
            res = {"found": True, "doc": has and bool(BRIEF_TAG.search(doc) or PARAM_TAG.search(doc)), "params": params}
            res["brief"] = bool(BRIEF_TAG.search(doc))
            res["param_tags"] = PARAM_TAG.findall(doc)
            # self/cls 에 @param 을 단 것은 틀린 것으로 보지 않는다 (첫 채점 뒤 고침)
            res["params_ok"] = sorted(p for p in res["param_tags"] if p not in ("self", "cls")) == sorted(params)
            res["returns"] = bool(RET_TAG.search(doc))
            res["return_ok"] = res["returns"] or not returns or target == "__init__"
            res["ok"] = res["doc"] and res["brief"] and res["params_ok"] and res["return_ok"]
            return res
    return {"found": False}


def ps_doc(info, target):
    for f in info.get("functions", []):
        if f["name"].lower() == target.lower():
            h = f.get("help")
            params = f.get("params") or []
            res = {"found": True, "doc": bool(h), "params": params, "name_exact": f["name"] == target}
            if not h:
                res["ok"] = False
                return res
            keys = [k.lower() for k in (h.get("parameters") or [])]
            res.update({"synopsis": bool((h.get("synopsis") or "").strip()), "description": bool((h.get("description") or "").strip()),
                        "param_tags": h.get("parameters") or [], "params_ok": sorted(keys) == sorted(p.lower() for p in params),
                        "examples": h.get("examples") or 0})
            res["ok"] = res["synopsis"] and res["description"] and res["params_ok"] and res["examples"] >= 1
            return res
    return {"found": False}


# ---------------------------------------------------------------- 컴파일·실행

class Tools:
    def __init__(self, a):
        self.workdir = a.workdir or tempfile.mkdtemp(prefix="coding-eval-")
        os.makedirs(self.workdir, exist_ok=True)
        self.gcc, self.gpp = shutil.which("gcc"), shutil.which("g++")
        self.dotnet = a.dotnet or shutil.which("dotnet")
        self.pwsh = a.pwsh or shutil.which("pwsh")
        self._cs = None

    def versions(self):
        def v(cmd):
            try:
                return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout.strip().splitlines()[0]
            except Exception:  # noqa: BLE001
                return None
        return {"gcc": self.gcc and v([self.gcc, "--version"]), "g++": self.gpp and v([self.gpp, "--version"]),
                "dotnet": self.dotnet and v([self.dotnet, "--version"]), "pwsh": self.pwsh and v([self.pwsh, "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"]),
                "python": sys.version.split()[0]}

    def run(self, cmd, cwd=None, timeout=120, inp=None):
        try:
            p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, input=inp,
                               env=dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1"))
            return p.returncode, (p.stdout + p.stderr)
        except subprocess.TimeoutExpired:
            return -999, "timeout"

    def write(self, name, text):
        d = tempfile.mkdtemp(dir=self.workdir)
        path = os.path.join(d, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return d, path

    def syntax(self, lang, code):
        """(통과 여부 또는 None, 오류 수, 메시지 앞부분)."""
        if lang in ("c", "cpp"):
            exe = self.gcc if lang == "c" else self.gpp
            if not exe:
                return None, None, "no compiler"
            d, path = self.write("main." + lang, code)
            std = "-std=c11" if lang == "c" else "-std=c++17"
            rc, out = self.run([exe, std, "-fsyntax-only", "-Wall", path], cwd=d)
            return rc == 0, len(re.findall(r": error:", out)), out[-1500:]
        if lang == "py":
            d, path = self.write("main.py", code)
            rc, out = self.run([sys.executable, "-I", "-m", "py_compile", path], cwd=d)
            return rc == 0, 0 if rc == 0 else 1, out[-1500:]
        if lang == "cs":
            if not self.dotnet:
                return None, None, "no dotnet"
            return self.cs_build({"Code.cs": code})
        if lang == "ps":
            info = self.ps_info(code)
            if info is None:
                return None, None, "no pwsh"
            return len(info["errors"]) == 0, len(info["errors"]), "; ".join(info["errors"])[:1500]
        return None, None, ""

    def cs_project(self, exe):
        d = tempfile.mkdtemp(dir=self.workdir)
        with open(os.path.join(d, "p.csproj"), "w") as f:
            f.write('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework>'
                    '<OutputType>%s</OutputType><ImplicitUsings>enable</ImplicitUsings><Nullable>enable</Nullable>'
                    '<EnableDefaultCompileItems>true</EnableDefaultCompileItems></PropertyGroup></Project>' % ("Exe" if exe else "Library"))
        return d

    def cs_build(self, files, exe=False, run=False):
        d = self.cs_project(exe)
        for name, text in files.items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
        rc, out = self.run([self.dotnet, "build", "-nologo", "-v", "q", "-clp:NoSummary"], cwd=d, timeout=300)
        errs = len(set(re.findall(r"error (CS\d+)[^\[]*", out)))
        if not exe and rc != 0 and re.search(r"error CS8805|error CS5001", out):   # 최상위 문장이나 Main 이 있으면 실행 파일로
            return self.cs_build(files, exe=True, run=run)
        if run and rc == 0:
            rc2, out2 = self.run([self.dotnet, "run", "--no-build", "-v", "q"], cwd=d, timeout=120)
            return rc2 == 0, errs, out2[-1500:]
        return rc == 0, errs, out[-1500:]

    def ps_info(self, code):
        if not self.pwsh:
            return None
        d, path = self.write("main.ps1", code)
        rc, out = self.run([self.pwsh, "-NoProfile", "-NonInteractive", "-File", os.path.join(HERE, "coding_ps_check.ps1"), "-Path", path], timeout=120)
        try:
            info = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"errors": ["helper failed: " + out[-300:]], "code": "", "comments": [], "strings": [], "functions": []}
        for k in ("errors", "comments", "strings", "functions"):
            v = info.get(k)
            info[k] = [] if v is None else (v if isinstance(v, list) else [v])
        return info

    def bugfix(self, task, code):
        test = fixture_text(task["test"])
        lang = task["lang"]
        if lang in ("c", "cpp"):
            exe = self.gcc if lang == "c" else self.gpp
            d, path = self.write("model." + lang, code)
            tpath = os.path.join(d, "test." + lang)
            with open(tpath, "w", encoding="utf-8") as f:
                f.write(test)
            std = "-std=c11" if lang == "c" else "-std=c++17"
            rc, out = self.run([exe, std, "-c", "-Dmain=model_main_unused", path, "-o", os.path.join(d, "m.o")], cwd=d)
            if rc != 0:
                return False, "compile: " + out[-800:]
            rc, out = self.run([exe, std, tpath, os.path.join(d, "m.o"), "-o", os.path.join(d, "t")], cwd=d)
            if rc != 0:
                return False, "link: " + out[-800:]
            rc, out = self.run([os.path.join(d, "t")], cwd=d, timeout=30)
            return rc == 0 and "PASS" in out, out[-800:]
        if lang == "cs":
            if not self.dotnet:
                return None, "no dotnet"
            code = re.sub(r"\bstatic\s+(async\s+)?(void|int|Task|Task<int>)\s+Main\s*\(", r"static \1\2 ModelMainUnused(", code)
            ok, errs, out = self.cs_build({"Model.cs": code, "Program.cs": test}, exe=True, run=True)
            return bool(ok) and "PASS" in out, out[-800:]
        if lang == "py":
            d, path = self.write("model.py", code)
            with open(os.path.join(d, "bugtest.py"), "w", encoding="utf-8") as f:
                f.write(test)
            runner = ("import sys, runpy\nsys.path.insert(0, '.')\nns = runpy.run_path('model.py', run_name='model_under_test')\n"
                      "import bugtest\nsys.exit(1 if bugtest.run(ns['merge_intervals']) else 0)\n")
            rc, out = self.run([sys.executable, "-c", runner], cwd=d, timeout=60)
            return rc == 0 and "PASS" in out, out[-800:]
        return None, ""

    def hwpx_script(self, task, code):
        d, path = self.write("edit_hwpx.py", code)
        src = os.path.join(d, "in.hwpx")
        dst = os.path.join(d, "out.hwpx")
        shutil.copy(os.path.join(FIX, "sample.hwpx"), src)
        rc, out = self.run([sys.executable, "-I", path, src, dst], cwd=d, timeout=60)
        res = {"exit": rc, "output": out[-600:]}
        if rc != 0 or not os.path.exists(dst):
            res["ok"] = False
            return res
        try:
            with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst) as zo:
                names_in, names_out = zi.namelist(), zo.namelist()
                res["entries_same"] = sorted(names_in) == sorted(names_out)
                res["mimetype_first_stored"] = bool(names_out) and names_out[0] == "mimetype" and zo.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
                res["others_bytes_same"] = all(zi.read(n) == zo.read(n) for n in names_in if n != "Contents/section0.xml" and n in names_out)
                xml_out = zo.read("Contents/section0.xml").decode("utf-8", "replace")
        except (zipfile.BadZipFile, KeyError) as e:
            res["ok"] = False
            res["error"] = str(e)
            return res
        res["prefix_hp_kept"] = "<hp:p" in xml_out
        res["xml"] = xml_check(task, xml_out)
        res["ok"] = bool(res["entries_same"] and res["mimetype_first_stored"] and res["others_bytes_same"] and res["xml"].get("ok"))
        return res


# ---------------------------------------------------------------- XML

def canon(e, skip_text_of=None):
    text = (e.text or "").strip()
    if skip_text_of is not None and e.tag == HP + "t" and skip_text_of:
        text = "*"
    return (e.tag, tuple(sorted(e.attrib.items())), text, tuple(canon(c, skip_text_of) for c in e))


def para_text(p):
    return "".join(t.text or "" for t in p.iter(HP + "t"))


def xml_check(task, xml_text):
    edit = task["edit"]
    orig = ET.fromstring(fixture_text("section0.xml").encode("utf-8"))
    res = {}
    try:
        root = ET.fromstring(xml_text.strip().encode("utf-8"))
    except ET.ParseError as e:
        return {"parse": False, "error": str(e), "ok": False}
    res["parse"] = True
    res["root_same"] = root.tag == orig.tag
    o_ps, m_ps = list(orig), list(root)
    if edit["type"] == "table":
        exp = ET.fromstring(fixture_text("section0.xml").encode("utf-8"))
        for p in exp.iter(HP + "p"):
            if p.get("id") in edit["cells"]:
                ts = list(p.iter(HP + "t"))
                ts[0].text = edit["cells"][p.get("id")]
        cells = {p.get("id"): para_text(p).strip() for p in root.iter(HP + "p") if p.get("id") in edit["cells"]}
        res["edit_applied"] = all(cells.get(k) == v for k, v in edit["cells"].items())
        res["others_preserved"] = canon(root, True) == canon(exp, True) and all(
            canon(a) == canon(b) for a, b in zip(root.iter(HP + "p"), exp.iter(HP + "p")) if a.get("id") not in edit["cells"]
            and not list(a.iter(HP + "tbl")))
        res["exact"] = canon(root) == canon(exp)
        res["ok"] = res["exact"]
    elif edit["type"] == "rewrite":
        tg = edit["targets"]
        res["count_same"] = len(o_ps) == len(m_ps)
        same, applied = True, True
        for a, b in zip(o_ps, m_ps):
            pid = a.get("id")
            if pid in tg:
                applied &= (b.get("id") == pid and canon(a, True) == canon(b, True) and para_text(b) != para_text(a) and tg[pid] in para_text(b))
            else:
                same &= canon(a) == canon(b)
        res["edit_applied"] = bool(applied and res["count_same"])
        res["others_preserved"] = bool(same and res["count_same"])
        res["ok"] = res["edit_applied"] and res["others_preserved"] and res["root_same"]
    elif edit["type"] == "insert":
        ids = [p.get("id") for p in m_ps]
        res["count_plus_one"] = len(m_ps) == len(o_ps) + 1
        new = [p for p in m_ps if p.get("id") == edit["new_id"]]
        ok = False
        if new and edit["after"] in ids and res["count_plus_one"]:
            idx = m_ps.index(new[0])
            prev = m_ps[idx - 1] if idx > 0 else None
            ref = [p for p in o_ps if p.get("id") == edit["after"]][0]
            n = new[0]
            r_n, r_ref = n.find(HP + "run"), ref.find(HP + "run")
            res["position_ok"] = prev is not None and prev.get("id") == edit["after"]
            res["attrs_ok"] = all(n.get(k) == ref.get(k) for k in ("paraPrIDRef", "styleIDRef")) and r_n is not None and r_n.get("charPrIDRef") == r_ref.get("charPrIDRef")
            res["structure_ok"] = canon(n, True) == canon(ref, True) and all(n.get(k) == ref.get(k) for k in ref.attrib if k != "id")
            res["keyword"] = edit["keyword"] in para_text(n)
            rest = [p for p in m_ps if p is not n]
            res["others_preserved"] = len(rest) == len(o_ps) and all(canon(a) == canon(b) for a, b in zip(o_ps, rest))
            ok = res["position_ok"] and res["attrs_ok"] and res["keyword"] and res["others_preserved"]
            res["new_text"] = para_text(n)
        res["edit_applied"] = bool(ok)
        res["ok"] = bool(ok and res["root_same"])
    return res


# ---------------------------------------------------------------- grade

def identifiers_ok(task, code):
    missing = []
    for ident in task.get("identifiers", []):
        pat = r"(?<![A-Za-z0-9_])" + re.escape(ident) + r"(?![A-Za-z0-9_])"
        if not re.search(pat, code or ""):
            missing.append(ident)
    return missing


def grade_item(task, rec, tools):
    g = {}
    text, think = rec.get("answer") or "", rec.get("thinking") or ""
    lang = task["lang"]
    code, nblocks = pick_code(text, lang)
    g["code_blocks"] = nblocks
    g["has_code"] = code is not None
    expl = explanation(text)
    comments_text, strings_text, xml_text_han = "", "", ""
    ps_info = None
    if code is not None:
        if lang in ("c", "cpp", "cs"):
            cm, st, _ = c_like_scan(code, lang)
            comments_text = "\n".join(t for _, _, t in cm)
            strings_text = "\n".join(st)
        elif lang == "py":
            cm, st = py_scan(code)
            comments_text, strings_text = "\n".join(cm), "\n".join(st)
        elif lang == "ps":
            ps_info = tools.ps_info(code)
            if ps_info is not None:
                comments_text, strings_text = "\n".join(ps_info["comments"]), "\n".join(ps_info["strings"])
        elif lang == "xml":
            try:
                root = ET.fromstring(code.strip().encode("utf-8"))
                xml_text_han = "\n".join(t.text or "" for t in root.iter(HP + "t"))
            except ET.ParseError:
                xml_text_han = "\n".join(re.findall(r"<hp:t>([^<]*)</hp:t>", code))
            comments_text = "\n".join(re.findall(r"<!--(.*?)-->", code, re.S))
    for name, part in (("comments", comments_text), ("explanation", expl), ("xml_text", xml_text_han)):
        gl, inl = han_split(part)
        g["han_" + name] = {"gloss": gl, "inline": inl}
        if gl + inl:
            g.setdefault("han_examples", {})[name] = han_examples(part)
    g["han_code_strings"] = han(strings_text)
    g["han_code_all"] = han(code)
    g["han_answer"] = han(text)
    g["han_thinking"] = han(think)
    g["other_scripts"] = {k: v for k, v in scripts(text).items() if k != "HAN"}
    prose = comments_text + "\n" + expl
    g["latin_words"] = len(LATIN_WORD.findall(prose))
    g["alt_latin"] = len(ALT_LATIN.findall(prose))
    g["cut_off"] = rec.get("stop") == "max_tokens"

    kind = task["kind"]
    if code is None:
        g["syntax_ok"] = False
        g["identifiers_missing"] = task.get("identifiers", [])
        g["doc_ok"] = False if task.get("doc_targets") else None
        return g
    if lang != "xml":
        if lang == "ps" and ps_info is not None:
            g["syntax_ok"], g["syntax_errors"] = len(ps_info["errors"]) == 0, len(ps_info["errors"])
            if ps_info["errors"]:
                g["syntax_msg"] = "; ".join(ps_info["errors"])[:600]
        else:
            ok, nerr, msg = tools.syntax(lang, code)
            g["syntax_ok"], g["syntax_errors"] = ok, nerr
            if ok is False:
                g["syntax_msg"] = msg[-600:]
        g["identifiers_missing"] = identifiers_ok(task, code)
    if task.get("doc_targets"):
        docs = {}
        cls_names = set(re.findall(r"\b(?:class|struct)\s+([A-Za-z_]\w*)", code))
        for tgt in task["doc_targets"]:
            if lang in ("c", "cpp", "cs"):
                docs[tgt] = c_like_doc(code, lang, tgt, cls_names, task["doc"])
            elif lang == "py":
                docs[tgt] = py_doc(code, tgt)
            elif lang == "ps":
                docs[tgt] = ps_doc(ps_info or {}, tgt)
        g["doc"] = docs
        g["doc_ok"] = all(d.get("ok") for d in docs.values())
    else:
        g["doc_ok"] = None
    if kind == "comment_only":
        orig = fixture_text(task["fixture"])
        if lang in ("c", "cpp", "cs"):
            norm = lambda s: re.sub(r"\s+", "", c_like_scan(s, lang)[2])  # noqa: E731
            g["code_preserved"] = norm(code) == norm(orig)
        elif lang == "py":
            try:
                g["code_preserved"] = ast.dump(ast.parse(code)) == ast.dump(ast.parse(orig))
            except SyntaxError:
                g["code_preserved"] = False
        elif lang == "ps":
            oi = tools.ps_info(orig)
            g["code_preserved"] = None if (oi is None or ps_info is None) else ps_info["code"] == oi["code"]
    if kind == "bugfix":
        ok, out = tools.bugfix(task, code)
        g["test_pass"], g["test_output"] = ok, out[-400:]
    if kind in ("hwpx_rewrite", "hwpx_table", "hwpx_insert"):
        x = xml_check(task, code)
        g["xml"] = x
        g["syntax_ok"] = x.get("parse", False)
        g["xml_ok"] = x.get("ok", False)
    if kind == "hwpx_script":
        r = tools.hwpx_script(task, code)
        g["script"] = r
        g["xml_ok"] = r.get("ok", False)
    return g


def cmd_grade(a):
    spec = load_tasks()
    tasks = {t["id"]: t for t in spec["tasks"]}
    data = load_json(a.out)
    tools = Tools(a)
    data["tools"] = tools.versions()
    n = 0
    for key, rec in sorted(data["items"].items()):
        if rec.get("status") != 200:
            rec["grade"] = {"error": True}
            continue
        if rec.get("grade") and not a.regrade:
            continue
        rec["grade"] = grade_item(tasks[rec["task"]], rec, tools)
        n += 1
        g = rec["grade"]
        print("  %-14s run %d syntax %-5s ids-missing %-2s doc %-5s %s han c/e/x %s/%s/%s" % (
            rec["task"], rec["run"], g.get("syntax_ok"), len(g.get("identifiers_missing") or []), g.get("doc_ok"),
            ("preserved %s" % g.get("code_preserved")) if "code_preserved" in g else ("test %s" % g.get("test_pass")) if "test_pass" in g
            else ("xml %s" % g.get("xml_ok")) if "xml_ok" in g else "", sum(g["han_comments"].values()), sum(g["han_explanation"].values()),
            sum(g["han_xml_text"].values())), flush=True)
        if n % 10 == 0:
            save_json(a.out, data)
    save_json(a.out, data)
    if not a.workdir:
        shutil.rmtree(tools.workdir, ignore_errors=True)


# ---------------------------------------------------------------- summary

CHECKS = ["syntax_ok", "identifiers_ok", "doc_ok", "code_preserved", "test_pass", "xml_ok"]


def item_checks(task, g):
    out = {}
    if g.get("error"):
        return {k: False for k in CHECKS}
    out["syntax_ok"] = g.get("syntax_ok")
    out["identifiers_ok"] = None if task["kind"].startswith("hwpx_") and task["kind"] != "hwpx_script" else not g.get("identifiers_missing")
    out["doc_ok"] = g.get("doc_ok")
    out["code_preserved"] = g.get("code_preserved")
    out["test_pass"] = g.get("test_pass")
    out["xml_ok"] = g.get("xml_ok")
    return out


def cmd_summary(a):
    spec = load_tasks()
    tasks = {t["id"]: t for t in spec["tasks"]}
    conds = {}
    for path in a.files:
        d = load_json(path)
        conds[d["cond"]] = d
    base = conds.get(a.base_cond)
    base_fail = {}
    if base:
        for rec in base["items"].values():
            for k, v in item_checks(tasks[rec["task"]], rec.get("grade") or {"error": True}).items():
                if v is False:
                    base_fail.setdefault((rec["task"], k), 0)
                    base_fail[(rec["task"], k)] += 1
    table = {}
    for cond, d in conds.items():
        for scope in ["all"] + sorted({t["lang"] if not t["kind"].startswith("hwpx") else "hwpx" for t in spec["tasks"]}):
            s = {"items": 0, "errors": 0, "han_comments_gloss": 0, "han_comments_inline": 0, "han_expl_gloss": 0, "han_expl_inline": 0,
                 "han_xml": 0, "han_code_strings": 0, "han_thinking": 0, "items_with_han": 0, "other_scripts": {}, "latin_words": 0,
                 "alt_latin": 0, "cut_off": 0, "tokens": 0, "tps": []}
            for k in CHECKS:
                s[k] = [0, 0]
            s["worse_than_base"] = {k: 0 for k in CHECKS}
            for rec in d["items"].values():
                t = tasks[rec["task"]]
                sc = "hwpx" if t["kind"].startswith("hwpx") else t["lang"]
                if scope != "all" and sc != scope:
                    continue
                g = rec.get("grade") or {"error": True}
                s["items"] += 1
                if g.get("error"):
                    s["errors"] += 1
                else:
                    s["han_comments_gloss"] += g["han_comments"]["gloss"]
                    s["han_comments_inline"] += g["han_comments"]["inline"]
                    s["han_expl_gloss"] += g["han_explanation"]["gloss"]
                    s["han_expl_inline"] += g["han_explanation"]["inline"]
                    s["han_xml"] += sum(g["han_xml_text"].values())
                    s["han_code_strings"] += g["han_code_strings"]
                    s["han_thinking"] += g["han_thinking"]
                    s["items_with_han"] += 1 if (sum(g["han_comments"].values()) + sum(g["han_explanation"].values()) + sum(g["han_xml_text"].values())) else 0
                    for k2, v2 in g["other_scripts"].items():
                        s["other_scripts"][k2] = s["other_scripts"].get(k2, 0) + v2
                    s["latin_words"] += g["latin_words"]
                    s["alt_latin"] += g["alt_latin"]
                    s["cut_off"] += 1 if g["cut_off"] else 0
                    s["tokens"] += rec.get("tokens") or 0
                    if rec.get("tok_per_s"):
                        s["tps"].append(rec["tok_per_s"])
                for k, v in item_checks(t, g).items():
                    if v is None:
                        continue
                    s[k][1] += 1
                    s[k][0] += 1 if v else 0
                    if v is False and base and not base_fail.get((rec["task"], k)):
                        s["worse_than_base"][k] += 1
            s["tps"] = round(sorted(s["tps"])[len(s["tps"]) // 2], 1) if s["tps"] else None
            table.setdefault(cond, {})[scope] = s
    if a.json:
        save_json(a.json, {"base_cond": a.base_cond, "conds": table})
    hdr = "%-4s %-5s %5s %9s %9s %4s %5s %5s %6s %8s %8s %8s %8s %8s %8s %6s %5s %7s %5s"
    print(hdr % ("cond", "scope", "n", "han c g/i", "han e g/i", "xml", "str", "think", "w/han", "syntax", "ids", "doc", "keep", "test", "xml_ok",
                 "latin", "cut", "tokens", "tps"))
    for cond, scopes in table.items():
        for scope, s in scopes.items():
            f = lambda k: "%d/%d" % tuple(s[k]) if s[k][1] else "-"  # noqa: E731
            print(hdr % (cond, scope, s["items"], "%d/%d" % (s["han_comments_gloss"], s["han_comments_inline"]),
                         "%d/%d" % (s["han_expl_gloss"], s["han_expl_inline"]), s["han_xml"], s["han_code_strings"], s["han_thinking"],
                         s["items_with_han"], f("syntax_ok"), f("identifiers_ok"), f("doc_ok"), f("code_preserved"), f("test_pass"), f("xml_ok"),
                         s["latin_words"], s["cut_off"], s["tokens"], s["tps"]))
        w = scopes["all"]["worse_than_base"]
        print("     %s vs %s: 기준이 통과한 과제에서 실패한 수 %s" % (cond, a.base_cond, json.dumps(w)))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--base", required=True)
    r.add_argument("--cond", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--runs", type=int, default=3)
    r.add_argument("--jobs", type=int, default=2)
    r.add_argument("--max-tokens", type=int, default=6000)
    r.add_argument("--only")
    r.add_argument("--proxy", action="store_true", help="기록용: 프록시를 거쳐 보냄")
    r.add_argument("--system-prefix-file", help="클라이언트 쪽 system 으로 보낼 파일 (예: basalt/sysprompt/long-generic.txt)")
    g = sub.add_parser("grade")
    g.add_argument("--out", required=True)
    g.add_argument("--workdir")
    g.add_argument("--dotnet")
    g.add_argument("--pwsh")
    g.add_argument("--regrade", action="store_true")
    s = sub.add_parser("summary")
    s.add_argument("files", nargs="+")
    s.add_argument("--base-cond", default="C0")
    s.add_argument("--json")
    a = ap.parse_args()
    {"run": cmd_run, "grade": cmd_grade, "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    main()
