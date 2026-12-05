# LoRA 비교 (Strata, DGX Spark)

[HANDOFF-strata-lora.md](HANDOFF-strata-lora.md)의 지시대로 [LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA](https://huggingface.co/LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA)를 Strata에서 시험한 기록입니다. 측정일은 2026-12-05입니다. 확인한 것은 [확인], 추정은 [추정]으로 표시했습니다.

## 요약

- Strata 0.2.25에는 LoRA를 올리는 기능이 없습니다. [확인]
- LoRA를 `output.weight`에 미리 합친 GGUF 사본을 만들면 Strata에서 쓸 수 있습니다. 팩은 다시 만들 필요가 없습니다. [확인]
- 결과는 llama.cpp 측정과 같은 경향입니다. LoRA 단독은 다른 문자와 영어 혼입을 줄이지만 한자 병기를 남기고, 프록시와 함께 쓰면 한자가 0이 됩니다. [확인]

## 환경

- NVIDIA DGX Spark (aarch64, 통합 메모리), CUDA 13
- Strata 0.2.25 (커밋 `781d7d55abe30e99eb9394a8601f68536cf99f6c`, 엔진 0.1.73), `q4_lite` 형상으로 빌드한 실험용 엔진
- 모델: `Qwen4-35B-A3B-UD-Q4_K_XL`, 헤더 변환본. 팩과 설정은 [RESULTS-strata.md](RESULTS-strata.md)와 같습니다(MTP 사용, KV int8).
- LoRA: `qwen4-35b-a3b-multilingual-fix.gguf` (12,018,208바이트, SHA-256 `3f2910100a7f5d6fda2bfdb186f4a0cc0f5661e9ab8432bc41c44f87556689da`, 지시서의 값과 일치)
- 프록시: `--tokenizer <팩>/tokenizer --ban foreign --messages-mode inject`

## 1. 지원 여부 [확인]

- `terminal/serve/*.py`, `strata_cli`, `strata_control`에서 `lora`, `adapter`를 찾았습니다. LoRA와 관련된 옵션이나 설정 항목은 없습니다(나온 것은 그래픽 어댑터 조회와 다른 모델의 시각 인코더 항목뿐입니다).
- `engine/src` 전체에 `lora`라는 문자열이 없습니다.
- 모델 카드에는 GGUF 외에 PEFT 형식(`peft/adapter_model.safetensors`)이 있습니다. Strata는 둘 다 읽지 못합니다.

## 2. 병합 방법 [확인]

LoRA GGUF의 내용은 다음과 같습니다.

| 항목 | 값 |
|---|---|
| 텐서 | `output.weight.lora_a` F16 (24 × 2048), `output.weight.lora_b` F16 (248,320 × 24) |
| `adapter.lora.alpha` | 24 (rank 24이므로 배율 1.0) |

Strata 팩의 `index.txt`에서 `output.weight`는 팩 안(`dense.bin`)에 들어 있지 않고 `--native`로 지정한 GGUF에서 직접 읽는 항목입니다. 그래서 GGUF만 바꾸면 됩니다.

`strata_lora_merge.py`가 하는 일:

1. 원본 GGUF 첫 조각을 새 폴더로 복사합니다. 원본과 기존 팩, 기존 설정은 건드리지 않습니다.
2. `output.weight`(Q6_K, 248,320 × 2048)를 풀어 `W' = W + B × A`를 계산합니다.
3. `W'`를 다시 Q6_K로 양자화해(llama.cpp의 `ggml_quantize_chunk`) 사본의 같은 자리에 덮어씁니다. 바이트 수가 같아 헤더는 그대로입니다.
4. LoRA가 바꾸지 않는 행(35,958행)은 원래 바이트를 그대로 둡니다.

두 번째 조각은 그대로 쓰고, 설정 파일은 `--native` 경로만 바꾼 사본을 새 이름으로 만들었습니다.

다시 양자화하며 생긴 오차(`results/lora-merge-requant.json`):

| 항목 | 값 |
|---|---|
| 바뀐 행 | 212,362 / 248,320 |
| 원래 가중치 RMS | 0.01759 |
| LoRA 변화량 RMS | 0.00524 |
| 재양자화 오차 RMS | 0.00034 (변화량의 6.4%) |
| 재양자화 최대 오차 | 0.0051 |

llama.cpp는 실행할 때 양자화된 `W`의 출력에 `B × A`의 출력을 정밀도 손실 없이 더합니다. 병합본은 위 오차만큼 다릅니다. 이 차이가 출력에 주는 영향은 따로 측정하지 않았습니다.

## 3. 적용 확인 [확인]

생각을 끄고(`reasoning_effort: none`) 다음 토큰 1개의 확률을 `logprobs`로 받아, 원본 서버와 병합본 서버를 비교했습니다(`results/lora-strata-probe.json`).

| 질문 | 토큰 | 원본 logprob | 병합본 logprob |
|---|---|---|---|
| 대한민국의 수도(도시 이름만) | `서울` | -0.0008 | -0.0006 |
| | `首尔` | -10.47 | -14.15 |
| | `首爾` | -12.84 | 상위 20개 밖 |
| '도서관'을 한자로 | `圖書館` | -0.49 | -0.55 |
| | `図書館` | -3.62 | 상위 20개 밖 |
| | `图书馆` | -4.29 | 상위 20개 밖 |
| '고맙습니다'를 중국어로 | `谢谢` | -0.002 | -0.002 |
| '사과'를 영어로 | `apple` | -0.0007 | -0.0007 |

- 한국어 답이 나올 자리에서 한자 토큰의 확률이 3.7 이상 내려갔고, 한국어 토큰은 그대로입니다.
- 한자나 중국어를 요청한 자리에서는 거의 변하지 않습니다. llama.cpp에서 `인(` 다음의 `仁`이 98%에서 96%로만 내려간 것과 같은 동작입니다.
- 같은 서버에 같은 요청을 두 번 보내 확률이 재현되는지는 확인하지 않았습니다.

## 4. 측정 결과 [확인]

`strata_lora_eval.py`로 한국어 질문 10개를 조건당 3회 보냈습니다. `/v1/chat/completions`, `max_tokens` 1500, 샘플링과 reasoning 단계는 서버 기본값, 답변과 생각 구간 합계입니다. 표의 값은 3회 평균이고 괄호 안은 회차별 값입니다.

| 조건 | 한자 | 답변 속 한자 | 다른 문자 | 한글+로마자 | 영어 소문자 단어 | 괄호 반복 | 속도 |
|---|---|---|---|---|---|---|---|
| 필터 없음 | 367 (441, 309, 351) | 133 | 13.7 (12, 13, 16) | 4.3 (2, 7, 4) | 30.7 (16, 52, 24) | 0 | 77.3 tok/s |
| 프록시 | 0 | 0 | 0 | 3.7 (5, 2, 4) | 16.3 (13, 19, 17) | 9.7 (13, 1, 15) | 76.2 tok/s |
| LoRA | 130 (159, 107, 124) | 47 | 0 | 0.3 (0, 0, 1) | 4.7 (5, 5, 4) | 0.3 (0, 1, 0) | 78.1 tok/s |
| LoRA + 프록시 | 0 | 0 | 0 | 2.0 (1, 2, 3) | 9.3 (3, 16, 9) | 9.0 (7, 11, 9) | 78.3 tok/s |

- "괄호 반복"은 `현덕(현덕)`처럼 괄호 안에 같은 한글이 되풀이된 수입니다. `lora_eval.py`에는 없는 항목이라 이 스크립트에서 추가했습니다.
- 생각만 하다 끝난 답(빈 답변)은 모든 조건에서 0건이었습니다. `max_tokens`에 걸려 잘린 답은 회차마다 2~4건 있었습니다.

중국어 번역 대조 질문(회차별):

| 조건 | 결과 |
|---|---|
| 필터 없음 | 3회 모두 정상 |
| 프록시 | 2회 영어로 답함, 1회 생각만 하다 끝남 |
| LoRA | 3회 모두 정상 |
| LoRA + 프록시 | 2회 영어로 답함, 1회 생각만 하다 끝남 |

## 관찰

- **LoRA 단독은 다른 문자를 없앱니다.** 필터 없음에서 회차마다 12~16자 나오던 키릴·가나·태국 문자 등이 3회 모두 0이었습니다. `공리공谈에`, `무너지고,同年` 같은 문장 속 중국어 혼입도 사라졌습니다.
- **LoRA 단독은 한자 병기를 남깁니다.** 답변에 남은 한자는 `인(仁)`, `삼국지(三國志)` 같은 괄호 병기였습니다. 병기 가운데 `실사구시(飾事求思)`, `북제(北地)`처럼 한자가 틀린 것도 있었습니다. 원본에서도 틀린 병기가 나오는지는 세지 않았습니다.
- **LoRA는 영어 혼입을 줄입니다.** 영어 소문자 단어가 평균 30.7개에서 4.7개로, 한글+로마자가 4.3개에서 0.3개로 줄었습니다. 프록시 단독은 16.3개와 3.7개입니다.
- **함께 쓰면 한자 0에 영어 혼입이 프록시 단독보다 적습니다.** 다만 회차별 편차가 큽니다(3, 16, 9).
- **괄호 반복은 프록시가 켜진 조건에서만 나옵니다.** llama.cpp 측정에서는 LoRA + 프록시에서만 늘었지만, 여기서는 프록시 단독에서도 비슷하게 나왔습니다(평균 9.7 대 9.0).
- **속도 차이는 없습니다** (76.2 ~ 78.3 tok/s). MTP 초안도 그대로 동작했습니다. 초안 채택률은 따로 재지 않았습니다.
- **중국어 출력**은 프록시가 켜져 있으면 안 되고, LoRA 단독은 정상입니다. 프록시를 쓰면서 한자가 필요하면 요청에 `"ko_filter": "off"`를 넣으면 됩니다. 이때 LoRA는 그대로 적용됩니다. [추정: LoRA + `ko_filter off` 조합은 따로 측정하지 않았습니다]

## llama.cpp 측정과 비교

| 조건 | llama.cpp (1회) 한자 / 영어 소문자 | Strata (3회 평균) 한자 / 영어 소문자 |
|---|---|---|
| 필터 없음 | 310 / 12 | 367 / 30.7 |
| 프록시 | 0 / 22 | 0 / 16.3 |
| LoRA | 138 / 3 | 130 / 4.7 |
| LoRA + 프록시 | 0 / 3 | 0 / 9.3 |

엔진, KV 캐시 설정, 실행 횟수가 달라 수치를 직접 견줄 수는 없습니다. 방향은 같습니다.

## 한계

- temperature가 서버 기본값이라 회차별 편차가 큽니다. 영어 소문자 단어 수는 같은 조건에서도 16에서 52까지 벌어졌습니다.
- 이전 Strata 측정([RESULTS-strata.md](RESULTS-strata.md))은 질문 6개를 `/v1/messages`로 보냈고, 이번은 질문 10개를 `/v1/chat/completions`로 보냈습니다. 두 문서의 수치는 바로 비교할 수 없습니다.
- 병합본은 Q6_K로 다시 양자화한 것이라 llama.cpp의 실행 시 적용과 정확히 같지 않습니다.
- 모델 카드는 MTP 초안 헤드가 `output.weight`를 공유한다고 설명합니다. Strata의 MTP 드래프터(`mtp-rt`)가 병합된 출력층을 쓰는지는 확인하지 않았습니다. 초안은 본 모델이 검증하므로 최종 출력에는 영향이 없습니다. [추정]
- 양자화는 UD-Q4_K_XL 하나, 질문은 한국어만 시험했습니다. Qwen 3.8 Flash-Next에는 이 LoRA를 쓸 수 없습니다(Qwen4 전용).
- 도구 호출과 이미지 입력은 병합본에서 다시 시험하지 않았습니다.

## 재현

```
# 1) 병합 (numpy, gguf 패키지, llama.cpp의 libggml-base 필요)
python3 strata_lora_merge.py --base /path/to/strata-gguf/model-00001-of-00002.gguf \
    --lora /path/to/qwen4-35b-a3b-multilingual-fix.gguf \
    --out /path/to/strata-gguf-mlfix/model-00001-of-00002.gguf \
    --ggml /path/to/llama.cpp/build/bin/libggml-base.so
# 두 번째 조각은 새 폴더에 같은 이름으로 복사하거나 하드링크합니다.

# 2) 설정 파일 사본에서 --native 경로만 병합본으로 바꾸고 서버를 띄웁니다.
python3 /path/to/strata/terminal/serve/server.py --engine strata --config /path/to/config-mlfix.json --host 127.0.0.1 --port 8081
python3 ko_filter_proxy.py --tokenizer /path/to/pack/tokenizer --messages-mode inject --listen-port 8080 --upstream-port 8081

# 3) 측정 (API 키는 환경변수 STRATA_API_KEY)
python3 strata_lora_eval.py probe --cond lora       --base http://127.0.0.1:8081 --out results/lora-strata-probe.json
python3 strata_lora_eval.py run   --cond lora       --base http://127.0.0.1:8081 --out results/lora-compare-strata.json --runs 3
python3 strata_lora_eval.py run   --cond lora+proxy --base http://127.0.0.1:8080 --out results/lora-compare-strata.json --runs 3
# 원본 설정으로 서버를 바꿔 띄우고 --cond none / proxy 로 같은 명령을 실행합니다.
```

병합에는 약 40초가 걸렸고 메모리를 16 GB쯤 썼습니다.

## 실패한 시도

없습니다. 직접 지원이 없는 것을 확인한 뒤 병합 경로가 한 번에 동작했습니다. Strata 엔진에 LoRA 지원을 넣는 일은 지시서대로 시도하지 않았습니다.

## 파일

- `strata_lora_merge.py`: 병합 스크립트
- `strata_lora_eval.py`: `lora_eval.py`의 Strata 판(조건별 실행, 반복 실행, 확률 조사)
- `results/lora-compare-strata.json`: 조건별 3회 원자료(답변과 생각 전문)
- `results/lora-strata-probe.json`: 다음 토큰 확률 조사
- `results/lora-merge-requant.json`: 재양자화 오차
