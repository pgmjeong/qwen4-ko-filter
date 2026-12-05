# Basalt에서 한자 억제 LoRA 두 가지 시험 결과

[HANDOFF-basalt-lora.md](../HANDOFF-basalt-lora.md)에 따라 2026-12-05에 DGX Spark에서 확인한 내용입니다. "확인"은 직접 실행해 본 것, "추정"은 근거는 있으나 실행으로 확인하지 못한 것, "미확인"은 하지 않은 것입니다.

## 결론

- **두 LoRA 모두 `.basalt` 팩에 넣을 수 있습니다(확인).** Basalt에는 LoRA 옵션이 없어, 팩 사본의 출력층을 직접 고쳤습니다. 원본 GGUF나 변환 도구는 필요 없습니다.
- **A(LPFchan 다국어)를 고릅니다.** 한국어 문맥에서 한자 토큰을 누르는 힘이 B의 두 배 이상이고(logprob -3.4 대 -1.5), 넓은 질문 24개에서 문장 속에 섞여 나온 중국어 낱말이 A는 0개였습니다.
- **LoRA만으로는 한자가 0이 되지 않습니다.** 남는 것은 거의 전부 `인(仁)`, `유비(劉備)` 같은 괄호 병기와 생각 구간의 한자입니다. 원본에서 보이던 `多头 어텐션`, `문제를引入합니다` 같은 문장 속 혼입은 A에서 보이지 않았습니다.
- **쓰임새에 따라 나뉩니다.**
  - 한자가 한 글자도 나오면 안 되는 경우: 프록시가 필요합니다. 프록시를 쓰면 A 병합 팩이든 원본 팩이든 0자입니다. 대신 한자를 써 달라는 요청은 모두 틀어집니다(0/8).
  - 한자 요청, `--parallel`, `/v1/messages` 직접 접속이 필요한 경우: A 병합 팩을 프록시 없이 씁니다. 괄호 병기는 남습니다.
- **측정의 한계**: 질문 6개 × 3회에서는 원본도 한자가 10자뿐이어서 LoRA의 효과가 드러나지 않았습니다. A를 고른 근거인 넓은 질문 24개는 조건당 1회 측정입니다.

## 환경

| 항목 | 값 |
|---|---|
| 장비 | DGX Spark (Linux aarch64, GB10, 통합 메모리 121 GB) |
| 엔진 | Basalt v0.6.2 (linux-arm64 배포본) |
| 원본 팩 | `Qwen3.8-FN-UD-Q4_K_XL.basalt`, 115,307,561,176바이트, SHA-256 `1e33bd4837ec26f5771509e3f8e2ab911af4562264e6fb8e0993d6711da00c01` |
| 서버 설정 | `max-context` 8192(기본값), 샘플링은 팩의 값, 그 밖의 옵션 없음. [RESULTS-basalt.md](RESULTS-basalt.md) 때와 같음 |
| 접속 | `/v1/messages` (프록시 조건은 `--messages-mode translate --bias-format object`) |

## LoRA 파일

| | A (다국어) | B (한자 Ridge) |
|---|---|---|
| 저장소 | LPFchan/Qwen3.8-Flash-Next-Multilingual-Fix-LoRA | 111iillil11iil/Qwen3.8-Flash-Next-Korean-Hanja-Ridge-LoRA |
| 저장소 리비전 | `ad1e6ed4` | `8fd5d659` |
| 파일 | `qwen3.8-flash-next-multilingual-fix.gguf` | `qwen3.8-flash-next-ko-hanja-ridge-lora-f32.gguf` |
| 크기 | 14,551,648바이트 | 1,004,352바이트 |
| SHA-256 | `27301c60b9113464997ac10734375c462e63ec2b91d7c92a331c814dfcb10b40` (카드의 값과 일치) | `7ed1f3406d7719e929e67686b5c3657a1dd3e304a856feb393c4c4e35df2cb28` |
| 텐서 | `output.weight.lora_a` 29 × 2560, `output.weight.lora_b` 248,320 × 29 | `output.weight.lora_a` 1 × 2560 (F32), `output.weight.lora_b` 248,320 × 1 (F32) |
| alpha / 랭크 | 29 / 29 (배율 1.0) | 1 / 1 (배율 1.0) |
| `lora_b`가 0이 아닌 행 | 223,465 | 55,328 (값은 모두 -4.8) |
| 보정값을 구한 모델 (카드) | 공식 가중치 | GSQ-RCO Q2_0 양자화 |
| 라이선스 (카드) | apache-2.0 | qwen-community-1.0 |

## 팩 구조와 적용 방법

확인한 것:

- **직접 지원 없음.** 배포본의 문서, `bin/basalt --help`, `serve/` 소스에 LoRA를 받는 옵션이 없습니다.
- **변환 도구 없음.** 문서는 `tools/convert/convert.py`(GGUF → `.basalt`)를 언급하지만 배포본에는 들어 있지 않습니다. 배포본의 `tools/`에는 팩을 읽고 쓰는 `model_file.py`만 있습니다.
- **팩 형식.** 64 KiB 머리(매직 `BASALTMF`, 버전 2, 구역 표)와 2 MiB 단위로 정렬된 구역들입니다. 구역 표의 각 항목은 이름, 위치, 크기, SHA-256을 갖습니다.
- **출력층 위치.** `meta` 구역의 `tensors["output.weight"]`가 형식 Q8_0, 모양 2560 × 248,320, 675,430,400바이트, `gguf` 구역 안 오프셋 0이라고 적고 있습니다. 파일 안 절대 위치는 78,527,856,640입니다. UD-Q4_K_XL 팩이지만 출력층은 Q8_0입니다.
- **출력층은 하나.** `meta.tensors`에 `output.weight`는 하나뿐이고, 초안(MTP) 구역의 텐서 목록(`mtp/dense.index`)에는 출력층이 없습니다. 초안 구역에 출력층 사본이 따로 없으므로 한 곳만 고치면 됩니다. Basalt 문서는 초안 디코딩이 출력을 바꾸지 않는다고 적고 있습니다(문서 기준, 초안 채택률 변화는 재지 않음).

적용 방법([basalt_lora_merge.py](basalt_lora_merge.py)):

1. 원본 팩을 새 이름으로 복사합니다.
2. `lora_b`가 0이 아닌 행만 Q8_0에서 풀어 `W' = W + B × A`를 계산합니다.
3. Q8_0으로 다시 양자화해 같은 자리에 덮어씁니다. 크기는 그대로입니다.
4. `gguf` 구역의 SHA-256을 다시 계산해 구역 표에 적습니다.

Q8_0은 계산이 단순해 numpy만으로 다시 양자화합니다(ggml의 `quantize_row_q8_0_ref`와 같은 계산). llama.cpp 라이브러리는 쓰지 않습니다.

무결성 검사: 구역 해시를 갱신한 병합 팩은 Basalt가 그대로 올렸습니다(확인). 해시를 갱신하지 않은 팩을 엔진이 거부하는지는 시험하지 않았습니다(미확인). 엔진 바이너리에 `section table hash mismatch` 문구가 있습니다.

## 병합 결과

| | A | B |
|---|---|---|
| 병합 팩 파일 | `Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt` | `Qwen3.8-FN-UD-Q4_K_XL-kohanja.basalt` |
| 크기 | 115,307,561,176바이트 (원본과 같음) | 115,307,561,176바이트 (원본과 같음) |
| SHA-256 | `5f2d0591853dbaf450f14a01fbdd381a8dd82a473bce3109bc5498c3badf2d27` | `0d6237c5096cd774a3cf0ade727e8a142455edf144b099bc71eb34aa025fa6f4` |
| 바뀐 행 | 223,465 | 55,328 |
| 출력층 밖에서 다른 바이트 | 0 (구역 표의 `gguf` 해시 제외) | 0 (구역 표의 `gguf` 해시 제외) |
| 바뀐 행의 가중치 RMS | 0.01312 | 0.01325 |
| LoRA 변화량 RMS | 0.003758 | 0.003917 |
| 다시 양자화한 오차 RMS | 0.0000764 | 0.0000762 |
| **오차 / 변화량** | **2.0%** | **1.9%** |

- 출력층이 Q8_0이어서 눈금이 촘촘합니다(바뀐 행의 눈금 중앙값 0.00024). LoRA 변화량은 눈금의 약 10배라 양자화 오차에 묻히지 않습니다. Strata 때(Q6_K, 6.4%)보다 오차 비율이 작습니다.
- 두 파일을 처음부터 끝까지 비교해, 다른 바이트가 출력층 안과 구역 표의 해시 32바이트에만 있음을 확인했습니다.
- 원자료: `results/basalt-lora-merge-A.json`, `-merge-B.json`, `-verify-A.json`, `-verify-B.json`.

## 적용 확인

Basalt는 `/v1/chat/completions`에서 `logprobs`와 `top_logprobs`(최대 20)를 줍니다. 생각을 끄고(`reasoning_effort: none`) 다음 토큰 1개의 logprob을 원본, A, B에서 받았습니다.

| 프롬프트 | 토큰 | 원본 | A | B |
|---|---|---|---|---|
| "'실학'을 한자 병기 형태로 한 번만 써줘" (한국어 문맥) | `實` | -7.71 | -11.15 | -9.17 |
| | `实` | -8.31 | 상위 20 밖 | -9.80 |
| | `実` | -9.33 | 상위 20 밖 | -10.82 |
| | `실` | -0.00 | -0.00 | -0.00 |
| "'도서관'을 한자로 쓰면? 한자만 답해" (한자 요청) | `圖書館` | -0.10 | -0.09 | -0.11 |
| | `図書館` (일본식) | -4.99 | -8.38 | -4.96 |
| "'고맙습니다'는 중국어로? 중국어 단어만" | `谢谢` | -0.01 | -0.01 | -0.01 |
| "'사과'는 영어로? 영어 소문자 단어만" | `apple` | -0.00 | -0.00 | -0.00 |

- 두 LoRA 모두 반영됐습니다. 한국어 문맥에서만 한자 토큰이 내려가고, 한자를 요청한 문맥에서는 거의 변하지 않습니다.
- **감점 크기는 A가 약 -3.4, B가 약 -1.5입니다.** 두 카드 모두 한자에 -4.8을 더한다고 적었지만, 이 프롬프트에서는 그보다 작았습니다. B는 Q2_0 양자화의 활성값에 맞춘 것이라 UD-Q4_K_XL에서 문맥 신호가 약하게 나오는 것으로 보입니다(추정).
- 원자료: `results/basalt-lora-probe.json`.

## 측정 결과

집계는 [basalt_lora_summary.py](basalt_lora_summary.py)로 다시 낼 수 있습니다.

### 가. 질문 6개 × 3회

| 조건 | 한자 (답변) | 한자 (생각) | 한자가 든 답변 | 한자가 든 생각 | 다른 문자 | 영어 소문자 단어 | 로마자 조각 | 괄호 반복 | 토큰 | tok/s |
|---|---|---|---|---|---|---|---|---|---|---|
| 필터 없음 | 10 | 20 | 3/18 | 3/18 | 0 | 0 | 0 | 0 | 26,845 | 53.0 |
| 프록시 | 0 | 0 | 0/18 | 0/18 | 0 | 0 | 0 | 2 | 33,135 | 51.3 |
| LoRA A | 13 | 76 | 3/18 | 4/18 | 0 | 0 | 0 | 0 | 35,047 | 55.7 |
| LoRA B | 28 | 110 | 5/18 | 4/18 | 0 | 0 | 0 | 0 | 33,787 | 54.7 |
| LoRA A + 프록시 | 0 | 0 | 0/18 | 0/18 | 0 | 0 | 0 | 0 | 36,936 | 52.8 |
| LoRA B + 프록시 | 0 | 0 | 0/18 | 0/18 | 0 | 0 | 0 | 6 | 30,198 | 51.6 |

회별 한자 수(답변 / 생각):

| 조건 | 1회 | 2회 | 3회 |
|---|---|---|---|
| 필터 없음 | 8 / 16 | 0 / 2 | 2 / 2 |
| LoRA A | 4 / 28 | 0 / 12 | 9 / 36 |
| LoRA B | 12 / 73 | 2 / 18 | 14 / 19 |

- **이 질문들에서는 LoRA의 효과가 보이지 않습니다.** 세 조건 모두 답변의 한자는 전부 괄호 병기였고(`인(仁)`, `예(禮)`, `유비(劉備)`), 문장 속 혼입은 원본에서도 0자였습니다. 회마다 0 ~ 14자로 흔들려서 10, 13, 28자의 차이를 LoRA 탓으로 볼 수 없습니다.
- 프록시를 거치면 원본, A, B 모두 0자입니다.
- 괄호 반복(`인(인)`)은 프록시 조건에서만 나왔습니다(18개 답변에서 0 ~ 6회).
- 속도는 조건 간 차이가 없습니다(51 ~ 56 tok/s).

### 나. 한자 요청

요청 8개: 도서관·학교, 온고지신, 천자문 첫 여덟 글자, 대한민국, 경제·사회, 人과 入의 차이, 중국어 간체 번역, 도구가 달린 도서관·학교 요청. 답변에 맞는 글자가 들어 있는지로 판정했습니다.

| 조건 | 맞게 답함 | 빈 답변 |
|---|---|---|
| 필터 없음 | 8/8 | 0 |
| LoRA A | 8/8 | 0 |
| LoRA B | 8/8 | 0 |
| 프록시 | 0/8 | 1 |
| LoRA B + 프록시 | 0/8 | 0 |

- LoRA 조건의 답변은 원본과 같은 글자였습니다(`圖書館 學校`, `溫故知新`, `天地玄黃 宇宙洪荒`, `大韓民國`, `我今天去图书馆。`).
- 프록시 조건은 한글로 되풀이하거나(`천지현황 우주홍황`), 영어로 바꾸거나(`Republic of Korea`), 빈칸을 냈습니다.
- LoRA A + 프록시의 한자 요청은 재지 않았습니다. 프록시가 한자를 금지하므로 결과는 같을 것으로 봅니다(추정).

### 다. 부작용

| 조건 | 영어 답변 | 코드 | 도구 호출 | 도구 결과 후속 턴 | 스트리밍 | 한국어 + 코드 |
|---|---|---|---|---|---|---|
| 필터 없음 | 2/2 | 2/2 | 정상 | 정상 | 정상 | 3/3 |
| LoRA A | 2/2 | 2/2 | 정상 | 정상 | 정상 | 3/3 |
| LoRA B | 2/2 | 2/2 | 정상 | 정상 | 정상 | 3/3 |

- "한국어 + 코드"는 한국어 답변에 영어 용어와 코드가 꼭 들어가야 하는 질문 3개입니다(리스트 컴프리헨션, `git rebase`와 `git merge`, `curl`로 상태 코드 확인). 필요한 명령과 코드가 답변에 들어 있는지로 판정했습니다. A가 영어 소문자 단어를 감점하지만 용어와 코드는 온전했습니다.
- 도구 결과에 한자(`首尔`, `晴朗`)를 넣은 후속 턴에서 원본은 `맑음 (晴朗)`으로 한자를 옮겨 적었고, A와 B는 한글로만 답했습니다(각 1회).

### 라. 프록시가 못 하던 것

| 항목 | 결과 |
|---|---|
| `/v1/messages`로 Basalt에 직접 접속 | 가 ~ 마의 LoRA 조건이 모두 이 방식입니다. 변환 없이 동작합니다. |
| `--parallel 2`에서 동시 요청 2개 (A 병합 팩) | 둘 다 정상 응답 (3,171토큰 / 2,521토큰, 한자 0자) |
| `--parallel 2`에서 동시 요청 2개 (B 병합 팩) | 둘 다 정상 응답 (3,176토큰 / 526토큰, 한자 0자) |
| `--parallel 2` + 프록시 | HTTP 400 `logit_bias: not supported with parallel slots (--parallel)` |

### 마. 넓은 한국어 질문 24개 (조건당 1회)

소프트웨어, 통계, 과학, 교육, 경제, 역사, 문학, 철학, 법, 한의학, 디자인, 요리, 여행, 생활 등 24개 질문입니다. `max_tokens` 2500.

| 조건 | 한자 (답변) | 그중 문장 속 | 그중 괄호 병기 | 한자가 든 답변 | 한자 (생각) | 한자가 든 생각 |
|---|---|---|---|---|---|---|
| 필터 없음 | 172 | 110 | 62 | 8/24 | 296 | 6/24 |
| LoRA A | 101 | 22 | 79 | 5/24 | 102 | 2/24 |
| LoRA B | 95 | 31 | 64 | 7/24 | 509 | 5/24 |

"문장 속"은 괄호 밖에 나온 한자입니다. 질문별로 보면 다음과 같습니다.

| 조건 | 문장 속 한자가 나온 질문 |
|---|---|
| 필터 없음 | 어텐션 설명(2), 분수 덧셈(2), 메이지 유신(2), 한의학(72), 고사성어(2), 이름 글자(30) |
| LoRA A | 이름 글자(22) |
| LoRA B | 한의학(2), 이름 글자(29) |

- "이름 글자" 질문(한국인 이름에 자주 쓰이는 글자와 의미)은 한자를 적는 것이 맞는 답입니다. 이것을 빼면 **의도하지 않은 문장 속 혼입은 원본이 5개 답변(80자), A가 0개, B가 1개 답변(2자)**입니다.
- 원본의 혼입 예: `## 5.多头 어텐션`, `분모가 다른 문제를引入합니다`, `도쿠가와 막부의封建 질서를`. B의 혼입 예: `기의推动, 즉 기의 추진력`.
- 괄호 병기는 세 조건 모두 비슷하게 남습니다(62 ~ 79자). 유교·불교·도교 비교, 한의학, 고사성어처럼 한자어를 다루는 질문에서 나옵니다.
- 생각 구간의 한자는 A가 가장 적습니다. B는 원본보다 많았는데, 한 번의 측정이라 B가 늘렸다고 볼 수는 없습니다.
- 영어 소문자 단어 수(코드 블록 제외)는 원본 35, A 70, B 149였습니다. 코드와 영어 용어가 들어가는 질문이 섞여 있고 조건당 1회라, 이 수치로 A가 영어 혼입을 줄이는지는 판단할 수 없습니다. 한글에 붙은 로마자 조각은 0 ~ 1개였습니다.

## 관찰

- **LoRA는 감점이고 프록시는 금지입니다.** A는 한국어 문맥에서 한자 토큰을 약 3.4만큼 내리지만, 모델이 한자를 강하게 원하는 자리(괄호 병기 `인(仁)`)에서는 그대로 나옵니다. 약하게 새던 자리(문장 속 중국어 낱말)는 막습니다.
- **남는 한자의 자리.** 답변에서는 괄호 병기가 대부분이고, 생각 구간에서는 초안을 쓰며 병기하거나(`인(仁)과 예(禮)`) 중국어로 메모하는 경우(`三省六部制`, `汉字,律令制`)입니다.
- **A와 B의 차이.** logprob 변화는 A가 두 배 이상 큽니다. 넓은 질문의 문장 속 혼입은 A 0개, B 1개로 둘 다 원본(5개)보다 적습니다. A는 한자 외에 다른 문자와 영어 단어도 다루고, B는 한자만 다룹니다.

## 어느 쪽을 쓸지

**A 병합 팩을 고릅니다.** 근거는 다음과 같습니다.

- 한국어 문맥의 한자 감점이 B보다 큽니다(확인, 프롬프트 1개).
- 넓은 질문에서 문장 속 혼입이 없었고, 생각 구간의 한자도 가장 적었습니다(확인, 1회 측정).
- 한자 요청 8/8, 부작용 없음은 B와 같습니다(확인).
- 공식 가중치에서 만든 보정값이고 라이선스가 apache-2.0입니다(카드 기준).

**프록시와의 관계**:

| 요구 | 권하는 구성 |
|---|---|
| 한자가 한 글자도 나오면 안 됨 | 프록시 (원본 팩이든 A 병합 팩이든 0자). 한자 요청은 포기해야 함 |
| 한자를 써 달라는 요청도 받아야 함 | A 병합 팩, 프록시 없음. 괄호 병기와 생각 구간의 한자는 남음 |
| `--parallel`을 써야 함 | A 병합 팩, 프록시 없음 (프록시는 거부됨) |
| 문장 속 중국어 낱말만 없애면 됨 | A 병합 팩, 프록시 없음 |

A 병합 팩에 프록시를 함께 쓰는 것은 손해가 없지만(0자, 속도 차이 없음), 프록시가 이미 한자를 금지하므로 한자에 관해서는 이득도 확인되지 않았습니다. 괄호 반복은 원본 + 프록시 2회, A + 프록시 0회, B + 프록시 6회였는데, 표본이 작아 LoRA의 효과라고 말하기는 어렵습니다.

## 오프라인 윈도우 PC로 옮기는 방법

### 가져가는 방법 (기본)

가져갈 파일:

| 항목 | 값 |
|---|---|
| 파일 | `Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt` (A 병합 팩) |
| 크기 | 115,307,561,176바이트 (107.4 GiB) |
| SHA-256 | `5f2d0591853dbaf450f14a01fbdd381a8dd82a473bce3109bc5498c3badf2d27` |

병합 팩은 Spark에 그대로 남겨 두었습니다. 이동식 저장장치로의 복사는 하지 않았습니다.

exFAT 저장장치로 복사할 때:

- Spark의 커널에 exFAT 모듈이 있습니다(확인: `modinfo exfat`). 마운트는 데스크톱의 자동 마운트나 `sudo mount -t exfat /dev/sdX1 /mnt/usb`로 됩니다. 실제 저장장치를 꽂아 보지는 않았습니다(미확인).
- `mkfs.exfat`, `fsck.exfat`(exfatprogs)은 설치돼 있지 않습니다. 포맷이나 검사를 Spark에서 하려면 필요하지만, 이미 포맷된 저장장치에 복사만 하는 데는 필요 없습니다.
- exFAT는 4 GiB를 넘는 파일을 담을 수 있습니다. FAT32로 포맷된 저장장치에는 이 파일이 들어가지 않습니다.
- 복사 뒤에는 저장장치를 안전하게 꺼내기 전에 저장장치 쪽 파일의 해시를 확인합니다: `sha256sum /mnt/usb/Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt`. Spark의 내장 SSD에서는 107 GiB를 읽어 해시를 내는 데 4 ~ 8분 걸렸습니다. 이동식 저장장치에서는 그 장치의 읽기 속도에 달렸습니다.

윈도우에서:

- 복사가 온전한지 확인: `certutil -hashfile X:\path\Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt SHA256` 또는 PowerShell의 `Get-FileHash`. 위의 값과 같아야 합니다.
- 병합 팩으로 띄우기: 팩 경로만 바꿉니다. `basalt_config.json`을 쓰면 `"model"` 값을, 명령줄이면 `--model` 값을 병합 팩 경로로 바꿉니다. [run-basalt-ko.bat](run-basalt-ko.bat)는 `serve --config basalt_config.json`으로 띄우므로 그 설정 파일의 `"model"`만 고치면 됩니다.
- 원본으로 되돌리기: 같은 값을 원본 팩 경로로 되돌립니다. 원본 팩은 고치지 않았습니다.
- 팩 이름에 묶인 다른 설정은 찾지 못했습니다. 전문가 배치 프로파일은 팩 파일 이름이 아니라 모델 구조 이름으로 고릅니다(`data/profiles/qwen4exp-48x512.prof`).
- **병합 팩 안의 이름은 원본과 같습니다.** `meta`의 `name`을 고치지 않았으므로 서버의 `/health`와 모델 목록에는 `Qwen3.8-Flash-Next UD-Q4_K_XL`로 나옵니다. 어느 팩이 떠 있는지는 설정의 경로나 파일 해시로 구분해야 합니다.

플랫폼 차이:

- 팩 형식은 플랫폼별로 나뉘어 있지 않습니다. 문서는 하나의 형식(버전 2)만 설명하고, 읽는 코드(`tools/model_file.py`)는 바이트 순서를 리틀 엔디언으로 고정해 읽습니다. arm64와 x64 모두 리틀 엔디언입니다.
- 이 병합 팩을 윈도우에서 실제로 띄워 보지는 않았습니다(미확인). Basalt 문서는 윈도우 빌드의 품질을 측정하지 않았고, 빌드마다 탐욕 디코딩 결과가 다를 수 있다고 적고 있습니다. Spark의 측정 수치가 윈도우에서 그대로 나온다고 볼 수는 없습니다.

프록시를 함께 쓸지는 위의 "어느 쪽을 쓸지" 표를 따릅니다. 프록시 없이 쓰려면 Basalt를 직접 띄우거나 `set KO_FILTER=0`으로 실행합니다.

### 오프라인에서 다시 만드는 방법 (예비)

병합 팩을 옮길 수 없을 때를 위한 것입니다. **윈도우에서 돌려 보지 않았습니다(미확인).**

- 필요한 것: Python 3.9 이상과 numpy. Basalt의 `.venv`에 numpy가 들어 있으므로(`requirements.txt`) 그 파이썬으로 돌릴 수 있을 것으로 봅니다(추정). 다른 패키지나 라이브러리 파일은 쓰지 않습니다.
- 미리 가져갈 것: [basalt_lora_merge.py](basalt_lora_merge.py)와 LoRA 파일(A는 14 MiB).
- 입력: 원본 팩 경로(SHA-256 `1e33bd48…a00c01`이어야 함), LoRA 파일. 출력: 새 팩 파일.
- 디스크: 새 팩만큼(107.4 GiB)과 여유 1 GiB.
- 걸린 시간(Spark, 내장 SSD): 복사 4.5분, 병합과 해시 1 ~ 2분, 비교 검증 4.5 ~ 8.5분.

```
.venv\Scripts\python basalt_lora_merge.py merge  --pack X:\Qwen3.8-FN-UD-Q4_K_XL.basalt --lora qwen3.8-flash-next-multilingual-fix.gguf --out X:\Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt
.venv\Scripts\python basalt_lora_merge.py verify --pack X:\Qwen3.8-FN-UD-Q4_K_XL.basalt --out X:\Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt
```

- 다시 만든 팩의 해시가 Spark의 병합 팩과 같은지는 알 수 없습니다. 계산은 원소별 곱셈과 덧셈, 반올림뿐이어서 같을 가능성이 있지만(추정), 랭크 29의 행렬 곱은 numpy가 쓰는 BLAS에 따라 마지막 자리가 달라질 수 있습니다.
- 해시가 다르면 `verify`의 출력으로 확인합니다: `rows_changed`가 223,465, `bytes_differing_elsewhere`가 0, `merged_gguf_section_hash_matches_table`이 true여야 합니다. `merge`가 출력하는 `requant_error_over_delta`는 0.02 근처여야 합니다.
- 해시가 다른 팩에는 Spark의 측정 결과가 그대로 적용된다고 볼 수 없습니다.

## 한계

- 넓은 질문 24개는 조건당 1회입니다. A와 B의 순위를 가른 수치(문장 속 혼입 0개 대 1개)는 차이가 작습니다.
- 질문 6개 × 3회에서는 원본의 한자가 적어 LoRA의 효과를 볼 수 없었습니다.
- logprob 확인은 프롬프트 5개, 조건당 1회입니다.
- `max-context` 8192에서만 쟀습니다. 긴 문맥, 이미지 입력, 긴 도구 사용 세션은 재지 않았습니다.
- 초안(MTP) 채택률이 병합으로 달라지는지는 재지 않았습니다. 속도는 조건 간 차이가 없었습니다.
- 넓은 질문에서 조건마다 6 ~ 8개 답변이 `max_tokens`(2500)에서 끊겼습니다.
- 윈도우에서는 아무것도 실행하지 않았습니다.

## 실패한 시도

- 없습니다. 직접 지원과 변환 도구가 없음을 확인한 뒤 팩을 직접 고치는 경로로 갔고, 첫 시도에서 됐습니다.

## 재현

```
# 병합과 검증 (A)
python3 basalt/basalt_lora_merge.py merge  --pack /path/to/Qwen3.8-FN-UD-Q4_K_XL.basalt --lora /path/to/qwen3.8-flash-next-multilingual-fix.gguf \
        --out /path/to/Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt --report results/basalt-lora-merge-A.json
python3 basalt/basalt_lora_merge.py verify --pack /path/to/Qwen3.8-FN-UD-Q4_K_XL.basalt --out /path/to/Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt \
        --report results/basalt-lora-verify-A.json

# 서버 (포트 8081) 와 프록시 (포트 8090)
LD_LIBRARY_PATH=/path/to/cuda/lib64 bin/basalt serve --model /path/to/PACK.basalt --host 127.0.0.1 --port 8081 --api-key-file /path/to/api-key
python3 ko_filter_proxy.py --ids-file basalt/qwen38-flash-next.foreign.ids.json --messages-mode translate --bias-format object \
        --listen-port 8090 --upstream-port 8081

# 측정 (API 키는 환경변수 STRATA_API_KEY). COND 는 nofilter, proxy, loraA, loraB, loraA+proxy, loraB+proxy
python3 basalt/basalt_lora_eval.py probe  --base http://127.0.0.1:8081 --cond COND --route chat --out results/basalt-lora-probe.json
python3 basalt/basalt_lora_eval.py main   --base http://127.0.0.1:8081 --cond COND --runs 3 --out results/basalt-lora-main.json
python3 basalt/basalt_lora_eval.py hanreq --base http://127.0.0.1:8081 --cond COND --out results/basalt-lora-hanreq.json
python3 basalt/basalt_lora_eval.py side   --base http://127.0.0.1:8081 --cond COND --out results/basalt-lora-side.json
python3 basalt/basalt_lora_eval.py kocode --base http://127.0.0.1:8081 --cond COND --out results/basalt-lora-kocode.json
python3 basalt/basalt_lora_eval.py wide   --base http://127.0.0.1:8081 --cond COND --max-tokens 2500 --out results/basalt-lora-wide.json
# --parallel 2 로 띄운 서버에서
python3 basalt/basalt_lora_eval.py parallel --base http://127.0.0.1:8081 --cond COND --out results/basalt-lora-parallel.json

# 표
python3 basalt/basalt_lora_summary.py
```

새로 만든 스크립트: `basalt/basalt_lora_merge.py`, `basalt/basalt_lora_eval.py`, `basalt/basalt_lora_summary.py`.

원자료: `results/basalt-lora-main.json`, `-hanreq.json`, `-side.json`, `-kocode.json`, `-wide.json`, `-parallel.json`, `-probe.json`, `-merge-A.json`, `-merge-B.json`, `-verify-A.json`, `-verify-B.json`.
