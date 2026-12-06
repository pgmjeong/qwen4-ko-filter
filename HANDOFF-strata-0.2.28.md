# 지시서: Strata 0.2.28(공식 Qwen4 엔진)에서 한자 억제 다시 확인

DGX Spark에서 할 일입니다. 결과는 `RESULTS-strata-0.2.28.md`와 `results/strata028-*.json`으로 남깁니다.

## 배경

지금까지의 Strata 결과([RESULTS-strata.md](RESULTS-strata.md), [RESULTS-strata-lora.md](RESULTS-strata-lora.md))는 Strata 0.2.25 기준입니다. 그때는 Qwen4-35B-A3B를 공식 지원하지 않아서 다음 세 가지를 직접 만들어 썼습니다.

- `-DSTRATA_GEOMETRY=q4_lite`로 빌드한 엔진(0.1.73)
- 합쳐진 텐서를 나누고 MTP 블록을 뺀, 헤더를 변환한 GGUF
- 손으로 만든 pack (토크나이저, MTP 드래프터, expert profile)

Strata 0.2.26부터 Qwen4-35B-A3B를 공식 지원합니다. 릴리스 노트 기준 내용은 다음과 같습니다(직접 확인한 것은 아님).

- 전용 엔진 `strata-q4-lite` 0.1.74
- Unsloth GGUF(UD-Q4_K_XL 등)를 그대로 읽음
- "Use model files I have": 폴더나 파일을 내용으로 알아보고 그 자리에서 씀
- NVIDIA는 CUDA 12.9(Pascal 이후)와 CUDA 13.0 패키지, 윈도우와 리눅스
- 최신은 0.2.28 (Control 0.1.75.0). Qwen4 엔진은 0.1.74 그대로

오프라인 윈도우 PC(Tesla V100 32GB, sm_70)용 폴더(`Strata-for-V100`)를 공식 패키지로 다시 꾸리려고 합니다. 그 전에 Spark에서 아래를 확인해야 합니다. 윈도우 폴더 작업은 별도 지시서가 있고, 이 결과를 읽고 진행합니다.

## 알아낼 것

1. **띄우는 방법.** 0.2.28에서 Qwen4를 OpenAI/Anthropic 호환 서버로 띄우는 명령(앱 없이 Terminal이나 저장소의 서버로). 포트, API 키 설정, `/v1/chat/completions`, `/v1/messages`가 있는지. 예전의 `terminal/serve/server.py --engine strata --config ...` 방식이 아직 쓰이는지.
2. **원본 GGUF를 그대로 쓰는가.** Unsloth `Qwen4-35B-A3B-UD-Q4_K_XL` 원본 파일(분할 그대로)을 `strata scan`이나 설정으로 연결해 뜨는지. 예전처럼 헤더 변환본이나 손으로 만든 pack이 필요한지. 드래프트 층(MTP)과 그림(mmproj) 파일은 무엇을 어디서 받는지.
3. **`logit_bias`.** 0.1.74 엔진의 서버가 `logit_bias`를 받는지, 형식(`pairs` `[[id,false]]` / `object` `{"id":-100}`), `/v1/messages`에서도 받는지, 동시 요청이나 여러 사용자 설정에서 거부되는지. 금지 목록이 이 토크나이저 어휘와 맞는지(`--tokenizer`로 다시 만든 목록과 비교).
4. **프록시 효과.** 필터 없음 / 프록시(`foreign`) / 프록시 + S6 지시 대신 S6 지시만(`--no-bias --system-append basalt/sysprompt/S6.txt`). 질문 6개 × 3회(`strata_eval.py`). 0.2.25 때의 수치와 비교.
5. **LoRA 병합.** [LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA](https://huggingface.co/LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA)를 원본 Unsloth GGUF에 `strata_lora_merge.py`로 합쳐(`output.weight`가 든 조각만) 새 폴더에 둡니다.
   - Strata가 해시가 바뀐 파일을 받아들이는지 봅니다. 고정 체크섬으로 거부하는지, "Use model files I have"가 다른 모델로 판단하는지.
   - 받아들이면 logprob으로 적용을 확인하고, LoRA 단독과 LoRA + 프록시를 질문 6개 × 3회로 잽니다.
   - 거부하면 우회(설정에서 체크섬 검사 끄기 등)가 있는지 찾되, 엔진이나 앱 코드를 고치지는 않습니다. 찾은 것만 기록합니다.
6. **윈도우 V100용 패키지.** `strata-q4-lite-0.1.74-windows-x86_64-cuda-cuda12.tar.gz`(와 `cuda13`)에 sm_70 코드가 들어 있는지. 받아서 풀고 `cuobjdump --list-elf`, `--list-ptx`(CUDA 도구가 있으면)로 엔진 실행 파일과 DLL의 아키텍처 목록을 봅니다. 노트는 CUDA 12.9 패키지가 Pascal 이후를 지원한다고 적고 있고, CUDA 13은 Volta(sm_70) 이하 지원을 뺐으므로 cuda12 패키지가 맞을 것으로 봅니다(추정). 패키지가 요구하는 NVIDIA 드라이버 최소 버전도 찾습니다. 오프라인 PC용으로 준비한 드라이버는 582.99입니다.
7. **오프라인 설치에 필요한 파일 목록.** 인터넷 없는 윈도우 PC에서 Strata 0.2.28 + Qwen4 UD-Q4_K_XL을 띄우는 데 필요한 파일을 문서(`docs/`, `install.ps1`, `install-manifest.txt`, `strata-feed.json`)와 실제 설치 결과로 정리합니다. 앱이나 Terminal이 처음 실행할 때 인터넷에 접속하려 하는지(업데이트 확인, 다운로드), 끄는 방법(환경변수, 설정)이 있는지. 모델 파일을 둘 위치와 이름 규칙.

## 먼저 사용자에게 물을 것

- Spark의 Strata를 0.2.28로 올려도 되는지. 지금의 0.2.25 설치와 설정은 지우지 말고 따로 두는 방법(새 폴더에 클론, 다른 포트)을 먼저 찾습니다.
- 받을 파일: 원본 Unsloth GGUF(수십 GB), 엔진 패키지, LoRA. 디스크 여유와 함께 알립니다.
- 다른 서버를 멈춰야 하면 그래도 되는지.

## 측정

`strata_eval.py`(질문 6개, 도구 호출, 스트리밍), 조건당 3회. 0.2.25 결과와 같은 질문, 같은 `max_tokens`. 경로는 `/v1/messages`와 `/v1/chat/completions` 둘 다 한 번씩은 확인합니다.

| 조건 | 내용 |
|---|---|
| none | 원본 GGUF, 필터 없음 |
| proxy | 원본 GGUF, 프록시 금지 목록 (확인된 형식과 `--messages-mode`) |
| s6 | 원본 GGUF, 프록시 `--no-bias --system-append` |
| lora | 병합 GGUF, 필터 없음 (5번이 될 때만) |
| lora+proxy | 병합 GGUF, 프록시 금지 목록 (5번이 될 때만) |

집계는 0.2.25 때와 같게(한자, 다른 문자, 한글+로마자, 영어 소문자 단어, 괄호 반복, 토큰, tok/s).

## 기록

`RESULTS-strata-0.2.28.md`:

- 결론: 오프라인 PC에 권하는 구성(엔진 패키지, 모델 파일, 필터 방식)
- 환경: Strata 앱·Terminal·Control·엔진 버전과 커밋, 모델 파일 이름과 SHA-256
- 1 ~ 7의 답. 확인/추정/미확인을 구분
- 측정 표와 0.2.25 비교
- 병합 GGUF: 파일 이름, 크기, SHA-256, 다시 양자화한 오차/변화량 비율. 파일은 Spark에 두고 이동식 저장장치 복사는 사용자가 요청할 때만
- **오프라인 윈도우 설치용 파일 목록**: 파일 이름, 받는 곳(URL), 크기, SHA-256, 둘 위치. 윈도우 지시서가 이 표를 그대로 씁니다
- 프록시나 실행기를 고쳤으면 그 내용
- 한계, 재현 명령

원자료는 `results/strata028-*.json`. 저장소에 개인 경로, IP, API 키, 계정 이름을 넣지 않습니다. 모델과 병합 GGUF는 넣지 않습니다.
