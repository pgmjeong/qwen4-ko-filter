# qwen4-ko-filter

llama.cpp(`llama-server`)로 Qwen 계열 모델을 돌릴 때 **한국어 답변에 한자·외국 문자가 섞여 나오는 것을 막는 작은 프록시**입니다.

- 가중치를 건드리지 않습니다. 미세조정도, llama.cpp 재빌드도 필요 없습니다.
- 파이썬 파일 하나입니다(표준 라이브러리 + `gguf` 패키지).
- 프록시만 빼면 원래대로 돌아갑니다.
- Claude Code가 쓰는 `/v1/messages`(Anthropic 형식)에서도 동작합니다.

[아카라이브 글](https://arca.live/b/alpaca/190849269)의 `qwen38-fn-ko-output`(Strata 엔진, 리눅스 + CUDA 전용)과 같은 발상을 llama.cpp + 윈도우 환경에서 쓸 수 있게 만든 것입니다.

## 원리

1. GGUF 파일의 어휘(토크나이저)를 읽어, 한자 등 금지할 문자가 들어간 토큰을 전부 찾습니다.
2. `llama-server` 앞에 프록시를 두고, 들어오는 모든 생성 요청에 `"logit_bias": [[토큰ID, false], ...]`를 붙여 넘깁니다. `false`는 그 토큰이 절대 뽑히지 않는다는 뜻입니다.
3. 문자 중간에서 잘린 바이트 토큰도 처리합니다. UTF-8 선두 바이트가 `E4`부터 `E9`까지이면 이어질 문자는 한자뿐이고 한글은 `EA`부터 `ED`까지라서, 한글을 건드리지 않고 한자만 막을 수 있습니다.

Qwen4-35B-A3B 어휘(248,320개) 기준 금지 토큰 수:

| `--ban` 값 | 금지 토큰 |
|---|---|
| `han` | 55,666 |
| `han,kana` | 59,210 |
| `foreign` (기본, 한글·라틴·그리스 외 전부) | 96,037 |

한자와 한글이 한 토큰에 섞인 경우는 0개여서 한글 출력은 손상되지 않습니다.

### 왜 프록시인가

- `--logit-bias` 옵션으로는 안 됩니다. 5만 개가 넘는 토큰을 나열하면 약 77만 자인데 윈도우 명령줄 한계는 약 3만 2천 자입니다.
- `--grammar-file`은 도구 호출(tool calling) 요청에서 도구용 문법으로 대체됩니다.
- `llama-server`의 `/v1/messages`는 `logit_bias` 같은 확장 필드를 버립니다. 그래서 프록시가 이 요청을 `/v1/chat/completions` 형식으로 바꿔 보내고, 응답(스트리밍 포함)을 다시 Anthropic 형식으로 되돌립니다.

## 시험 결과

환경: llama.cpp b12977 (Vulkan), `Qwen4-35B-A3B-UD-Q4_K_XL`, 윈도우 11.
한자가 잘 섞이는 한국어 질문 3개(실학 사상, 반도체 8대 공정, 논어)를 `/v1/messages`로 보낸 결과입니다.

| | 한자 수 | 생성 토큰 | 속도 |
|---|---|---|---|
| 필터 없음 | 166자 | 4,206 | 46.4 tok/s |
| 필터 적용 | 0자 | 4,279 | 45.4 tok/s |

스트리밍, 도구 호출, 도구 결과가 포함된 다중 턴도 프록시 경유로 정상 동작했습니다.

## 사용법

```
pip install gguf
```

`llama-server`를 다른 포트(예: 8081)로 띄우고, 프록시가 원래 포트(예: 8080)를 받게 합니다.

```
llama-server --model 모델.gguf --host 127.0.0.1 --port 8081 --jinja ...
python ko_filter_proxy.py --model 모델.gguf --listen-port 8080 --upstream-port 8081
```

클라이언트는 그대로 `http://127.0.0.1:8080`에 붙으면 됩니다. 분할 GGUF는 `00001` 파일을 지정합니다. 처음 실행할 때 어휘를 분석해 `ko_filter_cache` 폴더에 저장하고, 다음부터는 캐시를 씁니다.

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--model` | (필수) | 어휘를 읽을 GGUF 경로 |
| `--listen-host` / `--listen-port` | `127.0.0.1` / `8080` | 프록시가 받는 주소 |
| `--upstream-host` / `--upstream-port` | `127.0.0.1` / `8081` | 실제 `llama-server` 주소 |
| `--ban` | `foreign` | 금지할 문자 체계. `han`, `han,kana`, `han,kana,cyrillic` 등 |
| `--no-translate` | 꺼짐 | `/v1/messages`를 변환 없이 전달(이 경로에는 필터 미적용) |
| `--dump-ids` | | 금지 토큰 수만 출력하고 종료 |

### 윈도우 배치 파일에 넣는 예

```bat
set /a SRV_PORT=%PORT%+1
start "ko-filter-proxy" /min cmd /c "python "%~dp0ko_filter_proxy.py" --model "%MODEL_PATH%" --listen-host %HOST% --listen-port %PORT% --upstream-port %SRV_PORT% || pause"

llama-server.exe --model "%MODEL_PATH%" --host 127.0.0.1 --port %SRV_PORT% --jinja

taskkill /fi "WINDOWTITLE eq ko-filter-proxy*" /t /f >nul 2>&1
```

## 한계

- **로마자 대체**: 모델이 한자를 쓰려던 자리에 `하ikai`, `신분(신분)` 같은 어색한 로마자나 중복 표기가 가끔 남습니다. 한자는 사라지지만 문장이 완전히 매끈해지지는 않습니다.
- **중국어·일본어 출력 불가**: 필터가 켜진 동안은 번역을 요청해도 한자·가나를 출력하지 못합니다. 필요하면 프록시를 거치지 않는 포트로 직접 요청하세요.
- **생각(reasoning) 구간도 함께 막힙니다.**
- `/v1/messages` 변환은 텍스트, 이미지, 도구 호출, thinking 블록을 다룹니다. 그 밖의 필드(`thinking` 설정 등)는 넘기지 않습니다. 요청을 해석하지 못하면 필터 없이 그대로 전달하고 로그를 남깁니다.
- 한 가지 모델과 빌드에서만 시험했습니다. byte-level BPE(`gpt2` 방식) 토크나이저를 쓰는 다른 GGUF에서도 동작하도록 만들었지만 확인하지는 않았습니다.
