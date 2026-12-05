# 결과: DGX Spark + Strata에서 Qwen 3.8 / Qwen 4 한자 혼입 억제

`HANDOFF-strata.md`의 순서대로 진행한 결과입니다. 측정일은 2026-12-05입니다.

**요약**

- Strata 0.2.25는 `logit_bias`를 자체 지원하고, `/v1/chat/completions`와 `/v1/messages` 양쪽에서 받습니다. 그래서 이 저장소의 프록시 방식이 Strata에서 그대로 통했고, 이것으로 정착했습니다.
- 프록시(`--ban foreign`) 적용 시 한자는 Qwen 3.8에서 69자 → 0자, Qwen 4에서 522자 → 0자였습니다. 도구 호출이 달린 요청과 스트리밍에도 적용됩니다. 속도 저하는 2~5%였습니다.
- 기존 애드온(`qwen38-fn-ko-output` v0.1.2)은 Strata 0.2.25 소스에 붙지 않습니다. 애드온의 기준 버전(Strata 0.1.60)을 따로 빌드하면 Qwen 3.8에서 동작하지만, 도구가 달린 요청에는 적용되지 않습니다.
- Qwen 4에는 애드온이 붙지 않습니다. 토크나이저 검사에서 거부됩니다.

아래에서 **[확인]**은 직접 실행해서 본 것, **[추정]**은 문서나 코드만 읽고 판단한 것입니다.

## 1. 환경

| 항목 | 값 |
|---|---|
| 하드웨어 | NVIDIA DGX Spark (GB10, 통합 메모리 121 GB) |
| OS | Ubuntu 24.04.5 LTS, aarch64 |
| CUDA | 13.0 (V13.0.88), 드라이버 580.178.04 |
| Strata | 0.2.25, 커밋 `781d7d55abe30e99eb9394a8601f68536cf99f6c`, 엔진 0.1.73 |
| Qwen 3.8 | Qwen3.8-Flash-Next, Unsloth `UD-IQ4_XS` GGUF, Strata native pack, MTP 켬, 컨텍스트 262144 |
| Qwen 4 | Qwen4-35B-A3B, Unsloth `UD-Q4_K_XL` GGUF, MTP 켬, 컨텍스트 262144 (아래 주의 참고) |
| 애드온 | `Burntgogi/qwen38-fn-ko-output` 커밋 `1cbd7076c706ad8d6d0b8e2eafd7e87ff9daa367` (v0.1.2 내용) |
| Python | 3.12.3 |

**Qwen 4 구성에 대한 주의.** Strata 0.2.25는 Qwen4-35B-A3B를 공식 지원하지 않습니다. 이 측정은 `-DSTRATA_GEOMETRY=q4_lite`로 따로 빌드한 엔진과, GGUF 헤더를 다시 써서 만든 실험용 pack으로 했습니다. 토크나이저 어휘는 원본 GGUF 그대로이므로 토큰 분류 결과에는 영향이 없지만, 속도 수치는 이 실험 구성의 값입니다.

## 2. 인계 문서 1절의 순서별 결과

### 2.1 Qwen 3.8에 기존 애드온 (1단계)

- **[확인] Strata 0.2.25 소스에는 붙지 않습니다.** `release.py prepare`가 `src/core/verify.cpp`를 찾지 못해 실패합니다. Strata 0.2.16부터 소스가 `engine/`과 `terminal/` 아래로 옮겨졌기 때문입니다.
- **[확인] 경로를 맞춰도 붙지 않습니다.** 패치 함수를 새 경로의 파일에 직접 적용해 보니 `generate.cpp`는 맞고, `verify.cpp`와 `serve/server.py`는 바꿀 구간을 찾지 못했습니다.
- **[확인] 기준 버전에서는 동작합니다.** 애드온 README의 절차대로 Strata 0.1.60(`09b603886925...`)을 따로 받아 `prepare` → CUDA 빌드(`-DCMAKE_CUDA_ARCHITECTURES=121`, CUDA 13) → `configure` → `serve`를 했습니다. 0.2.25용으로 만든 UD-IQ4_XS pack과 기존 서버 프로필을 그대로 읽었고, `smoke.py`는 끔/켬 양쪽 모두 통과했습니다.
- **[확인] 도구가 달린 요청에는 적용되지 않습니다.** 도구 정의가 있는 요청 3종 모두 응답 헤더가 `X-Strata-Ko-Policy: off/tools`였고 한자가 그대로 나왔습니다. Claude Code처럼 항상 도구를 붙이는 클라이언트에서는 사실상 적용되지 않습니다.
- **[확인] 적용된 요청에서는 추론이 꺼집니다.** 정책이 `on`인 6개 질문 모두 thinking 구간이 0자였습니다(README에 적힌 동작).

### 2.2 Qwen 4에 기존 애드온 (2단계)

- **[확인] 붙지 않습니다.** 애드온의 토크나이저 검사(`compile_pack_table`)가 `the pack vocabulary or its token types differ from the audited tokenizer`로 거부합니다.
- **[확인] 원인.** 어휘(`vocab.json`) 248,320개는 Flash-Next와 바이트 단위로 같습니다. 다른 것은 토큰 종류(`token_type`) 6개입니다. `<tool_call>`, `</tool_call>`, `<tool_response>`, `</tool_response>`, `<think>`, `</think>`가 Flash-Next에서는 종류 4, Qwen 4에서는 종류 3입니다.
- **[추정]** 검사만 통과시키면 테이블 자체는 재사용할 수 있을 가능성이 높습니다. 다만 애드온은 Strata 0.1.60 전용이고, 그 버전으로 Qwen 4를 띄울 수 있는지는 시도하지 않았습니다. 2.3이 통했기 때문에 이 길은 더 가지 않았습니다.

### 2.3 Strata의 `logit_bias`와 프록시 (3단계, 정착한 방법)

인계 문서 5절 표의 항목별 답입니다. 모두 Strata 0.2.25에서 **[확인]**한 것입니다.

| 확인할 것 | 결과 |
|---|---|
| `/v1/chat/completions`가 `logit_bias`를 받는가 | 받습니다. `Hello`(토큰 9419) 하나를 금지하니 답이 `Hello` → `Hi`로 바뀌었습니다. |
| 형식 | 둘 다 받습니다. llama.cpp식 `[[id, false]]`와 OpenAI식 `{"id": -100}`. `-100`과 `false`는 완전 금지입니다. |
| 9만 6천 개 항목을 받는가 | 받습니다. 96,037개(요청당 약 1.2 MB)로 정상 동작했습니다. |
| `/v1/messages`가 확장 필드를 통과시키는가 | **통과시킵니다.** llama.cpp와 달리 `/v1/messages`에 `logit_bias`를 넣으면 그대로 적용됩니다. 그래서 Strata에서는 Anthropic → OpenAI 변환이 필요 없습니다. |
| 잘못된 값 | 어휘 밖의 ID는 HTTP 400으로 거절합니다. 조용히 무시하지 않습니다. |
| 어휘를 어디서 읽는가 | pack의 `tokenizer/vocab.json`(토큰 문자열 → id)에서 읽도록 프록시에 추가했습니다. |
| 도구 호출 요청에 적용되는가 | 적용됩니다(3절). |

그 밖에 확인한 것:

- 서버 시작 시 금지 목록을 주는 옵션은 없습니다. Strata 문서(`docs/LOGIT_BIAS.md`)에 "요청마다 보내라"고 적혀 있습니다. 그래서 프록시가 여전히 필요합니다.
- 금지 토큰 수는 윈도우에서 GGUF로 센 값과 같았습니다. `han` 55,666개, `foreign` 96,037개이고, Qwen 3.8 Flash-Next와 Qwen 4가 동일합니다.
- **[추정]** Strata 문서에 따르면 MTP 초안 모델에는 bias가 걸리지 않아 초안 채택률이 떨어질 수 있습니다. 측정된 속도 저하(2~5%)가 이 때문인지는 따로 분리해 보지 않았습니다.

### 2.4 정책 테이블 재생성 (4단계)

시도하지 않았습니다. 2.3으로 목적이 달성됐습니다.

## 3. 측정 결과

방법: 한국어 질문 6개(인계 문서 6절의 3개 + 다른 문자로 새는지 보려고 추가한 3개)를 `/v1/messages`로 보냈습니다. 답변과 thinking 구간을 합쳐 글자를 셌습니다. 샘플링은 서버 기본값이고 **각 조건 1회 실행**이라, 조건 간 수십 자 차이는 실행마다 달라질 수 있습니다. tok/s는 (생성 토큰 수 ÷ 요청 전체 시간)의 토큰 가중 평균이라 프롬프트 처리 시간이 포함됩니다.

### Qwen 3.8 Flash-Next (UD-IQ4_XS)

| 조건 | 한자 | 다른 문자 | 생성 토큰 | tok/s |
|---|---|---|---|---|
| Strata 0.2.25, 필터 없음 | 69 | 0 | 4,203 | 56.2 |
| Strata 0.2.25 + 프록시 `--ban han` | 0 | 0 | 3,383 | 54.0 |
| Strata 0.2.25 + 프록시 `--ban foreign` | 0 | 0 | 4,206 | 54.4 |
| Strata 0.1.60 + 애드온, 정책 끔 | 21 | 0 | 12,508 | 60.7 |
| Strata 0.1.60 + 애드온, 정책 켬(auto) | 0 | 0 | 2,138 | 48.9 |

- 필터 없는 Qwen 3.8의 한자는 대부분 `인(仁)`, `충(忠)` 같은 의도적인 병기였습니다. 문장 중간에 한자가 끼어드는 혼입은 드물었습니다.
- 애드온 두 줄은 thinking 유무가 달라(켬: 0자, 끔: 길게 생성) 토큰 수와 tok/s를 서로 직접 비교하기 어렵습니다.

### Qwen 4 (Qwen4-35B-A3B, UD-Q4_K_XL)

| 조건 | 한자 | 다른 문자 | 생성 토큰 | tok/s |
|---|---|---|---|---|
| 필터 없음 | 522 | 11 (가나 7, 태국 문자 4) | 9,320 | 81.1 |
| 프록시 `--ban han` | 0 | 11 (키릴 7, 벵골 문자 2, 가나 2) | 8,151 | 79.6 |
| 프록시 `--ban foreign` | 0 | 0 | 8,318 | 77.4 |
| 프록시 `--ban foreign`, `/v1/chat/completions` 경로 | 0 | 0 | 9,705 | 81.4 |

- 인계 문서 2절의 "한자만 막으면 다른 문자로 샌다"는 현상이 Strata에서도 재현됐습니다. `han`만 막으면 키릴·벵골 문자가 나왔고, `foreign`으로 넓히면 0자였습니다.
- chat 경로의 tok/s는 엔진이 보고한 생성 속도라 위 세 줄과 계산 방식이 다릅니다.

### 도구 호출, 후속 턴, 스트리밍 (`/v1/messages`)

| 확인 | Qwen 3.8 필터 없음 | Qwen 3.8 프록시 | Qwen 3.8 애드온 켬 | Qwen 4 필터 없음 | Qwen 4 프록시 |
|---|---|---|---|---|---|
| 도구를 붙이고 "한자로 써줘" 요청 | 한자 10자 | 0자 | 한자 10자 (`off/tools`) | 한자 10자 | 0자 |
| 도구 호출 1회 (`get_weather`) | 정상 | 정상 | 정상 | 정상 | 정상 |
| 한자가 든 도구 결과 뒤의 후속 턴 | 0자 | 0자 | 한자 2자 | 0자 | 0자 |
| 스트리밍 | 한자 39자 | 0자 | 0자 | 한자 36자 + 가나 2자 | 0자 |

프록시 열은 `han`과 `foreign` 모두 같은 결과입니다. 프록시가 붙은 응답에는 `X-Ko-Filter: on` 헤더가 있습니다.

### 남는 흔적

인계 문서 2절의 한계가 그대로 나타났습니다. 6개 답변 본문에서 센 값입니다.

| | 한글에 붙은 로마자 (예) | 같은 말 중복 표기 (예) |
|---|---|---|
| Qwen 3.8 필터 없음 | 2 (`PVD로`: 정상 표기) | 0 |
| Qwen 3.8 `foreign` | 1 | 4 (`인(인)`, `예(예)`) |
| Qwen 4 필터 없음 | 7 (`거울처럼flat`, `đạo를`, `실망이สะสม`) | 0 |
| Qwen 4 `han` | 3 (`안목으로known`) | 11 (`실사구시(실사구시)`) |
| Qwen 4 `foreign` | 10 (`표into`, `gia정`) | 0 |

- Qwen 4는 필터가 없어도 영어·베트남어 단어가 한글에 붙어 나옵니다. 필터가 만든 문제가 아니라 모델(또는 이 양자화)의 성질이고, 토큰 금지로는 라틴 문자 혼입을 막지 못합니다.
- 한자 병기 자리는 `인(인)`처럼 한글이 반복되는 형태로 남습니다.
- "한자로 써줘"처럼 한자가 꼭 필요한 요청은 `library school`, 빈 답, 횡설수설로 끝납니다. 이런 요청은 필터를 꺼야 합니다(4절의 `ko_filter`).

## 4. 고친 코드

`ko_filter_proxy.py`를 고쳤습니다. 기본값은 그대로라 llama.cpp에서 쓰던 명령은 바뀌지 않습니다. **고친 뒤 llama.cpp에서 다시 돌려 보지는 않았습니다.**

| 변경 | 이유 |
|---|---|
| `--tokenizer PATH` 추가 (`--model`과 둘 중 하나) | Strata pack에는 GGUF 대신 `tokenizer/vocab.json`이 있습니다. 폴더나 `vocab.json` / `tokenizer.json` 파일을 받습니다. 이 경로는 `gguf` 패키지가 필요 없습니다. |
| `--messages-mode translate\|inject\|pass` 추가 | Strata는 `/v1/messages`에서 `logit_bias`를 받으므로 변환 없이 붙이기만 하는 `inject`를 넣었습니다. 기본값 `translate`는 기존 동작이고, `--no-translate`는 `pass`와 같습니다. |
| `--bias-format pairs\|object` 추가 | OpenAI 표준 객체 형식만 받는 서버를 위해서입니다. Strata는 둘 다 받습니다. |
| 요청별 끄기: `"ko_filter": "off"` | 번역처럼 한자가 필요한 요청을 위해서입니다. 프록시가 이 필드를 떼고 필터 없이 넘깁니다. |
| 리눅스에서 포트 재사용 허용 (`allow_reuse_address`) | 프록시를 끄고 바로 다시 켜면 `Address already in use`로 뜨지 못했습니다(실제로 겪음). 윈도우에서는 이전처럼 꺼 둡니다. |
| 캐시 파일 이름에 상위 폴더 이름 포함 | pack마다 파일 이름이 `vocab.json`으로 같아 캐시가 겹치기 때문입니다. |

`strata_eval.py`를 추가했습니다. 3절의 측정을 재현하는 스크립트이고 표준 라이브러리만 씁니다.

참고: 인계 문서 3절 4번의 "특수 토큰은 바이트 표에 없는 문자가 있어 자동으로 제외된다"는 설명은 정확하지 않습니다. `<|im_start|>`의 글자는 모두 바이트 표에 있습니다. 다만 ASCII뿐이라 금지 대상이 되지 않으므로 결과는 같습니다.

## 5. 재현 방법

경로는 일반화했습니다. API 키는 환경변수로만 넘깁니다.

```bash
# 1) Strata 서버를 평소대로 띄운다 (예: 포트 8080, pack 은 /path/to/pack)

# 2) 금지 토큰 수 확인
python3 ko_filter_proxy.py --tokenizer /path/to/pack/tokenizer --ban foreign --dump-ids
#    -> 어휘 248320 개 중 금지 토큰 96037 개

# 3) 프록시를 다른 포트에 띄운다
python3 ko_filter_proxy.py --tokenizer /path/to/pack/tokenizer --messages-mode inject \
    --ban foreign --listen-port 8081 --upstream-port 8080

# 4) 측정: 필터 없음(서버 직접)과 필터 있음(프록시 경유)
export STRATA_API_KEY=...          # 서버에 키가 설정돼 있을 때
python3 strata_eval.py --base http://127.0.0.1:8080 --label nofilter --out results
python3 strata_eval.py --base http://127.0.0.1:8081 --label proxy-foreign --out results
python3 strata_eval.py --base http://127.0.0.1:8081 --label proxy-foreign-chat --route chat --no-tools --out results
```

이 구성으로 장시간 운영하거나 Claude Code 본체를 붙여 써 보지는 않았습니다.

### 시작 스크립트에 넣은 형태 [확인]

Strata를 내부 포트로 띄우고 프록시가 원래 포트를 받게 했습니다. 클라이언트 주소와 시작·종료 방법은 그대로입니다. Qwen 3.8과 Qwen 4 모두 이 형태로 띄워 필터 적용, 요청별 끄기, 이미지 입력, Strata 웹 UI와 `strata monitor`가 프록시 경유로 동작하는 것을 확인했습니다.

```bash
PY=/path/to/Strata/terminal/.venv/bin/python
"$PY" ko_filter_proxy.py --tokenizer /path/to/pack/tokenizer --messages-mode inject --ban foreign \
    --listen-host 0.0.0.0 --listen-port 8080 --upstream-host 127.0.0.1 --upstream-port 8081 &
PROXY_PID=$!
trap 'kill "$PROXY_PID" 2>/dev/null' EXIT          # Strata 가 끝나면 프록시도 종료
cd /path/to/Strata
"$PY" terminal/serve/server.py --engine strata --config /path/to/strata-server.json --host 127.0.0.1 --port 8081
```

단일 토큰으로 `logit_bias` 동작만 확인하는 요청:

```bash
curl -s http://127.0.0.1:8080/v1/messages -H "x-api-key: $STRATA_API_KEY" -H 'Content-Type: application/json' -d '{
  "model": "x", "max_tokens": 8, "temperature": 0, "thinking": {"type": "disabled"},
  "messages": [{"role": "user", "content": "Reply with one English greeting, one word only."}],
  "logit_bias": [[9419, false]]}'
# logit_bias 없이: Hello / 있으면: Hi   (9419 = 이 토크나이저의 "Hello")
```

애드온 확인(Qwen 3.8, Strata 0.1.60 기준)은 애드온 README의 명령 그대로이고, 바꾼 것은 빌드 옵션뿐입니다.

```bash
cmake -S "$RUNTIME/source" -B "$RUNTIME/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CUDA_ARCHITECTURES=121 -DSTRATA_ENABLE_CUDA=ON -DSTRATA_BUILD_SPLIT=OFF \
  -DSTRATA_BUILD_DSV41=OFF -DSTRATA_BUILD_TESTS=OFF -DSTRATA_NATIVE_EXPERTS=ON \
  -DSTRATA_OWN_CPU_QUANT=ON -DSTRATA_Q6K_EXPERTS=ON -DSTRATA_MMQ_KQUANTS=ON
cmake --build "$RUNTIME/build" --target strata -j 8
```

## 6. 실패한 시도와 한계

- **애드온을 최신 Strata에 직접 적용:** 불가(2.1). 0.2.x에서 쓰려면 패치 스크립트를 새 소스에 맞게 다시 써야 합니다.
- **애드온을 Qwen 4에 적용:** 토크나이저 검사에서 거부(2.2).
- **애드온과 도구 호출:** 설계상 적용되지 않습니다. 에이전트 용도에는 프록시 방식이 맞습니다.
- **프록시 방식의 한계는 llama.cpp 때와 같습니다.** 한자 병기 자리의 중복 표기, 로마자 대체가 남고, 한자·가나·키릴 문자가 필요한 요청은 답을 내지 못합니다. thinking 구간에도 똑같이 걸립니다.
- **라틴 문자 혼입은 못 막습니다.** Qwen 4는 필터와 무관하게 영어·베트남어 단어를 섞습니다.
- **측정의 한계:** 조건당 1회, 질문 6개, 서버 기본 샘플링입니다. 속도는 프롬프트 시간이 섞인 값입니다. 이미지 입력 요청, 긴 대화, 동시 요청, 프록시의 `translate` 모드(Strata 상대로는 불필요)는 시험하지 않았습니다.
- **Qwen 4는 비공식 실험 구성**에서 측정했습니다(1절).

## 7. 이 작업에서 생긴 파일

- `ko_filter_proxy.py`: Strata용 옵션 추가(4절).
- `strata_eval.py`: 측정 스크립트.
- `results/*.json`: 조건별 원자료(질문, 답변 전문, thinking, 글자 체계별 수, 토큰 수). 경로나 키는 들어 있지 않습니다.
- `RESULTS-strata.md`: 이 문서.
