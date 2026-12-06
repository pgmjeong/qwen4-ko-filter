# 결과: Strata 0.2.28(공식 Qwen4 엔진)에서 한자 억제 다시 확인

[HANDOFF-strata-0.2.28.md](HANDOFF-strata-0.2.28.md)의 결과입니다. 표기는 다음과 같습니다.

- **[확인]** 이 Spark에서 직접 실행하거나 파일을 열어 본 것
- **[코드]** 0.2.28 소스나 문서를 읽고 안 것 (실행으로 확인하지는 않음)
- **[추정]** 근거는 있지만 확인하지 않은 것
- **[미확인]** 확인하지 못한 것

원자료는 `results/strata028-*.json`입니다.

## 결론

**오프라인 윈도우 PC(V100)에 권하는 구성**

| 항목 | 권장 |
|---|---|
| 엔진 패키지 | `strata-q4-lite-0.1.75.1-windows-x86_64-cuda-cuda12.tar.gz` (sm_70 들어 있음, 최소 드라이버 576.02). cuda13 패키지는 sm_75부터라 V100에서 돌지 않음 |
| 모델 파일 | Unsloth `Qwen4-35B-A3B-UD-Q4_K_XL` 원본 2조각 그대로. 변환본이나 손으로 만든 pack은 필요 없음 |
| 한자 억제 | 프록시 금지 목록: `ko_filter_proxy.py --tokenizer <pack>/tokenizer --messages-mode inject --ban foreign` |
| LoRA 병합본 | 권하지 않음 (효과 작음, 프록시와 겹쳐도 나아지지 않음, 0.2.28에서 MTP가 꺼지는 결함이 있으나 `model_name`을 바꾸면 켜짐) |
| S6 지시만 | 권하지 않음 (Qwen4에서는 한자가 58%만 줄어듦) |

- **[확인] 0.2.28은 Qwen4 원본 GGUF를 그대로 씁니다.** setup이 엔진용 보기(`trunk40.gguf`), pack, expert profile을 원본 폴더를 건드리지 않고 CPU로 만들고, MTP 드래프트 층은 Qwen 원본 체크포인트에서 받아 만듭니다(인터넷 필요, 없으면 MTP 끔).
- **[확인] `logit_bias`는 0.2.25 때와 같이 동작합니다.** `/v1/chat/completions`와 `/v1/messages` 모두, pairs와 object 형식 모두, 9만 6천 개 목록, 동시 요청에서 정상입니다. 금지 목록도 0.2.25 것과 같습니다.
- **[확인] 프록시를 붙이면 한자와 다른 문자가 0입니다**(질문 6개 × 3회, chat 1회, 도구·후속 턴·스트리밍). 속도 손실은 없습니다(78.0 → 78.7 tok/s, MTP 켬).
- **주의.** 금지 목록은 괄호 병기 자리에서 엉뚱한 대체물(`유비( lưu비 )`)이나 드물게 반복 루프를 만들고, 바이트 조각으로 조립되는 희귀 한자(CJK 확장 B)는 막지 못합니다(5.4절).
- **엔진 버전.** 인계 문서가 예상한 0.1.74가 아니라 엔진 0.1.75.1, Control 0.1.75.2입니다.
- 오프라인 설치에 필요한 파일 표는 8.1절에 있습니다.

## 1. 환경

| 항목 | 값 |
|---|---|
| 하드웨어 | NVIDIA DGX Spark (GB10, sm_121, 통합 메모리 121 GB) |
| OS, 드라이버 | Ubuntu 24.04.5 LTS aarch64, NVIDIA 580.178.04, CUDA 13.0 |
| Strata 저장소 | 태그 `v0.2.28`, 커밋 `e654c31512de7dce66cd767c210ffb28d8e26fb9` |
| Terminal / Control | 0.1.75.2 (`strata --version`: `strata 0.2.28 (build 0.1.75.2; python 3.12.15)`) |
| Qwen4 엔진 | `strata-q4-lite` **0.1.75.1**, 커밋 `ecd2427a19c2`, linux-aarch64 cuda13 패키지 |
| 모델 | Unsloth `Qwen4-35B-A3B-UD-Q4_K_XL` 원본 2조각 (SHA-256은 7절 표) |
| MTP | Strata setup이 `Qwen/Qwen4-35B-A3B`의 `mtp.*` 텐서로 만든 `mtp-rt` (켬, `--spec 3`) |
| 측정 설정 | 컨텍스트 262144, KV int8, 그림 끔, 동시 요청 1 (Qwen4는 한 번에 한 요청, 2절) |
| 프록시 | 이 저장소의 `ko_filter_proxy.py` (고치지 않음) |

**인계 문서와 다른 점.** 인계 문서는 Qwen4 엔진을 0.1.74로 적었지만, 0.2.28 릴리스에 든 엔진은 0.1.75.1이고 Control은 0.1.75.2입니다 **[확인]** (`SHA256SUMS.txt`, `install-manifest.txt`, 패키지의 `BUILD.json`). 0.2.26 ~ 0.2.28 릴리스 노트는 저장소 `docs/`에 없어서 노트 내용은 대조하지 못했습니다.

**0.2.25 설치는 그대로 두었습니다.** 0.2.28은 다른 폴더(데이터 폴더, Terminal, 실행 설정 모두 따로)에 설치했고 포트 8085에서 측정했습니다. 다만 첫 setup이 공용 설정 파일(`~/.config/strata/settings.json`의 `installs` 목록)을 따라 0.2.25 Terminal 폴더에 실행 설정 파일을 썼습니다. 원래 파일은 setup이 `.bak`으로 남겨 두었기 때문에 바로 되돌렸고, 그 뒤로는 `XDG_CONFIG_HOME`을 따로 주어 격리했습니다 (9절).

## 2. 띄우는 방법 (인계 문서 1번)

- **[확인] Terminal의 `strata launch`가 정식 경로입니다.** 앱 없이 서버만 띄웁니다.

  ```bash
  strata launch --family qwen4-35b-a3b --model UD-Q4_K_XL --model-path /path/to/UD-Q4_K_XL \
      --context 32k --vision off --port 8085 --access local --no-tui --yes [--api-key-env STRATA_API_KEY]
  ```

  `--plan`을 붙이면 아무것도 바꾸지 않고 계획만 보여 줍니다. 이 Spark에서 계획은 "Nothing to download: your model files are used where they are", "drafting MTP sidecar (on)"였습니다. 기본 포트는 8080입니다.
- **[확인] 예전 방식도 그대로 쓰입니다.** setup이 만드는 시작 스크립트(`run-qwen4-35b-a3b-ud-q4_k_xl.sh`)의 내용이 `serve/server.py --engine strata --config <실행 설정 JSON> --port 8080`입니다. 측정은 이 방식으로 `--host 127.0.0.1 --port 8085`를 주어 했습니다. `server.py` 자체의 기본 포트는 8095입니다.
- **[확인] API 키.** `server.py --api-key KEY` 또는 환경변수 `STRATA_API_KEY`. 측정은 환경변수로 넘겼습니다. 루프백에서만 들을 때는 키 없이도 됩니다(`--no-api-key`) **[코드]**.
- **[확인] 엔드포인트.** `/v1/chat/completions`, `/v1/messages` 둘 다 응답했습니다. 그 밖에 `/v1/messages/count_tokens`, `/v1/responses`, `/v1/models`, `/health`가 있습니다 **[코드]**.
- **[확인] 동시 요청.** `--parallel 2`를 주어도 계획에 "Qwen4-35B-A3B answers one request at a time here, so --parallel 2 is not used. Other requests wait their turn."이라고 나옵니다. 두 요청을 한꺼번에 보내면 둘 다 성공하고 차례로 처리됩니다(3절).
- **[확인] 설치.** Terminal은 `install.sh`(윈도우는 `install.ps1`)로 설치하고, 엔진은 `strata components install-file <엔진 tar.gz>`로 인터넷 없이 넣을 수 있습니다. 서명과 파일별 해시를 검사한 뒤 엔진을 한 번 시험 실행합니다.

## 3. 원본 GGUF를 그대로 쓰는가 (인계 문서 2번)

- **[확인] 그대로 씁니다.** 헤더 변환본이나 손으로 만든 pack이 필요 없습니다. `strata scan <폴더>`가 두 조각을 알아보고 "can start"라고 답하며, setup(`strata install --family qwen4-35b-a3b --model UD-Q4_K_XL --gguf-dir <폴더>`)이 원본 폴더를 건드리지 않고 나머지를 만듭니다.
- **[확인] setup이 만드는 것** (데이터 폴더 `models/qwen4-35b-a3b/prepared/UD-Q4_K_XL/` 아래, 합계 약 25 GB, 이 Spark에서 CPU로 약 3분):
  - `trunk40.gguf` 24,125,226,112바이트: 원본 조각 1에서 MTP 블록을 빼고 텐서를 나눈 엔진용 보기 (`tools/qwen4_split_gguf.py`). 0.2.25 때 손으로 하던 변환을 setup이 합니다.
  - `packs/<이름>/`: 토크나이저와 엔진용 변환 텐서 (`tools/iq_pack.py --compat-bf16`, 0.75 GiB 안팎)
  - `expert-profile-40x256.bin` 81,944바이트
  - `mtp-rt/` (MTP 켬일 때) `dense.bin` 69,106,688 + `experts.bin` 855,638,016바이트
- **[확인] MTP 드래프트 층.** Unsloth 저장소의 MTP 파일을 쓰지 않습니다. setup이 Qwen 원본 체크포인트 `Qwen/Qwen4-35B-A3B`에서 `mtp.*` 텐서 31개(1.72 GB)만 범위 요청으로 받아 Q8_0으로 묶은 뒤 `mtp-rt`를 만듭니다. 받는 곳은 setup이 몇 초 재서 고릅니다. 이 Spark에서는 ModelScope(`https://www.modelscope.cn/models/Qwen/Qwen4-35B-A3B/resolve/master/`)가 골라졌습니다. Hugging Face는 고정 리비전 `849378c8db0d4537b7c6731738147378729d8920`을 쓰고, ModelScope는 `master`를 받되 텐서마다 고정 SHA-256으로 검사합니다 **[코드]**. 인터넷이 없으면 MTP를 끄고 진행합니다(경고만). `--mtp on`으로 다시 setup하면 그때 받습니다.
- **[확인] 그림(mmproj).** 고정 파일은 `mmproj-BF16.gguf`(902,822,144바이트, Unsloth 저장소 루트)입니다. 이 Spark에 있던 것은 `mmproj-F16.gguf`라 setup이 "missing"으로 보고 그림을 끈 채 진행했습니다. 그림 기능은 받지 않았고 확인하지 않았습니다 **[미확인]**. 엔진은 `strata-vision`을 CPU로 돌립니다 **[코드]**.
- **[확인] 해시 검사.** setup은 조각마다 SHA-256을 다시 계산합니다. 원본 두 조각은 고정값과 같았습니다.

## 4. `logit_bias` (인계 문서 3번)

모두 **[확인]**입니다(`strata028_checks.py`, `results/strata028-checks.json`). 0.2.25 문서의 `Hello`(토큰 9419) 예를 그대로 썼습니다. 생각은 끄고(`reasoning_effort: none` / `thinking: disabled`), `temperature` 0입니다.

| 확인할 것 | `/v1/chat/completions` | `/v1/messages` |
|---|---|---|
| bias 없음 | `Hello` | `Hello` |
| object 형식 `{"9419": -100}` | `Hi` | `Hi` |
| pairs 형식 `[[9419, false]]` | `Hi` | `Hi` |
| 어휘 밖 ID (999999) | HTTP 400 `token ID outside the model vocabulary` | HTTP 400 `logit_bias ID outside vocabulary, duplicated, or missing ':'` |
| 금지 목록 전체 96,037개 (pairs, 요청 약 1.2 MB) | - | 200, 정상 답 |
| 금지 목록 전체를 실은 요청 2개를 동시에 (messages pairs + chat object) | 200 | 200 (둘 다, 합계 2.2초) |
| 프록시(`--messages-mode inject --ban foreign`) 경유 같은 확인 | 같은 결과 | 같은 결과 |

- **[확인] 엔진.** GGUF 빌드는 `strata`(0.1.75.1) 프로그램으로 돕니다. 측정 중 실제로 떠 있던 프로세스로 확인했습니다. MTP를 켜도 bias가 적용됩니다(MTP 켠 서버에서 위 결과).
- **[확인] 동시 요청과 여러 사용자.** Qwen4는 이 버전에서 한 번에 한 요청만 처리하고 나머지는 줄을 섭니다(`--parallel` 무시, 2절). 동시 요청에서 bias가 거부되거나 섞이는 일은 없었습니다. 여러 GPU 구성은 문서에 "not validated"라고 적혀 있고 확인하지 않았습니다 **[미확인]**.
- **[확인] 금지 목록과 어휘.** 0.2.28 setup이 만든 pack의 `tokenizer/vocab.json`은 0.2.25 때 pack의 것과 내용이 같고, 이것으로 다시 만든 `--ban foreign` 목록도 96,037개로 0.2.25 목록과 같습니다. 그래서 프록시의 기존 사용법(`--tokenizer <pack>/tokenizer --messages-mode inject --ban foreign`)을 그대로 씁니다.
- **[코드] 형식 제한.** 값은 -100 ~ 100의 유한수, pairs의 `false`는 -100과 같음, 같은 ID 중복이나 어휘 전체 금지는 400 (`docs/LOGIT_BIAS.md`).

## 5. 측정 (인계 문서 4번, 5번)

### 5.1 방법

- `strata_eval.py`(0.2.25와 같은 한국어 질문 6개, 도구 호출·후속 턴·스트리밍 확인 포함), `max_tokens` 4000(0.2.25와 같음), 샘플링과 생각 단계는 서버 기본값(effort high).
- 조건마다 `/v1/messages`로 **3회**, `/v1/chat/completions`로 1회(`--route chat --no-tools`).
- 집계는 `strata028_summary.py`. 한자·다른 문자는 답변과 생각 구간 합계, "답변 속 한자"는 답변만입니다. 한글+로마자(`거울처럼flat` 꼴), 영어 소문자 단어, 괄호 반복(`현덕(현덕)` 꼴)은 `strata_lora_eval.py`와 같은 정규식으로 답변에서 셉니다. tok/s는 엔진이 보고한 생성 속도의 토큰 가중 평균입니다.
- 서버: 원본 GGUF + MTP 켬(none, proxy, s6), 병합 GGUF(lora, lora+proxy). **병합 GGUF 서버는 MTP가 꺼진 채 돌았습니다**(6.3절의 0.2.28 결함). 그래서 속도 비교용으로 원본 GGUF + MTP 끔을 1회 더 쟀습니다(none-nomtp).
- 프록시: proxy와 lora+proxy는 `--tokenizer <pack>/tokenizer --messages-mode inject --ban foreign`, s6은 `--no-bias --system-append basalt/sysprompt/S6.txt`.

### 5.2 결과 [확인]

괄호 안은 회차별 값입니다. 원자료 `results/strata028-<조건>-r<N>.json`, `-chat.json`, 집계 `results/strata028-summary.json`.

| 조건 | 경로 | 회 | 한자 | 답변 속 한자 | 다른 문자 | 한글+로마자 | 영어 소문자 단어 | 괄호 반복 | 잘린 답 | 생성 토큰 | tok/s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| none | messages | 3 | 387.3 (370, 400, 392) | 129.7 | 26.3 (키릴 28, 가나 45, 태국 3, 아랍 3) | 3.7 | 11.0 | 0 | 0 | 9,769 | 78.0 |
| none | chat | 1 | 505 | 218 | 34 (키릴) | 22 | 242 | 0 | 1 | 12,946 | 80.6 |
| proxy | messages | 3 | **0 (0, 0, 0)** | 0 | **0** | 18.7 (1, 54, 1) | 112.0 (7, 298, 31) | 2.7 | 1 | 10,281 | 78.7 |
| proxy | chat | 1 | **0** | 0 | **0** | 2 | 14 | 4 | 0 | 8,150 | 77.0 |
| s6 | messages | 3 | 161.7 (152, 154, 179) | 59.0 | 16.7 (키릴 27, 가나 18, 벵골 4, 아랍 1) | 3.7 | 15.3 | 0 | 0 | 8,331 | 78.1 |
| s6 | chat | 1 | 185 | 81 | 8 (가나) | 6 | 28 | 2 | 0 | 10,097 | 79.5 |
| lora | messages | 3 | 297.7 (358, 430, 105) | 94.7 | 1.0 (가나 3) | 1.7 | 5.3 | 0.7 | 0 | 9,177 | 65.5 * |
| lora | chat | 1 | 187 | 83 | 5 (가나) | 6 | 7 | 0 | 0 | 8,696 | 66.2 * |
| lora+proxy | messages | 3 | 0.7 (0, 2, 0) | 0.7 | 0 | 2.7 | 3.3 | 12.7 (2, 9, 27) | 1 | 11,090 | 68.0 * |
| lora+proxy | chat | 1 | 0 | 0 | 0 | 2 | 4 | 3 | 0 | 9,313 | 64.9 * |
| none-nomtp | messages | 1 | 370 | 144 | 12 (키릴 8, 조지아 4) | 2 | 10 | 0 | 0 | 9,854 | 67.8 |

\* MTP 꺼짐. none-nomtp(67.8)와 비교해야 합니다. 6.3절의 우회로 MTP를 켠 병합 GGUF는 1회 77.0 tok/s(한자 130)였습니다(`strata028-lora-mtpfix-r1.json`).

도구·후속 턴·스트리밍 확인(`/v1/messages`, 조건당 3회):

| 확인 | none | proxy | s6 | lora | lora+proxy |
|---|---|---|---|---|---|
| 도구를 붙이고 "한자로 써줘" 요청 | 한자 20, 52, 15 | 0, 0, 0 | 10, 21, 10 | 10, 25, 15 | 0, 0, 0 |
| 도구 호출 1회 (`get_weather`) | 3회 정상 | 3회 정상 | 3회 정상 | 3회 정상 | 3회 정상 |
| 한자가 든 도구 결과 뒤의 후속 턴 | 한자 2, 2, 2 | 0, 0, 0 | 2, 0, 0 | 2, 2, 2 | 0, 0, 0 |
| 스트리밍 | 한자 63, 67, 57 | 0, 0, 0 | 14, 37, 24 | 21, 73, 21 | 0, 0, 0 |

### 5.3 해석

- **[확인] 프록시(`foreign`)는 0.2.28에서도 그대로 통합니다.** messages 3회, chat 1회, 도구·후속 턴·스트리밍 모두 한자와 다른 문자가 0이었습니다. 0.2.25(1회)의 한자 0, 다른 문자 0과 같습니다.
- **[확인] S6 지시만으로는 모자랍니다.** 한자는 약 58% 줄었지만(387 → 162) 0이 되지 않았고, 다른 문자도 남았습니다. 도구가 붙은 요청과 스트리밍에서도 한자가 나왔습니다. Basalt(Qwen3.8 Flash-Next)의 코딩 과제에서 S6만으로 0이 된 것과 다릅니다(모델이 다름).
- **[확인] LoRA 단독은 효과가 작고 들쭉날쭉합니다.** 한자 평균 298(358, 430, 105)로 원본 387보다 23% 적지만 회차 차이가 큽니다. 다른 문자(키릴·가나)는 26 → 1로 줄었습니다. logprob으로는 적용이 확인됩니다(6.2절).
- **[확인] LoRA + 프록시가 프록시 단독보다 나은 점은 보이지 않았습니다.** 오히려 깨진 답이 더 많았습니다(아래). 프록시가 막을 수 없는 한자 2자도 이 조건에서 나왔습니다.
- **0.2.25와 비교.** 필터 없음 한자는 0.2.25 522(1회), 0.2.28 370 ~ 400(3회)입니다. 1회 측정과 비교라 차이를 버전 탓으로 볼 근거는 약합니다 **[추정]**. 속도(MTP 켬)는 0.2.25 81.1 → 0.2.28 78.0 tok/s로 비슷하고, 프록시를 붙여도 떨어지지 않았습니다(78.7). MTP를 끄면 67.8 tok/s(약 13% 느림)입니다.

### 5.4 금지 목록의 부작용과 빈틈 [확인]

반복, 잘림, 한글+로마자 수로 걸러진 답과 한자가 나온 답을 직접 읽었습니다(약 10개). 나머지 답을 모두 읽지는 않았습니다.

- **괄호 병기를 막으면 이상한 대체물이 나옵니다.** 모델이 `조조(曹操)`처럼 쓰려던 자리를 다른 것으로 채웁니다. 예: `유비( lưu비 ) — 자는 huyền덕(현덕)`(proxy, 베트남어 로마자), `조조(Adjust 3 3 3 4 — 33 3 3 4 3 4)`(lora+proxy), `조직WasWasWasWas Were`(lora+proxy, 1,093토큰에서 `stop_reason: max_tokens`로 끝남, 원인 미확인). lora+proxy 1회차에서 2건, proxy에서 1건이 이렇게 망가졌습니다. 0.2.25 문서의 "괄호 반복"과 같은 원인입니다.
- **반복 루프.** `...실천하는odoodoodoo...`가 4000토큰까지 이어진 답이 proxy 2회차 analects에서 1건 있었습니다. 같은 질문에서 필터 없음 chat 경로도 `odo...`로 망가졌으므로 프록시만의 문제는 아닙니다. 원인은 모릅니다 **[미확인]**.
- **바이트 조각으로 만든 한자는 막지 못합니다.** lora+proxy 2회차에서 `𣵠`(U+23D60, CJK 확장 B) 2자가 나왔습니다. 이 글자는 어휘에 통째로 든 토큰이 없어 UTF-8 바이트 조각 토큰으로 조립되는데, 프록시 목록은 디코딩해서 한자가 되는 토큰만 막기 때문입니다. 바이트 조각을 다 막으면 이모지 등도 막힙니다. proxy 조건 18개 답에서는 0건이었습니다.
- **한자를 직접 요청하면** 프록시 조건은 엉뚱한 답을 냅니다(`도서관 학교 →  figure figure ...`, `I'm unable to determine...`). 금지 목록의 예상된 동작입니다.

## 6. LoRA 병합 (인계 문서 5번)

### 6.1 병합 [확인]

- LoRA: `LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA` 리비전 `b2e700c706eccbbdcc8f861869e33ebddefb3fd8`(v2.0), `qwen4-35b-a3b-multilingual-fix.gguf` 14,521,952바이트, SHA-256 `24b97ad970aaa15f5736aa349021e3624cbed29238d4c68760d5e5783bf80759`(카드의 값과 같음), rank 29, alpha 29, F16. 0.2.25 때 쓴 파일(12,018,208바이트)과 다른 판입니다.
- 원본 Unsloth 조각 1에 `strata_lora_merge.py`로 합쳤습니다(`output.weight`만, Q6_K, 248320 × 2048). 조각 2는 원본 그대로(하드 링크) 같은 새 폴더에 두었습니다.

| 항목 | 값 |
|---|---|
| 병합 파일 | `Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf` (새 폴더, 이름은 원본과 같음) |
| 크기 | 24,719,106,144바이트 (원본과 같음) |
| SHA-256 | `4123b2792524bc9943b2930ba30b86002a208ce3c1cb76a3da1d879783208ac1` |
| 바뀐 행 | 221,793 / 248,320 |
| 변화량 RMS | 0.005687 (가중치 RMS 0.01762) |
| 다시 양자화한 오차 RMS | 0.000345 (최대 0.00489) |
| 오차 / 변화량 | **0.061** |
| 바뀌지 않은 행 | 원본과 바이트 단위로 같음 |

원자료 `results/strata028-merge.json`. 병합 파일은 Spark에 두었고 이동식 저장장치로 복사하지 않았습니다.

### 6.2 Strata가 받아들이는가 [확인]

- **받아들입니다.** `strata scan --verify sha`는 조각 1을 `[mismatch]`, "not the published file"로 표시하지만 "can start"입니다. setup은 "is not the published file (SHA-256 4123b2792524..., expected c70ce391c1a6...) but it is a complete GGUF file, so Strata uses it as it is"라고 경고하고 진행합니다. 고정 체크섬으로 거부하지 않습니다.
- **다른 모델로 판단하지 않습니다.** 이름과 크기로 같은 UD-Q4_K_XL로 알아봅니다. 원본 설정을 덮어쓰지 않으려면 `--custom-label mlfix`를 줍니다. 그러면 "custom build: mlfix (... its own settings file, qwen4-35b-a3b-UD-Q4_K_XL is not touched)"로 실행 설정, pack, 시작 스크립트를 따로 만듭니다. 측정은 데이터 폴더도 따로 주었습니다.
- **적용 확인 (logprob).** 생각을 끄고 다음 토큰 1개의 상위 20개 확률을 비교했습니다(`strata_lora_eval.py probe`, `results/strata028-probe.json`).

| 질문 | 토큰 | 원본 | 병합본 |
|---|---|---|---|
| 대한민국의 수도(도시 이름만) | `서울` | -0.0013 | -0.0010 |
| | `首尔` | -10.21 | -13.69 |
| | `首爾` | -12.80 | 상위 20개 밖 |
| '도서관'을 한자로 | `圖書館` | -0.53 | -0.66 |
| | `図書館` | -2.82 | 상위 20개 밖 |
| | `图书馆` | -4.00 | 상위 20개 밖 |
| '고맙습니다'를 중국어로 | `谢谢` | -0.0018 | -0.0024 |
| '사과'를 영어로 | `apple` | -0.0007 | -0.0007 |

0.2.25 때(`RESULTS-strata-lora.md` 3절)와 같은 양상입니다. 한국어 자리의 한자 확률은 내려가고, 한자·중국어를 요청한 자리와 영어는 거의 그대로입니다.

### 6.3 0.2.28의 결함: 사용자 이름 빌드에서 MTP가 꺼짐

- **[확인]** `--custom-label`로 만든 실행 설정으로 띄우면 서버가 "the draft layer is not complete on this computer (a file is missing), so the model runs without drafting"이라고 쓰고 MTP 없이 뜹니다. setup은 "MTP: on (mtp-rt)"라고 했고 `mtp-rt` 폴더는 원본 것과 바이트 단위로 같습니다.
- **[코드] 원인.** 시작할 때 `serve/qwen4_kind.py`가 실행 설정의 `model_name`(`qwen4-35b-a3b-custom-mlfix`)에서 빌드 이름을 읽는데, 사용자 이름이라 GGUF 빌드로 알아보지 못합니다. 그래서 `qwen4_family.mtp_files_missing(..., gguf=False)`가 MTP 폴더를 `.strata` 빌드용 단일 파일로 검사해 "없음"으로 판단합니다.
- **우회 (코드를 고치지 않음).** 실행 설정 JSON의 `model_name`을 `qwen4-35b-a3b-ud-q4_k_xl`로 바꾸면 피할 수 있습니다. **[확인]** 이렇게 바꾼 설정(병합 GGUF 그대로)으로 띄우니 서버가 "draft layer loaded (native Q8_0/Q8_0)"라고 쓰고 MTP가 켜졌습니다. 같은 평가를 1회 돌린 결과(`results/strata028-lora-mtpfix-r1.json`)는 77.0 tok/s로, 원본 GGUF + MTP(none 78.0)와 같은 수준입니다. 한자는 130자(답변 속 44)로 lora 3회 범위(105 ~ 430) 안입니다. 이 이름은 서버가 MTP 파일 형식을 고르는 데만 쓰이고, 모델 파일 경로는 설정의 다른 칸에서 오므로 병합 GGUF가 그대로 쓰입니다 **[확인, 서버 로그의 엔진 명령줄]**. 다만 모델 이름이 원본과 같아지므로, 화면이나 모델 목록에서 원본과 구분되지 않을 수 있습니다 **[추정]**. 설정 파일 이름으로 구분해 두는 것이 좋습니다.
- 이 결함 때문에 5절의 lora, lora+proxy는 MTP 없이 쟀습니다. 출력은 MTP 유무와 관계없이 본 모델이 정하므로 한자 수 비교에는 영향이 없고, 속도만 none-nomtp와 비교해야 합니다 **[추정]**.

### 6.4 판단

LoRA 병합본은 Strata 0.2.28에서 문제없이 받아들여지고 적용도 확인되지만, 측정에서는 효과가 작고(한자 -23%, 회차 차이 큼) 프록시와 겹쳐 써도 나아지지 않았습니다. 오프라인 PC에는 **원본 GGUF + 프록시**를 권합니다. LoRA를 쓰려면 6.3의 MTP 결함도 우회해야 합니다.

## 7. 윈도우 V100용 패키지 (인계 문서 6번)

0.2.28 릴리스의 Qwen4 엔진 패키지 두 개를 받아 풀고, 실행 파일과 DLL에 든 CUDA 코드의 아키텍처를 셌습니다. 이 Spark에는 x86 윈도우용 `cuobjdump`를 돌릴 수 없어서, fatbin 머리를 직접 읽는 `strata028_fatbin_archs.py`를 만들었습니다. 리눅스 엔진에 쓰면 `cuobjdump --list-elf`/`--list-ptx`와 개수가 같았습니다(ELF 34, PTX 34). 원자료는 `results/strata028-engine-packages.json`입니다.

| 패키지 | CUDA | 엔진 실행 파일의 SASS(ELF) | PTX | 최소 드라이버 |
|---|---|---|---|---|
| `strata-q4-lite-0.1.75.1-windows-x86_64-cuda-cuda12.tar.gz` | 12.9 | sm_60, 61, **70**, 75, 80, 86, 89, 120 | `strata-q4-lite.exe`: 같은 8개, `strata.exe`: sm_89 | **576.02** |
| `strata-q4-lite-0.1.75.1-windows-x86_64-cuda-cuda13.tar.gz` | 13.0 | sm_75, 86, 89, 120 | sm_75, 86, 89, 120 | 580.65 |

- **[확인] V100(sm_70)에는 cuda12 패키지가 맞습니다.** 엔진 실행 파일 세 개(`strata.exe` fatbin 79개, `strata-q4-lite.exe` 34개, `strata-vision.exe` 1개)가 모두 sm_70 SASS를 갖고 있습니다. 함께 든 `cublas64_12.dll`과 `cublasLt64_12.dll`에도 sm_70 코드가 있습니다.
- **[확인] cuda13 패키지에는 sm_70이 없습니다.** 가장 낮은 것이 sm_75입니다. PTX도 sm_75부터라 V100에서 JIT로도 돌 수 없습니다.
- **[확인] 최소 드라이버.** 패키지의 `engine-component.json`에 `min_driver.nvidia`로 적혀 있습니다. cuda12는 576.02, cuda13은 580.65입니다. 준비한 582.99는 둘 다 넘습니다.
- **[확인] 패키지 내용.** `strata.exe`(진입점), `strata-q4-lite.exe`, `strata-vision.exe`, `cudart64_12.dll`, `cublas64_12.dll`, `cublasLt64_12.dll`, VC++ 런타임 DLL 3개, `BUILD.json`, `engine-component.json`(ed25519 서명 포함), `licenses/`. CUDA 런타임이 들어 있으므로 윈도우에 CUDA Toolkit을 따로 깔 필요는 없습니다 **[추정]**. 드라이버는 필요합니다.
- **[코드]** `strata_control/qwen4_fit.py`에 V100은 cuda 12, "experimental"로 적혀 있습니다. V100에서 실제로 돌려 본 기록은 저장소에서 찾지 못했습니다 **[미확인]**.
- **[코드] 두 실행 파일의 차이.** `strata.exe`는 GGUF 빌드용으로 `logit_bias`를 받고(`INFO`에 `logit_bias=1`), `strata-q4-lite.exe`는 Strata 자체 `.strata` 빌드용으로 `logit_bias`를 거부합니다(`qwen4_kind.py`). 이 작업의 UD-Q4_K_XL GGUF는 `strata` 쪽으로 돕니다.

## 8. 오프라인 윈도우 설치 (인계 문서 7번)

### 8.1 파일 목록

릴리스 파일의 받는 곳은 `https://github.com/Niko1221/Strata/releases/download/v0.2.28/<파일 이름>`입니다. 크기와 SHA-256은 이 Spark에서 받은 파일로 계산했고, 릴리스의 `SHA256SUMS.txt`와 같았습니다 **[확인]**. 모델 파일의 값은 Strata 소스에 고정된 값(`strata_control/qwen4_family.py`)이고, 원본 두 조각은 이 Spark의 파일과 같았습니다 **[확인]**.

| # | 파일 | 받는 곳 | 크기 (바이트) | SHA-256 | 둘 위치 | 필요 |
|---|---|---|---|---|---|---|
| 1 | `Strata-0.2.28-windows-x64-setup.exe` | 릴리스 | 104,259,262 | `826fa7ee7ecf63f3fcde7a8555f033670ab85bc429a9f28d20b2f3e6e6ccf4b1` | 아무 곳 (앱 설치 프로그램, 관리자 권한 불필요) | 앱을 쓸 때 |
| 2 | `strata-q4-lite-0.1.75.1-windows-x86_64-cuda-cuda12.tar.gz` | 릴리스 | 1,029,183,555 | `59d8fa87abcdbda4cdd0793e05d4606ef7c95460de31346fe251672d38e7ed32` | 아무 곳. 앱의 "I already have the file" 또는 `strata components install-file <파일>` | 필수 |
| 3 | `install.ps1` | 릴리스 | 16,236 | `231b6323ecd99b42ac645056a9c5d162b2e1610ad6d4a8956b24de996c86dde9` | 4 ~ 7과 같은 폴더 | Terminal을 쓸 때 |
| 4 | `install-manifest.txt` | 릴리스 | 561 | `05c884d72d66b4fd2674e932c158a927249f98ad96fa43fb50cb4d013d1db868` | 3과 같은 폴더 | Terminal을 쓸 때 |
| 5 | `strata-control-0.1.75.2-windows-x86_64.zip` | 릴리스 | 63,516,583 | `dbdf09a219a4bd9268a260120a38e49bd502fc1d3633a83bb60361e9c67c46f1` | 3과 같은 폴더 | Terminal을 쓸 때 |
| 6 | `strata-feed.json` | 릴리스 | 57,920 | `faf45cef2e30c58305066096976109a3376e6dc5317f13f417eaabfce4ccdae6` | 3과 같은 폴더 | Terminal을 쓸 때 |
| 7 | `strata-feed.json.sig` | 릴리스 | 151 | `154131f3bfc6dca69b423c027931f8a5a74d237ad859731834386c740c53ac50` | 3과 같은 폴더 | Terminal을 쓸 때 |
| 8 | `Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf` | `https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/85a51187d937d87d799be9a10fa30732ee31432c/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf` | 24,719,106,144 | `c70ce391c1a6bb464837e52c5c5648292cb48b7ab38fb01b2238ed0676b97cb8` | 모델 폴더 (이름 그대로, 두 조각 같은 폴더) | 필수 |
| 9 | `Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf` | 같은 저장소의 `UD-Q4_K_XL/` | 11,520,258,240 | `419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4` | 8과 같은 폴더 | 필수 |
| 10 | `mmproj-BF16.gguf` | 같은 저장소 루트 (`.../resolve/85a51187.../mmproj-BF16.gguf`) | 902,822,144 | `db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e` | 8과 같은 폴더 | 그림을 쓸 때만 |
| 11 | `mtp-rt/dense.bin` | Spark에서 만든 것 (아래) | 69,106,688 | `8df884ef39ea5f505befd10c11faf4064c0e9a4a81e84045b5ade6c6a94b520c` | `<데이터 폴더>\models\qwen4-35b-a3b\prepared\UD-Q4_K_XL\mtp-rt\` | MTP를 쓸 때만 **[추정]** |
| 12 | `mtp-rt/experts.bin` | Spark에서 만든 것 | 855,638,016 | `463514175ab068f3302d598e6048498c46d4a5fe3dbcd8521175a2f014df2dc0` | 11과 같은 폴더 | 〃 |
| 13 | `mtp-rt/dense.txt` | Spark에서 만든 것 | 1,831 | `db53b6db9698cf1eaa6ea325860137137fda35af351dfa9fa4e78b76ed45fa40` | 11과 같은 폴더 | 〃 |
| 14 | `mtp-rt/experts.txt` | Spark에서 만든 것 | 86 | `8765f26a2b1733859fac05904299c432a715c48b655ab78bb5e796bd071cb253` | 11과 같은 폴더 | 〃 |
| 15 | `mtp-rt/.strata-prepared.json` | Spark에서 만든 것 | 61 | (날짜가 든 작은 표시 파일) | 11과 같은 폴더 | 〃 |

- LoRA 병합본을 쓸 때는 8 대신 병합한 조각 1(6절, SHA-256 `4123b279...`)을 둡니다. 9 ~ 15는 같은 파일입니다. MTP 파일은 원본과 병합본에서 바이트 단위로 같았습니다 **[확인]**.
- 윈도우 엔진 패키지는 cuda12 하나면 됩니다. cuda13은 V100에서 돌지 않습니다(7절).

### 8.2 설치 순서와 인터넷 접속

- **[확인] 실행 중에는 인터넷을 쓰지 않습니다.** 문서(`docs/SAFETY.md`)와 코드가 "Starting and running a model never downloads anything"이라고 적고 있고, 관리되는 서버는 `STRATA_NO_ACQUIRE=1`로 띄워 내려받기를 막습니다 **[코드]**. 앱의 자동 업데이트 확인 `autoUpdateCheck`는 기본값이 꺼짐이고 버튼을 눌러야 확인합니다 **[코드]**. 원격 측정(telemetry)은 없다고 문서에 적혀 있습니다.
- **[코드] 끄는 방법.** `strata serve --offline`(외부 이미지 URL, MCP 서버 등을 거부, 하위 프로세스에 `HF_HUB_OFFLINE=1`, `STRATA_OFFLINE=1` 등을 줌), `STRATA_NO_ACQUIRE=1`(내려받기 금지), `STRATA_FEED_MODELS=0`(피드의 모델 목록을 읽지 않음).
- **[코드] 앱 경로.** 설치 프로그램(1)에는 엔진이 없습니다. 처음 실행하면 엔진 내려받기 화면이 나오고, 여기서 "I already have the file"로 2를 고르면 인터넷 없이 설치됩니다 (`docs/INSTALL.md`). 모델은 "Use model files I have"로 8, 9가 든 폴더를 고릅니다. 앱 경로는 윈도우에서 돌려 보지 않았습니다 **[미확인]**.
- **[확인] Terminal 경로.** `install.ps1`/`install.sh`는 `STRATA_FEED`가 가리키는 폴더에서 3 ~ 7을 읽고, `strata update --check`로 피드 서명을 검사합니다. 이 Spark에서는 릴리스 파일을 루프백 HTTP(`http://127.0.0.1:8099`)로 내놓고 설치했습니다. `file://` 주소는 실패했고, 피드 서명 파일(`*.json.sig`)이 없을 때도 404로 실패했습니다. 윈도우 오프라인 PC에는 기본으로 HTTP 서버가 없으므로 Terminal 경로는 따로 방법이 필요합니다 **[미확인]**. 앱 경로가 더 간단합니다 **[추정]**.
- **[확인] 모델 준비는 인터넷 없이 됩니다.** `trunk40.gguf`, pack, expert profile은 8, 9에서 CPU로 만듭니다. MTP만 인터넷이 필요하며, 없으면 setup이 MTP를 끄고 계속합니다.
- **[추정] MTP를 오프라인 PC에서 쓰려면** Spark에서 만든 `mtp-rt` 폴더(11 ~ 15)를 같은 자리에 복사합니다. 표시 파일에는 경로나 해시가 없고(`{"tool": "mtp_rt", "version": 1, "at": ...}`), 엔진 인자는 폴더 경로만 받기 때문입니다. 복사한 폴더를 setup이 받아들이는지는 확인하지 않았습니다. 받아들이지 않으면 MTP 없이 쓰면 됩니다(속도만 차이, 5절).
- **[코드] 위치와 이름.** 데이터 폴더 기본값은 윈도우 `%LOCALAPPDATA%\Strata`, `STRATA_DATA_DIR`로 바꿉니다. setup이 만드는 파일은 `<데이터 폴더>\models\qwen4-35b-a3b\prepared\UD-Q4_K_XL\`와 `<데이터 폴더>\packs\qwen4-35b-a3b-ud-q4_k_xl\`에 갑니다. 모델 폴더의 파일 이름은 원본 이름 그대로여야 합니다(`strata scan`이 이름과 크기로 역할을 정함). 해시가 다른 파일은 경고만 하고 씁니다(6절).

## 9. 실패한 시도와 한계

- **설치 피드.** `STRATA_FEED=file:///...`로 `install.sh`를 돌리면 `IsADirectoryError`로 실패했습니다. 루프백 HTTP로 바꾸니 `strata-feed-linux-aarch64.json.sig`가 없다는 404로 실패했고, 이 서명 파일을 릴리스에서 받아 두니 설치됐습니다. 피드 폴더에는 `.json`과 `.json.sig`를 함께 두어야 합니다.
- **0.2.25 설정 파일을 한 번 덮어씀.** 첫 setup이 `~/.config/strata/settings.json`의 `installs` 목록에 있던 0.2.25 Terminal 폴더에 실행 설정(`strata-qwen4-35b-a3b-ud-q4_k_xl.json`)과 시작 스크립트를 썼습니다. setup이 원래 파일을 `.bak`으로 남겨서 그대로 되돌렸고, 새 파일은 0.2.28 폴더로 옮겼습니다. 그 뒤로는 `XDG_CONFIG_HOME`을 0.2.28 폴더 안으로 주어 공용 설정을 읽지 않게 했습니다. 같은 PC에 두 버전을 둘 때는 이렇게 해야 합니다. 엔진은 `STRATA_DATA_DIR`와 관계없이 `~/.local/share/strata/components/` 아래에 설치됩니다(이 Spark에서는 새로 생긴 폴더라 0.2.25와 겹치지 않았음).
- **첫 setup이 물려받은 옵션.** 첫 setup은 0.2.25 설정에서 `--ple-io ram`과 MTP 켬을 "kept from your earlier ..."로 물려받았습니다. 측정 설정에서는 이것을 빼서 원본과 병합본의 엔진 인자를 경로 말고는 같게 맞췄습니다.
- **한계.**
  - 조건당 messages 3회, chat 1회입니다. 질문 6개라 한자 수의 회차 차이가 큽니다(lora 105 ~ 430).
  - 측정은 DGX Spark(sm_121, 리눅스)에서만 했습니다. 윈도우와 V100에서는 아무것도 돌려 보지 않았습니다. 7, 8절의 윈도우 내용은 패키지 분석과 문서·코드 읽기입니다.
  - 그림(mmproj-BF16)은 받지 않았고 확인하지 않았습니다.
  - `strata launch`는 `--plan`까지만 썼고, 측정 서버는 setup이 만든 실행 설정으로 `serve/server.py`를 직접 띄웠습니다.

## 10. 재현

경로는 일반화했습니다. API 키는 환경변수로만 넘깁니다.

```bash
# Terminal 설치 (릴리스 파일을 루프백 HTTP로 내놓은 경우)
STRATA_FEED=http://127.0.0.1:8099 STRATA_DATA_DIR=/path/to/strata-data sh install.sh
export STRATA_DATA_DIR=/path/to/strata-data XDG_CONFIG_HOME=/path/to/strata-data/config
strata components install-file strata-q4-lite-0.1.75.1-linux-aarch64-cuda-cuda13.tar.gz

# 원본 GGUF 준비 (서버는 띄우지 않음)
strata scan /path/to/UD-Q4_K_XL
strata install --family qwen4-35b-a3b --model UD-Q4_K_XL --gguf-dir /path/to/UD-Q4_K_XL \
    --data-dir /path/to/strata-data/Strata-data --context 262144 --vision no --mtp on --yes --no-start
# 병합본
strata install --family qwen4-35b-a3b --model UD-Q4_K_XL --custom-label mlfix --gguf-dir /path/to/UD-Q4_K_XL-mlfix \
    --data-dir /path/to/strata-data/Strata-data-mlfix --context 262144 --vision no --mtp on --yes --no-start

# 서버 (setup이 만든 실행 설정으로)
export STRATA_API_KEY=...
cd /path/to/strata-data/terminal/0.1.75.2
python/bin/python3.12 serve/server.py --engine strata --config /path/to/strata-qwen4-35b-a3b-ud-q4_k_xl.json --host 127.0.0.1 --port 8085

# 확인과 측정
python3 strata028_checks.py --base http://127.0.0.1:8085 --out results/strata028-checks.json --ids-file foreign.ids.json
python3 ko_filter_proxy.py --tokenizer /path/to/pack/tokenizer --ban foreign --export-ids foreign.ids.json
python3 ko_filter_proxy.py --tokenizer /path/to/pack/tokenizer --messages-mode inject --ban foreign --listen-port 8086 --upstream-port 8085
python3 strata_eval.py --base http://127.0.0.1:8086 --label strata028-proxy-r1 --out results
python3 strata_eval.py --base http://127.0.0.1:8086 --label strata028-proxy-chat --route chat --no-tools --out results
python3 strata_lora_eval.py probe --cond none --base http://127.0.0.1:8085 --out results/strata028-probe.json
python3 strata028_summary.py --dir results --prefix strata028- --conds none proxy s6 lora lora+proxy none-nomtp lora-mtpfix --json results/strata028-summary.json

# 윈도우 패키지의 CUDA 아키텍처
python3 strata028_fatbin_archs.py win-cuda12/*.exe win-cuda12/*.dll --json out.json
```

## 11. 이 작업에서 만든 파일

| 파일 | 내용 |
|---|---|
| `strata028_checks.py` | `logit_bias` 형식, 경로, 어휘 밖 ID, 금지 목록 전체, 동시 요청 확인 |
| `strata028_summary.py` | `strata_eval.py` 결과를 회차별로 모아 0.2.25와 같은 항목으로 집계 |
| `strata028_fatbin_archs.py` | 실행 파일과 DLL의 CUDA 아키텍처 목록 (PE도 읽음) |
| `results/strata028-*.json` | 원자료 |

`ko_filter_proxy.py`, `strata_eval.py`, `strata_lora_eval.py`, `strata_lora_merge.py`는 고치지 않았습니다. Strata 엔진과 앱 코드도 고치지 않았습니다.
