# Basalt 검증 결과 (DGX Spark)

[HANDOFF-basalt.md](../HANDOFF-basalt.md)의 지시대로 이 폴더의 묶음을 Basalt + Qwen3.8-Flash-Next에서 확인한 기록입니다. 측정일은 2026-12-05입니다. 확인한 것은 [확인], 추정은 [추정], 윈도우에서만 확인할 수 있는 것은 [미확인]으로 표시했습니다.

## 요약

- 묶음은 Basalt에서 동작합니다. 프록시 경유로 한자와 다른 문자가 0이 됐습니다. [확인]
- **프록시 옵션은 `--messages-mode translate --bias-format object`여야 합니다.** Basalt 0.6.2는 `logit_bias`를 `/v1/chat/completions`에서 객체 형식으로만 받습니다. 묶음의 처음 기본값(`inject`, `pairs`)으로는 필터가 걸리지 않아, 실행기의 기본값을 고쳤습니다. [확인]
- 금지 목록은 팩의 어휘와 맞습니다. 팩에서 토크나이저를 꺼내 다시 만든 목록이 96,037개 전부 같았습니다. [확인]
- **`--parallel`(병렬 슬롯)을 켠 Basalt에서는 쓸 수 없습니다.** 서버가 `logit_bias`를 400으로 거부하도록 되어 있습니다. [소스에서 확인, 실행해 보지는 않음]

## 환경

| 항목 | 값 |
|---|---|
| 장비 | NVIDIA DGX Spark (GB10, arm64, 통합 메모리 121 GB), Ubuntu 24.04 계열 (glibc 2.39) |
| 드라이버 / CUDA | 580.178.04 / CUDA 13 (cudart 13.0.96, cuBLAS 13.1.1.3) |
| Basalt | v0.6.2 (`bin/basalt --version`), 배포 파일 `basalt-v0.6.2-linux-arm64.tar.gz` (91.2 MiB). 배포 파일에서 커밋은 확인하지 못함 |
| 팩 | `Qwen3.8-FN-UD-Q4_K_XL.basalt`, 115,307,561,176바이트(107.39 GiB), SHA-256 `1e33bd4837ec26f5771509e3f8e2ab911af4562264e6fb8e0993d6711da00c01` (저장소의 값과 일치) |
| Python | 3.12.3, 배포 폴더 안에 만든 `.venv` |
| 서버 설정 | `bin/basalt serve --model <팩> --port 8080`, 나머지는 기본값 (`max-context` 8192, 샘플링은 팩의 값 temp 1.0 / top_p 0.95 / top_k 20, API 키 없음, 127.0.0.1) |

## 설치에서 알게 된 것 [확인]

- **배포 파일만으로 실행됐습니다.** 소스 빌드는 필요 없었습니다.
- **필요했던 것**: CUDA 13 런타임 라이브러리가 라이브러리 경로에 있어야 합니다(리눅스에서는 `LD_LIBRARY_PATH`, 윈도우에서는 `PATH`). 배포 파일에는 CUDA 라이브러리와 Python 환경이 들어 있지 않습니다.
- **Python 패키지** (`requirements.txt`, Python 3.12 기준 설치된 버전): numpy 2.5.3, Jinja2 3.1.6, MarkupSafe 3.0.3, regex 2026.9.10, PyYAML 6.0.3, tqdm 4.70.1, pillow 12.3.0, pypdf 7.0.1, psutil 7.2.2. 오프라인 PC에는 이 패키지의 윈도우용 wheel을 미리 받아 가야 합니다.
- **팩 하나로 끝납니다.** 토크나이저와 채팅 템플릿이 `.basalt` 파일 안에 있어 따로 풀 것이 없습니다.
- **적재**: 가중치 77.5 GiB를 약 35초에 올렸습니다. 적재 후 사용 메모리는 약 90 GB였습니다.
- **상태 확인**: `/health`가 곧바로 200을 주지만 모델은 뒤에서 올라옵니다. `"loaded": true`가 될 때까지 기다려야 합니다.
- **종료**: 서버 프로세스(`python -m serve.server`)를 끝내면 엔진도 함께 끝납니다. 엔진(`basalt`)만 끝내면 서버 프로세스가 포트를 잡은 채 남습니다.
- 막힌 지점은 없었습니다.

### 포트와 API 키 설정 [문서와 `--help`에서 확인]

| 항목 | 설정 | 기본값 |
|---|---|---|
| 포트 | 명령줄 `--port`, 설정 파일 `"server": {"port": 8080}` | 8080 |
| 주소 | 명령줄 `--host`, 설정 파일의 `host` | 127.0.0.1 |
| API 키 | 명령줄 `--api-key` 또는 `--api-key-file`(첫 줄에서 읽음). 명령줄 전용이며 설정 파일에는 넣을 수 없음 | 없음 |
| 키 전달 | `/v1/*` 요청에 `Authorization: Bearer` 또는 `x-api-key` | |

API 키를 쓰는 구성은 이번에 실행해 보지 않았습니다. 프록시는 클라이언트가 보낸 헤더를 그대로 넘깁니다. [추정: Strata에서 같은 방식으로 동작했음]

## 1. 점검 스크립트 [확인]

`check_basalt.py`는 고치지 않고 그대로 동작했습니다(`results/basalt-check.json`).

| 경로 | 형식 | 결과 |
|---|---|---|
| `/v1/chat/completions` | 없음 | 한자 20자 |
| `/v1/chat/completions` | pairs `[[id,false]]` | HTTP 400 (`logit_bias: expected an object mapping token ids to biases`) |
| `/v1/chat/completions` | object `{"id":-100}` | **한자 0자** |
| `/v1/messages` | 없음 | 한자 15자 |
| `/v1/messages` | pairs | 한자 15자 (무시됨) |
| `/v1/messages` | object | 한자 20자 (무시됨) |

소스에서도 같은 내용을 확인했습니다. `serve/api/logit_bias.py`는 객체만 받고, `serve/handler.py`에서 `logit_bias`를 읽는 곳은 `/v1/chat/completions`와 `/v1/completions` 처리뿐입니다.

## 2. 어휘 대조 [확인]

- 점검의 표본 대조: `/detokenize`로 80개 중 80개 일치.
- 전체 대조: Basalt의 `serve/engine/modelfile.py`에 있는 `tokenizer_files()`로 팩에서 `vocab.json`을 꺼낸 뒤 `ko_filter_proxy.py --tokenizer <폴더> --export-ids`로 목록을 만들었습니다. 어휘 248,320개, 금지 96,037개이고 `ids`가 묶음의 `qwen38-flash-next.foreign.ids.json`과 완전히 같습니다.

## 3. 프록시 경유 측정 [확인]

프록시 옵션은 `--messages-mode translate --bias-format object`, 질문은 `strata_eval.py`의 6개, 조건당 1회, 답변과 생각 구간 합계입니다.

| 조건 | 경로 | 한자 | 다른 문자 | 생성 토큰 | 속도 |
|---|---|---|---|---|---|
| 필터 없음 | `/v1/messages` | 29자 | 0자 | 11,545 | 55.4 tok/s |
| 프록시 `foreign` | `/v1/messages` | 0자 | 0자 | 12,536 | 56.0 tok/s |
| 프록시 `foreign` | `/v1/chat/completions` | 0자 | 0자 | 10,895 | 52.1 tok/s |

- 속도는 생성 토큰 수를 요청 전체 시간으로 나눈 값입니다. 1회 측정이라 조건 사이의 차이(52 ~ 56)는 오차 범위로 봐야 합니다.
- 생각 구간이 길어 `max_tokens` 4000 가운데 3,100 ~ 3,200 토큰을 쓴 질문이 조건마다 3개 있었습니다.

프록시 경유 동작 확인(`/v1/messages`):

| 항목 | 필터 없음 | 프록시 |
|---|---|---|
| 도구가 달린 요청에 한자를 요구 | 한자 22자 | 0자 (답변이 비어 있음) |
| 도구 호출 | 정상 (`get_weather`, `{"city": "서울"}`) | 정상 |
| 도구 결과(중국어 포함) 후속 턴 | 한자 0자 | 한자 0자 |
| 스트리밍 | 한자 23자 | 0자 |

- 프록시가 `/v1/messages`를 chat 형식으로 바꿔 보내고 응답을 Anthropic 형식으로 되돌리는 경로에서 스트리밍, 도구 호출, 도구 결과 턴이 모두 동작했습니다.
- 요청에 `"ko_filter": "off"`를 넣으면 HTTP 200으로 통과합니다. 이때 한자가 실제로 나오는지는 세지 않았습니다.
- 이미지 입력은 시험하지 않았습니다(서버를 `images=off` 기본값으로 띄움).

## 4. 실행기 [확인]

`run_basalt_ko.py --listen-port 8090 --upstream-port 8080 --cwd <Basalt 폴더> -- <Basalt 폴더>/bin/basalt serve --model <팩> --port 8080`으로 띄웠습니다.

- 프록시와 Basalt가 함께 떴고, 프록시 포트의 응답에 `X-Ko-Filter: on`이 붙었습니다.
- Basalt 서버 프로세스를 끝내자 실행기와 프록시가 함께 끝났고 두 포트가 모두 비었습니다.
- Ctrl+C로 끝내는 경우는 확인하지 않았습니다.

## 5. 윈도우 쪽 정보

| 항목 | 내용 | 근거 |
|---|---|---|
| 실행 파일 | `bin\basalt.exe` (같은 폴더에 `basalt-bench.exe`, `basalt-probe.exe`, `basalt-vision.exe`) | `basalt-v0.6.2-windows-x64.zip`의 파일 목록 [확인] |
| 실행 명령 | `bin\basalt.exe serve --config basalt_config.json` 또는 `serve --model <팩>` | README와 리눅스 실행 [윈도우 미확인] |
| 포트 | `--port` 또는 설정 파일 `"server": {"port": 8080}`, 기본 8080 | 문서 [확인] |
| API 키 | `--api-key` 또는 `--api-key-file` (명령줄 전용) | 문서와 `--help` [확인] |
| 드라이버 | R580 계열 이상. 윈도우 최소 버전은 문서에 없고 "최신 드라이버"를 쓰라고 되어 있음 | `docs/platforms.md` [확인] |
| CUDA | CUDA 13 런타임(cudart, cuBLAS) DLL이 `PATH`에 있어야 함 | `docs/platforms.md` [확인] |

`run-basalt-ko.bat`의 추정값(`BASALT_EXE=%BASALT_DIR%\bin\basalt.exe`, `BASALT_ARGS=serve --config basalt_config.json`, 포트 8080)은 맞습니다. 주석의 기본값 설명만 고쳤습니다. bat 실행 자체는 [미확인]입니다.

## 고친 것

| 파일 | 변경 |
|---|---|
| `run_basalt_ko.py` | `KO_MESSAGES_MODE` 기본값 `inject` → `translate`, `KO_BIAS_FORMAT` 기본값 `pairs` → `object` |
| `run-basalt-ko.bat` | 주석의 기본값 설명을 위와 맞춤 (영문, CRLF 유지) |
| `README-basalt.md` | "지금 상태" 표와 절차를 확인한 내용으로 갱신 |

기본값을 바꾼 뒤의 실행기는 프록시에 넘기는 옵션만 확인했고, 모델을 다시 올려 요청을 보내 보지는 않았습니다. 측정은 같은 값을 환경변수로 준 상태에서 했습니다.

## 한계와 주의

- **`/v1/messages`는 변환 경로를 탑니다.** 프록시의 변환은 텍스트, 이미지, 도구 호출, thinking 블록을 다루고 그 밖의 필드(`thinking` 설정 등)는 넘기지 않습니다. Claude Code처럼 `/v1/messages`를 쓰는 클라이언트는 이 제약을 받습니다.
- **`--parallel`과 함께 쓸 수 없습니다.** `serve/api/logit_bias.py`에 병렬 슬롯에서는 `logit_bias`를 거부한다는 검사가 있습니다. 오프라인 PC가 병렬 슬롯을 쓰고 있으면 끄거나 필터를 포기해야 합니다.
- **기본 `max-context`는 8192입니다.** 이번 측정은 이 값에서 했습니다. 긴 컨텍스트 설정에서의 동작은 확인하지 않았습니다.
- 측정은 조건당 1회입니다. 필터 없음의 한자 29자는 Strata 측정(69자)보다 적지만 실행마다 달라지는 범위입니다.
- 윈도우와 다른 양자화 팩에서는 확인하지 않았습니다. NVFP4 계열 팩의 어휘가 같은지도 확인하지 않았습니다.

## 실패한 시도

없습니다. 묶음의 처음 기본값(`inject`, `pairs`)이 Basalt에 맞지 않는다는 것은 점검 스크립트가 바로 잡아냈습니다.

## 재현

```
# 설치
tar xzf basalt-v0.6.2-linux-arm64.tar.gz && cd basalt-v0.6.2-linux-arm64
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 서버 (CUDA 13 라이브러리가 경로에 있어야 함)
LD_LIBRARY_PATH=/path/to/cuda/lib64 bin/basalt serve --model /path/to/Qwen3.8-FN-UD-Q4_K_XL.basalt --port 8080

# 점검
python3 basalt/check_basalt.py --base http://127.0.0.1:8080 --out results/basalt-check.json

# 프록시와 측정
python3 basalt/run_basalt_ko.py --listen-port 8090 --upstream-port 8080
python3 strata_eval.py --base http://127.0.0.1:8080 --label basalt-fn-nofilter --out results/
python3 strata_eval.py --base http://127.0.0.1:8090 --label basalt-fn-proxy-foreign --out results/
python3 strata_eval.py --base http://127.0.0.1:8090 --label basalt-fn-proxy-foreign-chat --route chat --out results/
```

원자료: `results/basalt-check.json`, `results/basalt-fn-nofilter.json`, `results/basalt-fn-proxy-foreign.json`, `results/basalt-fn-proxy-foreign-chat.json`.
