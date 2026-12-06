# Basalt + Qwen3.8-Flash-Next 한자 필터 적용 안내

오프라인 윈도우 PC에서 [Basalt](https://github.com/jesdga95/basalt)로 Qwen3.8-Flash-Next를 돌릴 때 한국어 답변에 한자·외국 문자가 섞이지 않게 하는 묶음입니다. 사람이나 에이전트가 이 문서만 보고 적용할 수 있게 썼습니다.

## 지금 상태 (먼저 읽기)

| 항목 | 상태 |
|---|---|
| 금지 목록(`qwen38-flash-next.foreign.ids.json`) | Unsloth `Qwen3.8-Flash-Next` GGUF에서 생성. 어휘 248,320개 중 96,037개. Strata 팩의 토크나이저로 만든 목록과 같음을 확인 |
| 프록시의 `--ids-file`, 실행기, 점검 스크립트 | llama.cpp 서버(Qwen4-35B-A3B, 같은 금지 목록)를 상대로 동작 확인 |
| Basalt에서의 동작 | **DGX Spark에서 확인.** Basalt v0.6.2(리눅스 arm64) + `Qwen3.8-FN-UD-Q4_K_XL.basalt`. 프록시 경유로 한자 0자, 스트리밍과 도구 호출 동작 |
| `.basalt` 팩의 어휘가 GGUF 어휘와 같은지 | **확인.** `Qwen3.8-FN-UD-Q4_K_XL.basalt`에서 꺼낸 어휘로 만든 목록이 이 목록과 96,037개 전부 같음. 다른 팩(NVFP4 등)은 확인하지 않음 |
| 프록시 옵션 | **`--messages-mode translate --bias-format object`** (실행기의 기본값). Basalt 0.6.2는 `logit_bias`를 `/v1/chat/completions`에서 객체 형식으로만 받음 |
| `run-basalt-ko.bat` | **실행해 보지 않음.** 실행 파일 경로(`bin\basalt.exe`)와 기본 포트(8080)는 윈도우 배포본과 문서에서 확인 |
| 윈도우에서의 동작 | **확인하지 않음** |

검증 내용과 설치에서 알게 된 것은 같은 폴더의 [RESULTS-basalt.md](RESULTS-basalt.md)에 있습니다. Basalt 버전이나 팩이 다르면 적용 전에 `check_basalt.py`로 다시 확인하세요.

**주의 두 가지**

- Basalt를 `--parallel`(병렬 슬롯)로 띄우면 서버가 `logit_bias`를 거부합니다. 이 필터는 병렬 슬롯을 끈 상태에서만 쓸 수 있습니다.
- `/v1/messages` 요청은 프록시가 chat 형식으로 바꿔 보냅니다. 텍스트, 이미지, 도구 호출, thinking 블록은 다루지만 그 밖의 필드(`thinking` 설정 등)는 넘기지 않습니다.

## 두 가지 방식

| 방식 | 실행기 설정 | 한자 | `--parallel` | 필요한 것 |
|---|---|---|---|---|
| 지시 (기본) | `KO_MODE=system` | 답변의 한자 0자 (Spark: A 병합 팩으로 넓은 질문 23개 × 3회, 원본 팩으로 코딩 과제 29개 × 1회). 생각 구간에는 남음 | 됨 | `sysprompt/S6.txt`. 코딩 용도는 원본 팩으로 충분 |
| 금지 목록 | `KO_MODE=bias` | 0자 (생각 구간 포함) | 안 됨 (HTTP 400) | 금지 목록 파일 |

실행기의 기본값은 지시 방식입니다. 지시 방식은 프록시가 `logit_bias` 없이 클라이언트의 시스템 프롬프트 뒤에 `sysprompt/S6.txt`를 붙이는 것이고, 시험 결과는 [RESULTS-basalt-sysprompt.md](RESULTS-basalt-sysprompt.md)와 [RESULTS-basalt-coding.md](RESULTS-basalt-coding.md), 병합 팩은 [RESULTS-basalt-lora.md](RESULTS-basalt-lora.md)에 있습니다. 응답 헤더에 `X-Ko-System: on`이 붙습니다. 이 아래의 점검(`check_basalt.py`)과 `X-Ko-Filter` 확인은 금지 목록 방식에 대한 것입니다. **금지 목록 방식을 쓰려면 bat 실행 전에 `set KO_MODE=bias`를 줍니다.**

## 파일

| 파일 | 용도 |
|---|---|
| `ko_filter_proxy.py` | 프록시 본체 (저장소 최상위 폴더의 파일. 옮길 때 이 폴더에 함께 복사) |
| `qwen38-flash-next.foreign.ids.json` | 금지 토큰 목록과 어휘 대조용 표본 |
| `sysprompt/S6.txt` | 지시 방식에서 시스템 프롬프트 뒤에 붙이는 지시 (S1 ~ S7은 시험한 판, `long-generic.txt`는 시험용 긴 프롬프트) |
| `check_basalt.py` | 서버가 금지 목록 방식의 조건을 갖췄는지 점검 |
| `run_basalt_ko.py` | 프록시와 Basalt를 함께 띄우는 실행기 |
| `run-basalt-ko.bat` | 실행기를 부르는 배치 파일 (고칠 값 네 개가 위쪽에 있음) |

필요한 것은 Python 3 하나입니다. 추가 패키지는 없습니다. Basalt의 `.venv`에 있는 Python을 쓰면 됩니다.

## 동작 방식

```
클라이언트 → 프록시(8090) → Basalt(8080)
```

프록시가 모든 생성 요청에 `logit_bias`로 금지 목록을 붙여 넘깁니다. Basalt의 설정은 바꾸지 않습니다. 클라이언트의 접속 포트만 프록시 포트로 바꿉니다. Basalt 포트로 직접 접속하면 필터가 걸리지 않습니다.

클라이언트 주소를 바꾸기 어렵다면 반대로 Basalt의 포트를 다른 번호로 옮기고 프록시가 원래 포트를 받게 하면 됩니다. bat의 `BASALT_PORT`와 `KO_PORT`를 그에 맞게 고칩니다.

## 적용 순서

1. **복사.** 이 폴더와 `ko_filter_proxy.py`를 오프라인 PC의 한 폴더에 둡니다.
2. **Basalt를 평소대로 띄웁니다.**
3. **점검.** Basalt 서버 주소를 넣어 실행합니다. API 키를 쓰면 환경변수 `BASALT_API_KEY`에 넣습니다.

   ```
   python check_basalt.py --base http://127.0.0.1:8080
   ```

   - `2. 어휘 대조`가 전부 일치해야 합니다. 불일치가 있으면 이 금지 목록을 쓰지 마세요.
   - `3. logit_bias 적용`에서 `none`은 한자가 나오고 `pairs`나 `object`는 0자여야 합니다.
   - `4. 결론`이 `--messages-mode translate --bias-format object`를 권하면 실행기의 기본값과 같으니 그대로 쓰면 됩니다. Basalt 0.6.2에서는 `chat pairs`가 HTTP 400, `messages`의 세 줄이 모두 한자가 나오는 것이 정상입니다.
4. **bat 수정.** `run-basalt-ko.bat` 위쪽의 `BASALT_DIR`, `BASALT_ARGS`, `BASALT_PORT`, `KO_PORT`를 이 PC에 맞게 고칩니다. 실행 전에 `set KO_MODE=bias`를 줍니다(기본값은 지시 방식). 점검이 기본값(`translate`, `object`)과 다른 값을 권했으면 실행 전에 `set KO_MESSAGES_MODE=inject`나 `set KO_BIAS_FORMAT=pairs`를 줍니다. bat은 영문만 들어 있어 인코딩 걱정 없이 고칠 수 있습니다.
5. **실행과 확인.** `run-basalt-ko.bat`으로 띄우고 프록시 포트로 요청을 보냅니다. 응답 헤더에 `X-Ko-Filter: on`이 있으면 필터가 걸린 것입니다.

   ```
   curl -i http://127.0.0.1:8090/v1/chat/completions -H "Content-Type: application/json" -d "{\"model\":\"default\",\"max_tokens\":300,\"messages\":[{\"role\":\"user\",\"content\":\"논어의 핵심 사상을 한국어로 설명해줘\"}]}"
   ```

## 끄기와 조절

- 필터 없이 띄우기: `set KO_FILTER=0` 후 bat 실행, 또는 평소 쓰던 방법으로 Basalt만 실행.
- 요청 하나만 끄기: 요청 본문에 `"ko_filter": "off"`.
- 금지 범위는 목록 파일에 고정되어 있습니다(`foreign` = 한글·라틴·그리스 외 전부). 다른 범위가 필요하면 GGUF가 있는 PC에서 `python ko_filter_proxy.py --model X.gguf --ban han --export-ids 새파일.json`으로 다시 만듭니다.

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| 점검에서 `logit_bias가 적용된 조합이 없습니다` | 이 Basalt 버전은 이 방식으로 막을 수 없음. 결과 파일(`check_basalt.json`)의 오류 문구를 기록 |
| 점검의 `chat pairs`만 HTTP 400 | 정상. Basalt는 객체 형식만 받음 |
| 프록시 경유 요청이 HTTP 400 (`not supported with parallel slots`) | 금지 목록 방식은 `--parallel`과 함께 못 씀. `KO_MODE=system`(지시 방식)으로 바꾸거나 Basalt를 `--parallel` 없이 띄움 |
| 점검의 다른 줄에서 HTTP 400 | 오류 문구 확인. `model` 값이 문제면 `--model 이름`으로 서버가 받는 이름을 지정 |
| 점검에서 HTTP 401 | `BASALT_API_KEY` 환경변수 |
| `어휘 대조: 확인 불가` | 서버에 `/detokenize`, `/tokenize`가 없거나 형식이 다름. 3번 항목 결과로 판단하되 어휘는 미확인으로 기록 |
| bat이 `not found`로 끝남 | `BASALT_DIR`. 실행 파일이 `bin\basalt.exe`가 아니면 bat의 `BASALT_EXE` 줄도 수정 |
| 필터를 켰는데 한자가 나옴 | 클라이언트가 프록시 포트가 아닌 Basalt 포트로 접속 중인지, 응답에 `X-Ko-Filter: on`이 있는지 |

## 한계

- 한자가 막힌 자리에 영어 조각(`전happy`)이나 한글 반복 표기(`인(인)`)가 남을 수 있습니다.
- 필터가 켜진 동안은 중국어·일본어 출력이 불가능합니다.
- 생각(reasoning) 구간도 함께 막힙니다.
- 요청마다 금지 목록(약 1.3MB)이 붙습니다. llama.cpp와 Strata에서는 속도 저하가 2~5%였습니다. Basalt에서는 1회 측정에서 차이가 오차 범위였습니다(필터 없음 55.4, 프록시 52.1 ~ 56.0 tok/s).
- Qwen3.8-Flash-Next 전용 목록입니다. 다른 모델에는 그 모델의 어휘로 만든 목록이 필요합니다.
