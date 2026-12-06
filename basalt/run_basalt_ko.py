#!/usr/bin/env python3
"""한자 억제 프록시와 Basalt 서버를 함께 띄운다. 표준 라이브러리만 쓴다.

    python run_basalt_ko.py [--listen-port 8090] [--upstream-port 8080] [--cwd BASALT폴더] -- basalt serve --config basalt_config.json

- 프록시는 --listen-port 에서 받고, Basalt 서버(--upstream-port)로 넘긴다. Basalt 의 설정은 건드리지 않는다.
  클라이언트는 프록시 포트로 접속해야 필터가 걸린다. Basalt 포트로 직접 접속하면 필터가 없다.
- "--" 뒤는 평소에 Basalt 를 띄우던 명령이다. 생략하면 프록시만 띄운다 (Basalt 는 따로 떠 있어야 함).
- Basalt 가 끝나면(정상 종료, 오류, Ctrl+C) 프록시도 함께 끝낸다.

프록시가 하는 일 (KO_MODE):
  system (기본)  logit_bias 없이 시스템 프롬프트 뒤에 한자 억제 지시(sysprompt/S6.txt)만 붙인다.
                 Basalt 를 --parallel 로 띄워도 된다. 원본 팩에서도 코딩 과제의 답변 한자가 0 이었다.
  bias           금지 목록(logit_bias)을 붙인다. 한자가 0 이 되지만 Basalt 를 --parallel 로 띄우면 HTTP 400.
  both           둘 다. --parallel 에서는 쓸 수 없다.

환경변수:
  KO_FILTER=0            프록시 없이 Basalt 만 띄운다.
  KO_MODE=...            system (기본), bias, both.
  KO_SYSTEM_FILE=...     붙일 지시 파일. 기본 sysprompt/S6.txt.
  KO_MESSAGES_MODE=...   (bias, both) /v1/messages 처리 방식. 기본 translate (Basalt 0.6.2 는 /v1/messages 의 logit_bias 를 무시함).
  KO_BIAS_FORMAT=...     (bias, both) logit_bias 형식. 기본 object (Basalt 0.6.2 는 쌍 배열 형식을 400 으로 거부함).
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def find_proxy():
    for p in (os.path.join(HERE, "ko_filter_proxy.py"), os.path.join(os.path.dirname(HERE), "ko_filter_proxy.py")):
        if os.path.isfile(p):
            return p
    sys.exit("오류: ko_filter_proxy.py 를 찾지 못했습니다 (%s 또는 그 상위 폴더)." % HERE)


def main():
    argv = sys.argv[1:]
    cmd = []
    if "--" in argv:
        i = argv.index("--")
        argv, cmd = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description="Basalt + 한자 억제 프록시 실행기")
    ap.add_argument("--ids-file", default=os.path.join(HERE, "qwen38-flash-next.foreign.ids.json"))
    ap.add_argument("--system-file", default=os.environ.get("KO_SYSTEM_FILE") or os.path.join(HERE, "sysprompt", "S6.txt"))
    ap.add_argument("--listen-host", default="127.0.0.1")
    ap.add_argument("--listen-port", type=int, default=8090)
    ap.add_argument("--upstream-host", default="127.0.0.1")
    ap.add_argument("--upstream-port", type=int, default=8080)
    ap.add_argument("--cwd", help="Basalt 명령을 실행할 폴더")
    args = ap.parse_args(argv)

    if os.environ.get("KO_FILTER", "1") == "0":
        if not cmd:
            sys.exit("오류: KO_FILTER=0 인데 실행할 Basalt 명령이 없습니다.")
        print("[ko-filter] KO_FILTER=0: 한자 필터 없이 Basalt 만 띄웁니다.", flush=True)
        return subprocess.run(cmd, cwd=args.cwd).returncode

    if args.listen_port == args.upstream_port and args.listen_host == args.upstream_host:
        sys.exit("오류: 프록시 포트와 Basalt 포트가 같습니다 (%d)." % args.listen_port)
    mode = (os.environ.get("KO_MODE") or "system").lower()
    if mode not in ("system", "bias", "both"):
        sys.exit("오류: KO_MODE 는 system, bias, both 중 하나여야 합니다 (지금 값: %s)." % mode)
    proxy_cmd = [sys.executable, find_proxy()]
    if mode in ("system", "both"):
        if not os.path.isfile(args.system_file):
            sys.exit("오류: 지시 파일이 없습니다: %s" % args.system_file)
        proxy_cmd += ["--system-append", args.system_file]
    if mode == "system":
        proxy_cmd += ["--no-bias"]
    else:
        if not os.path.isfile(args.ids_file):
            sys.exit("오류: 금지 목록 파일이 없습니다: %s" % args.ids_file)
        proxy_cmd += ["--ids-file", args.ids_file,
                      "--messages-mode", os.environ.get("KO_MESSAGES_MODE") or "translate",
                      "--bias-format", os.environ.get("KO_BIAS_FORMAT") or "object"]
    proxy_cmd += ["--listen-host", args.listen_host, "--listen-port", str(args.listen_port),
                  "--upstream-host", args.upstream_host, "--upstream-port", str(args.upstream_port)]
    print("[ko-filter] 모드 %s. 클라이언트 주소: http://%s:%d  (Basalt 서버는 포트 %d, 직접 접속하면 적용 안 됨)"
          % (mode, args.listen_host, args.listen_port, args.upstream_port), flush=True)
    if not cmd:
        return subprocess.run(proxy_cmd).returncode

    proxy = subprocess.Popen(proxy_cmd)
    code = 1
    try:
        code = subprocess.run(cmd, cwd=args.cwd).returncode
    except KeyboardInterrupt:
        code = 130
    except OSError as e:
        print("오류: Basalt 명령을 실행하지 못했습니다: %s (%s)" % (cmd[0], e), flush=True)
    finally:
        if proxy.poll() is None:
            proxy.terminate()
            try:
                proxy.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proxy.kill()
    return code


if __name__ == "__main__":
    sys.exit(main())
