# qwen4-ko-filter

llama.cpp(`llama-server`)로 Qwen 계열 모델을 돌릴 때 **한국어 답변에 한자·외국 문자가 섞여 나오는 것을 막는 작은 프록시**입니다.

- 가중치를 건드리지 않습니다. 미세조정도, llama.cpp 재빌드도 필요 없습니다.
- 파이썬 파일 하나입니다(표준 라이브러리 + `gguf` 패키지).
- 프록시만 빼면 원래대로 돌아갑니다.
- Claude Code가 쓰는 `/v1/messages`(Anthropic 형식)에서도 동작합니다.
- llama.cpp와 Strata 두 엔진에서 확인했습니다.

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

### Strata (DGX Spark)

환경: NVIDIA DGX Spark, Strata 0.2.25, `--ban foreign`, 한국어 질문 6개, 조건당 1회 실행.

| 모델 | 조건 | 한자 수 | 다른 문자 | 속도 |
|---|---|---|---|---|
| Qwen3.8-Flash-Next (UD-IQ4_XS) | 필터 없음 | 69자 | 0자 | 56.2 tok/s |
| Qwen3.8-Flash-Next (UD-IQ4_XS) | 필터 적용 | 0자 | 0자 | 54.4 tok/s |
| Qwen4-35B-A3B (UD-Q4_K_XL) | 필터 없음 | 522자 | 11자 | 81.1 tok/s |
| Qwen4-35B-A3B (UD-Q4_K_XL) | 필터 적용 | 0자 | 0자 | 77.4 tok/s |

- Strata는 `/v1/messages`에서도 `logit_bias`를 받으므로 형식 변환 없이 금지 목록만 붙입니다(`--messages-mode inject`).
- Qwen 4는 Strata가 공식 지원하지 않아 실험용 구성에서 측정했습니다.

**Strata 0.2.28 (공식 Qwen4 엔진).** Strata 0.2.26부터 Qwen4-35B-A3B를 공식 지원합니다. 0.2.28(엔진 `strata` 0.1.75.1)에서 Unsloth UD-Q4_K_XL 원본 GGUF로 다시 쟀습니다(질문 6개 × 3회, `/v1/messages`, 답변과 생각 구간 합계).

| 조건 | 한자 (3회) | 다른 문자 (3회 평균) | 속도 |
|---|---|---|---|
| 필터 없음 | 370, 400, 392 | 26.3 | 78.0 tok/s |
| 프록시 `foreign` | 0, 0, 0 | 0 | 78.7 tok/s |
| S6 지시만 (`--no-bias --system-append`) | 152, 154, 179 | 16.7 | 78.1 tok/s |
| LoRA 병합 GGUF | 358, 430, 105 | 1.0 | 65.5 tok/s (MTP 꺼짐) |
| LoRA 병합 GGUF + 프록시 | 0, 2, 0 | 0 | 68.0 tok/s (MTP 꺼짐) |

- `logit_bias`는 0.2.25와 같이 `/v1/chat/completions`, `/v1/messages` 모두, pairs와 object 형식 모두 받습니다. 금지 목록도 0.2.25 것과 같습니다. 프록시 사용법은 그대로입니다.
- Qwen4에서는 S6 지시만으로 한자가 58%만 줄었고, LoRA 병합본은 효과가 작고 회차마다 흔들렸습니다. Qwen4에는 프록시 금지 목록을 권합니다.
- 금지 목록은 괄호 병기 자리에서 엉뚱한 대체물(`유비( lưu비 )`)을 만들 때가 있고, 바이트 조각으로 조립되는 희귀 한자(CJK 확장 B)는 막지 못합니다.
- 윈도우 CUDA 12 엔진 패키지에는 sm_70(V100) 코드가 있고, CUDA 13 패키지에는 없습니다(sm_75부터).
- 설치, 오프라인 파일 목록, LoRA 병합본의 MTP 결함은 [RESULTS-strata-0.2.28.md](RESULTS-strata-0.2.28.md)에 있습니다.
- 기존 애드온(`qwen38-fn-ko-output`)과의 비교, 재현 명령, 실패한 시도는 [RESULTS-strata.md](RESULTS-strata.md)에 있습니다. 원자료는 `results` 폴더, 측정 스크립트는 `strata_eval.py`입니다.

### LoRA와 비교 (llama.cpp)

[LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA](https://huggingface.co/LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA)는 다른 문자의 확률을 낮추는 LoRA입니다. 한국어 질문 10개, 조건당 1회 실행, 답변과 생각 구간 합계입니다.

| 조건 | 한자 | 다른 문자 | 한글+로마자 | 영어 소문자 단어 | 속도 | 중국어 번역 |
|---|---|---|---|---|---|---|
| 필터 없음 | 310자 | 20자 | 0 | 12 | 50.1 tok/s | 정상 |
| 프록시 | 0자 | 0자 | 5 | 22 | 48.5 tok/s | 영어로 답함 |
| LoRA | 138자 | 0자 | 2 | 3 | 49.7 tok/s | 정상 |
| LoRA + 프록시 | 0자 | 0자 | 1 | 3 | 48.7 tok/s | 깨진 출력 |

- LoRA 단독은 문장 속 중국어·키릴·가나 혼입을 없애지만 `인(仁)` 같은 한자 병기와 생각 구간의 한자는 남깁니다.
- 프록시 단독은 한자가 0이지만 막힌 자리에 영어가 늘어납니다. 둘을 함께 쓰면 한자 0에 영어 혼입도 적었습니다. `현덕(현덕)` 같은 괄호 반복은 프록시가 켜진 조건에서 나옵니다(LoRA 유무와 무관, 아래 Strata 3회 측정으로 확인).
- 조건당 1회 측정이라 작은 차이는 우연일 수 있습니다. 자세한 내용은 [RESULTS-lora.md](RESULTS-lora.md), 원자료는 `results/lora-compare-llamacpp.json`, 측정 스크립트는 `lora_eval.py`입니다.

llama.cpp에서 함께 쓰려면 `llama-server`에 `--lora qwen4-35b-a3b-multilingual-fix.gguf`를 더하면 됩니다.

Strata 0.2.25에는 LoRA 옵션이 없어서, `strata_lora_merge.py`로 LoRA를 `output.weight`에 미리 합친 GGUF 사본을 만들어 시험했습니다(DGX Spark). 한국어 질문 10개, 조건당 3회 평균입니다.

| 조건 (Strata) | 한자 | 다른 문자 | 한글+로마자 | 영어 소문자 단어 | 괄호 반복 | 속도 |
|---|---|---|---|---|---|---|
| 필터 없음 | 367자 | 13.7자 | 4.3 | 30.7 | 0 | 77.3 tok/s |
| 프록시 | 0자 | 0자 | 3.7 | 16.3 | 9.7 | 76.2 tok/s |
| LoRA 병합 | 130자 | 0자 | 0.3 | 4.7 | 0.3 | 78.1 tok/s |
| LoRA 병합 + 프록시 | 0자 | 0자 | 2.0 | 9.3 | 9.0 | 78.3 tok/s |

병합 방법, 적용 확인, 한계는 [RESULTS-strata-lora.md](RESULTS-strata-lora.md)에 있습니다. 시험 지시서는 [HANDOFF-strata-lora.md](HANDOFF-strata-lora.md)입니다.

## 사용법

### llama.cpp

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
| `--model` | | 어휘를 읽을 GGUF 경로. `--tokenizer`와 둘 중 하나를 지정 |
| `--tokenizer` | | GGUF 대신 `vocab.json` / `tokenizer.json` 파일이나 그것이 든 폴더(Strata pack의 `tokenizer` 폴더). `gguf` 패키지 불필요 |
| `--listen-host` / `--listen-port` | `127.0.0.1` / `8080` | 프록시가 받는 주소 |
| `--upstream-host` / `--upstream-port` | `127.0.0.1` / `8081` | 실제 `llama-server` 주소 |
| `--ban` | `foreign` | 금지할 문자 체계. `han`, `han,kana`, `han,kana,cyrillic` 등 |
| `--messages-mode` | `translate` | `/v1/messages` 처리. `translate`: chat 형식으로 변환(llama.cpp). `inject`: 변환 없이 금지 목록만 붙임(Strata). `pass`: 그대로 전달(필터 미적용) |
| `--bias-format` | `pairs` | `pairs`: `[[id,false],...]`. `object`: `{"id":-100,...}`(OpenAI 표준) |
| `--dump-ids` | | 금지 토큰 수만 출력하고 종료 |
| `--system-append` | | 이 파일 내용(UTF-8)을 모든 생성 요청의 시스템 프롬프트 뒤에 붙임. 없으면 새로 넣음. 요청에 `"ko_system": "off"`를 넣으면 그 요청은 건너뜀 |
| `--no-bias` | | `logit_bias`를 붙이지 않고 `--system-append`만 씀. 어휘·금지 목록이 필요 없고 `/v1/messages`도 변환 없이 넘김. `logit_bias`를 못 받는 서버(Basalt `--parallel`)용 |

요청 본문에 `"ko_filter": "off"`를 넣으면 그 요청만 필터 없이 넘깁니다(번역처럼 한자가 필요한 경우).

### Strata

Strata를 내부 포트로 띄우고 프록시가 원래 포트를 받게 합니다.

```
python3 ko_filter_proxy.py --tokenizer /path/to/pack/tokenizer --messages-mode inject --listen-port 8080 --upstream-port 8081
```

Strata 0.2.28에서는 setup이 만든 pack의 `tokenizer` 폴더(`<데이터 폴더>/packs/qwen4-35b-a3b-ud-q4_k_xl/tokenizer`)를 씁니다.

### Basalt

Basalt의 `.basalt` 팩은 어휘를 직접 읽을 수 없어서, GGUF에서 금지 목록을 미리 파일로 만들어 씁니다. Basalt 0.6.2는 `logit_bias`를 `/v1/chat/completions`에서 객체 형식(`{"id": -100}`)으로만 받으므로 프록시 옵션이 Strata와 다릅니다.

```
python ko_filter_proxy.py --model X.gguf --export-ids ids.json
python ko_filter_proxy.py --ids-file ids.json --messages-mode translate --bias-format object --listen-port 8090 --upstream-port 8080
```

DGX Spark의 Basalt v0.6.2 + `Qwen3.8-FN-UD-Q4_K_XL.basalt`에서 확인한 결과입니다(질문 6개, 조건당 1회, 답변과 생각 구간 합계).

| 조건 | 경로 | 한자 | 다른 문자 | 속도 |
|---|---|---|---|---|
| 필터 없음 | `/v1/messages` | 29자 | 0자 | 55.4 tok/s |
| 프록시 `foreign` | `/v1/messages` | 0자 | 0자 | 56.0 tok/s |
| 프록시 `foreign` | `/v1/chat/completions` | 0자 | 0자 | 52.1 tok/s |

- 금지 목록은 팩에서 꺼낸 어휘로 다시 만든 목록과 96,037개 전부 같습니다.
- 스트리밍, 도구 호출, 도구 결과 후속 턴이 프록시 경유로 동작했습니다.
- Basalt를 `--parallel`(병렬 슬롯)로 띄우면 서버가 `logit_bias`를 거부합니다(`--parallel 2`에서 HTTP 400 확인).
- `/v1/messages` 요청은 프록시가 chat 형식으로 바꿔 보내며, `thinking` 설정 같은 필드는 넘기지 않습니다.
- 윈도우에서의 동작과 `run-basalt-ko.bat` 실행은 확인하지 않았습니다.

Qwen3.8-Flash-Next용 목록, 점검 스크립트, 실행기는 `basalt` 폴더에 있습니다([안내](basalt/README-basalt.md), [검증 결과](basalt/RESULTS-basalt.md)). 검증 지시서는 [HANDOFF-basalt.md](HANDOFF-basalt.md)입니다.

#### LoRA 병합 팩 (Basalt)

Basalt에는 LoRA 옵션이 없어서, `basalt/basalt_lora_merge.py`로 팩 사본의 출력층(`output.weight`, Q8_0)에 LoRA를 미리 합쳐 시험했습니다(DGX Spark). A는 [LPFchan/Qwen3.8-Flash-Next-Multilingual-Fix-LoRA](https://huggingface.co/LPFchan/Qwen3.8-Flash-Next-Multilingual-Fix-LoRA), B는 [111iillil11iil/Qwen3.8-Flash-Next-Korean-Hanja-Ridge-LoRA](https://huggingface.co/111iillil11iil/Qwen3.8-Flash-Next-Korean-Hanja-Ridge-LoRA)입니다. 다시 양자화한 오차는 LoRA 변화량의 2.0%(A), 1.9%(B)였습니다.

| 조건 | 답변의 한자 (질문 6개 × 3회) | 문장 속 한자 (넓은 질문 24개, 1회) | 괄호 병기 한자 (같은 24개) | 한자 요청에 맞게 답함 | `--parallel 2` |
|---|---|---|---|---|---|
| 필터 없음 | 10자 | 80자 (답변 5개) | 62자 | 8/8 | 재지 않음 |
| LoRA A 병합 | 13자 | 0자 | 79자 | 8/8 | 정상 |
| LoRA B 병합 | 28자 | 2자 (답변 1개) | 64자 | 8/8 | 정상 |
| 프록시 | 0자 | 재지 않음 | 재지 않음 | 0/8 | HTTP 400 |
| LoRA A 병합 + 프록시 | 0자 | 재지 않음 | 재지 않음 | 재지 않음 | 재지 않음 |

"문장 속 한자"는 괄호 밖에 나온 한자이며, 한자를 적는 것이 맞는 답인 질문 하나(이름에 쓰는 글자)는 뺐습니다.

- LoRA는 `多头 어텐션` 같은 문장 속 중국어 낱말을 줄이지만, `인(仁)` 같은 괄호 병기와 생각 구간의 한자는 남깁니다. 한자가 한 글자도 나오면 안 되면 프록시가 필요합니다.
- LoRA 병합 팩은 프록시 없이 쓸 수 있어서, 한자를 써 달라는 요청과 `--parallel`, `/v1/messages` 직접 접속이 그대로 동작합니다.
- 질문 6개 × 3회에서는 회마다 0 ~ 14자로 흔들려 LoRA의 효과가 보이지 않았습니다. A와 B를 가른 넓은 질문 24개는 조건당 1회 측정이고, 필터 없음의 80자 중 72자는 답변 하나에서 나왔습니다.
- 영어 답변, 코드, 도구 호출, 스트리밍은 세 조건이 같았고 속도 차이도 없었습니다(51 ~ 56 tok/s).
- 윈도우에서는 병합 팩을 띄워 보지 않았습니다. 병합한 팩 파일은 이 저장소에 없습니다.

병합 방법, 적용 확인, 오프라인 PC로 옮기는 방법은 [basalt/RESULTS-basalt-lora.md](basalt/RESULTS-basalt-lora.md)에 있습니다. 시험 지시서는 [HANDOFF-basalt-lora.md](HANDOFF-basalt-lora.md)입니다.

#### `--parallel`에서: 시스템 프롬프트 지시

Basalt를 `--parallel`로 띄우면 `logit_bias`를 쓸 수 없으므로, 한자를 쓰지 말라는 지시([basalt/sysprompt/S6.txt](basalt/sysprompt/S6.txt))를 시스템 프롬프트로 더했습니다. 프록시를 `--no-bias --system-append`로 띄우면 클라이언트의 시스템 프롬프트 뒤에 지시를 붙여 줍니다.

```
python ko_filter_proxy.py --no-bias --system-append basalt/sysprompt/S6.txt --listen-port 8090 --upstream-port 8080
```

DGX Spark, A 병합 팩, `--parallel 2`, 넓은 질문 23개 × 3회(한자가 정답인 질문 하나 제외)의 합입니다.

| 조건 | 괄호 병기 한자 | 문장 속 한자 | 생각 구간 한자 | 한자 요청에 맞게 답함 |
|---|---|---|---|---|
| 지시 없음 | 98자 | 0자 | 169자 | 8/8 |
| S6 지시 | 0자 | 0자 | 123자 | 8/8 |
| 긴 클라이언트 시스템 프롬프트 뒤에 S6 (1회) | 0자 | 0자 | 13자 | 재지 않음 |

- 동시 요청 2개가 직접 접속과 프록시 경유(`/v1/messages`, `/v1/chat/completions`) 모두 정상이었습니다. 스트리밍, 도구 호출도 프록시 경유로 동작했습니다.
- "한글로만 쓰라"는 지시(S1, S2)는 영어 용어까지 줄였습니다. S6은 규칙을 한자에만 한정하고 영어 용어, 코드, 명령어는 평소대로 쓰라고 적어 이 문제를 피했습니다. 그래도 `어텐션(Attention)` 같은 한국어(영어) 병기는 거의 사라집니다(70 → 1).
- 생각 구간의 한자는 줄기만 하고 없어지지 않습니다. 고사성어처럼 한자가 정보인 답변에서는 한자가 빠집니다.
- 질문은 일반 한국어 질문과 짧은 코드 질문입니다. 긴 코딩 작업과 윈도우에서는 재지 않았습니다.

**코딩 작업 (과제 29개, 조건당 1회).** C, C++, C#, Python(한국어 Doxygen 주석), PowerShell(주석 기반 도움말), HWPX XML 편집으로 쟀습니다. `--parallel 2`, `--max-context 32768`입니다.

| 구성 | 답변의 한자 | 생각 구간 한자 | 식별자, 주석만 달기, 버그 수정 |
|---|---|---|---|
| 원본 팩 | 4자 (주석 속 `多余`, `字节`) | 26 | 모두 통과 |
| A 병합 팩 | 0 | 2 | 모두 통과 |
| A 병합 팩 + S6 | 0 | 16 | 모두 통과 |
| **원본 팩 + S6** | **0** | 47 | 모두 통과 |

- 코딩 용도에는 **원본 팩 + S6**을 권합니다. 병합 팩을 더해도 답변의 한자는 같고, LoRA가 식별자·키워드·태그를 틀리게 한 예는 없었지만 쓸 이유도 없었습니다.
- 문법·도움말·XML 실패 몇 건은 구성 사이에 흩어져 있어 1회 측정으로는 구분되지 않습니다.
- 이 모델은 코딩 과제에서 생각 구간만 4,500 ~ 13,000토큰을 씁니다. 컨텍스트 8192로는 모자라서 32768, `max_tokens` 16000으로 쟀습니다.
- 자세한 결과는 [basalt/RESULTS-basalt-coding.md](basalt/RESULTS-basalt-coding.md), 시험 지시서는 [HANDOFF-basalt-coding.md](HANDOFF-basalt-coding.md)입니다.

**일본어·중국어 낱말 섞임 (S8, S9).** 실제 사용에서 `常に`, `nào` 같은 낱말이 드물게 섞여, 이를 막는 줄을 더한 S8과 예시까지 넣은 S9를 S6과 비교했습니다. 긴 시스템 프롬프트, 도구 4개, 300 ~ 640줄 코드를 넘기는 여러 턴 대화(18개 × 4회)와 코딩 과제, 넓은 질문으로 쟀습니다.

- **S6을 그대로 씁니다.** 실제 사용 재현에서 섞인 답변이 S6 3/72, S8 4/72, S9 2/72로 차이가 없었습니다.
- 섞임은 모델이 도구를 부르기 직전에 쓰는 짧은 문장("…를 先看하겠습니다")에 몰려 있었습니다.
- S8은 넓은 질문의 한자를 줄였지만(25 → 4자) 코드 주석에 새 섞임을 만들었고, S9는 영어 용어와 코딩 품질을 떨어뜨렸습니다.
- 자세한 결과는 [basalt/RESULTS-basalt-sysprompt-s8.md](basalt/RESULTS-basalt-sysprompt-s8.md), 시험 지시서는 [HANDOFF-basalt-sysprompt-s8.md](HANDOFF-basalt-sysprompt-s8.md)입니다.

`basalt/run_basalt_ko.py`와 `run-basalt-ko.bat`은 이 방식(`KO_MODE=system`)이 기본입니다. 금지 목록 방식은 `KO_MODE=bias`입니다. 자세한 결과는 [basalt/RESULTS-basalt-sysprompt.md](basalt/RESULTS-basalt-sysprompt.md), 시험 지시서는 [HANDOFF-basalt-sysprompt.md](HANDOFF-basalt-sysprompt.md)입니다.

### 윈도우 배치 파일에 넣는 예

```bat
set /a SRV_PORT=%PORT%+1
start "ko-filter-proxy" /min cmd /c "python "%~dp0ko_filter_proxy.py" --model "%MODEL_PATH%" --listen-host %HOST% --listen-port %PORT% --upstream-port %SRV_PORT% || pause"

llama-server.exe --model "%MODEL_PATH%" --host 127.0.0.1 --port %SRV_PORT% --jinja

taskkill /fi "WINDOWTITLE eq ko-filter-proxy*" /t /f >nul 2>&1
```

## 한계

- **로마자 대체**: 모델이 한자를 쓰려던 자리에 `하ikai`, `신분(신분)` 같은 어색한 로마자나 중복 표기가 가끔 남습니다. 한자는 사라지지만 문장이 완전히 매끈해지지는 않습니다.
- **중국어·일본어 출력 불가**: 필터가 켜진 동안은 번역을 요청해도 한자·가나를 출력하지 못합니다. 필요하면 요청에 `"ko_filter": "off"`를 넣거나 프록시를 거치지 않는 포트로 직접 요청하세요.
- **생각(reasoning) 구간도 함께 막힙니다.**
- `/v1/messages` 변환은 텍스트, 이미지, 도구 호출, thinking 블록을 다룹니다. 그 밖의 필드(`thinking` 설정 등)는 넘기지 않습니다. 요청을 해석하지 못하면 필터 없이 그대로 전달하고 로그를 남깁니다.
- **라틴 문자 혼입은 막지 못합니다.** Qwen 4는 필터와 무관하게 영어·베트남어 단어를 한글에 붙여 쓰는 경우가 있습니다(`거울처럼flat`).
- 시험한 것은 llama.cpp b12977의 Qwen4-35B-A3B와 Strata 0.2.25의 Qwen 3.8 Flash-Next, Qwen4-35B-A3B입니다. byte-level BPE(`gpt2` 방식) 토크나이저를 쓰는 다른 모델에서도 동작하도록 만들었지만 확인하지는 않았습니다.
- Strata용 옵션을 추가한 뒤의 프록시는 llama.cpp에서 금지 토큰 수(96,037개)만 다시 확인했고, 서버를 띄워 요청을 보내 보지는 않았습니다.
