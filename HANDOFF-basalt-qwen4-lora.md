# 지시서: Basalt v0.7.2로 Qwen4-35B-A3B 8비트 팩 + LoRA 2개, 오프라인 PC로 가져갈 묶음까지

DGX Spark에서 할 일입니다. **시험(측정)은 모두 합쳐 1시간 안에 끝냅니다.** 내려받기와 팩 만들기는 1시간에 넣지 않습니다. 사용자는 다음 날 이 결과를 오프라인 윈도우 PC(RTX PRO 5000 72 GB, RAM 224 GB)로 가져가 직접 써 봅니다. 그래서 **가져갈 묶음(7장)이 가장 중요한 결과물**입니다. 시험이 덜 끝나도 묶음은 완성합니다.

## 1. 목표

1. Basalt **v0.7.2**를 Spark에 따로 설치합니다(지금 쓰는 v0.6.2와 그 팩은 그대로).
2. Qwen4-35B-A3B **MXFP8 팩**(8비트, 원본에 더 가까움)을 세 가지로 준비합니다.

   | 이름 | 내용 | 만드는 법 |
   |---|---|---|
   | P0 | 원본 | 공개 팩을 받음 |
   | P1 | 원본 + Multilingual-Fix LoRA | BF16 원본에 합쳐 변환 |
   | P2 | 원본 + Multilingual-Fix + pi LoRA | 같음 |

3. 1시간 안의 짧은 시험으로 오프라인 PC에 가져갈 팩을 고릅니다(5장).
4. 오프라인 윈도우 PC용 묶음과 안내서를 만듭니다(7장).

## 2. 배경 (확인해 둔 것)

- **Basalt는 Qwen4를 자기 팩(`.basalt`)으로만 돌립니다.** 팩은 Qwen 원본 BF16 체크포인트(`Qwen/Qwen4-35B-A3B`, 113.7 GB)에서 만들고, Unsloth GGUF는 쓰지 않습니다. 문서: `docs/models/qwen4-35b-a3b.md`, `docs/model-file/qwen4-35b-a3b.md`(v0.7.2).
- **공개 팩**(`jesdga/Qwen4-35B-A3B-Basalt`): `Qwen4-35B-A3B-NVFP4.basalt` 34.4 GB(KLD 0.071), `Qwen4-35B-A3B-MXFP8.basalt` 61.9 GB(KLD 0.039). MXFP8은 BF16에서 CPU로 바로 만드는 명령이 문서에 있습니다.

  ```sh
  python3 tools/convert/convert.py --checkpoint Qwen4-35B-A3B --experts-mxfp8 0-39 --dense-q8-0 --ple-q q8_0 --head-i8 \
      --drafter Qwen4-35B-A3B-Dflash2 --out Qwen4-35B-A3B-MXFP8.basalt
  ```

- **Basalt에는 실행 중에 LoRA를 붙이는 기능이 없습니다.** BF16 체크포인트에 합친 뒤 변환합니다.
- **LoRA 두 개** (둘 다 `base_model: Qwen/Qwen4-35B-A3B`, PEFT 형식):

  | 저장소 | 대상 | r / alpha | 크기 | 요점 |
  |---|---|---|---|---|
  | `LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA` (`peft/`) | `lm_head`만 | 37 / 37 | 18.5 MB | 한국어 등에서 한자·다른 문자 섞임 감점 |
  | `harness-hub/Qwen4-35B-A3B-pi-adapted-xhigh-preview` | `q_proj`, `k_proj`, `v_proj`, `o_proj` | 32 / 64 (배율 2) | 27.5 MB | pi 에이전트, 추론 강도 `xhigh`에서 출력 토큰 36 ~ 47% 감소. **`high`, `low`에서는 원본보다 점수가 낮음.** 반드시 `xhigh`로 씀 |

  두 LoRA는 바꾸는 층이 겹치지 않습니다. 둘 다 원본 리비전 `849378c8`에서 학습됐습니다. 그 뒤 원본은 12-07에 MTP 가중치만 바뀌었으므로(`e45bb952`), **최신 리비전**을 받아 새 MTP를 씁니다.
- **추론 강도:** Basalt의 Qwen4 인코더 기본값은 `high`입니다. P2는 `xhigh`가 되도록 서버 기본값이나 요청 필드를 찾아야 합니다(Claude Code는 이 값을 보내지 않음).
- **한자 필터:** v0.7.2에 `--script-filter auto`가 생겼습니다. 시스템 프롬프트와 마지막 사용자 질문에 없는 문자(CJK, 가나, 키릴 등)에 −10을 줍니다. 엔진 안에서 동작하므로 여러 요청을 동시에 받을 때도 쓸 수 있을지 모릅니다(미확인). `ban-cjk`는 한글까지 막으므로 쓰지 않습니다.
  - **S6에는 `인(仁)` 같은 한자 예시가 있어서, S6을 시스템 프롬프트에 붙이면 `auto`가 한자를 허용합니다.** 함께 쓰려면 한자를 뺀 판이 필요합니다(4장).

## 3. 먼저 사용자에게 물을 것

- **메모리:** 지금 Spark에서 사용자의 Basalt v0.6.2(8081)와 프록시(8080)가 돌고 있습니다. 먼저 `free -g`와 `nvidia-smi`로 남은 메모리를 보고, MXFP8 팩(62 GB)을 함께 올릴 수 없으면 **시험하는 동안 8081을 내려도 되는 시간대**를 묻습니다. 허락 없이 내리지 않습니다. 시험이 끝나면 사용자가 쓰던 명령 그대로 다시 띄우고 확인합니다.
- **디스크:** 필요량은 약 BF16 원본 114 GB + 합친 체크포인트(바뀐 파일만, 수 GB) + 팩 3개 186 GB + 묶음 사본입니다. `df -h`로 여유를 보고, 모자라면 무엇을 줄일지(P1 생략 등) 묻습니다.
- 팩 만들기와 내려받기는 시간이 걸립니다. 시작 전에 대략의 예상 시간을 알려 줍니다.

## 4. 준비

1. Basalt v0.7.2 linux-arm64를 새 폴더에 풉니다. Python 3.12 이상의 가상환경을 그 폴더 안에 만듭니다(`docs/platforms.md`, `docs/building.md`). 포트는 8095처럼 비어 있는 것을 씁니다.
2. 받을 것:
   - `Qwen/Qwen4-35B-A3B` 최신 리비전 전체. 리비전 해시를 기록합니다.
   - `RadixArk/Qwen4-35B-A3B-Dflash2`(0.8 GB)
   - 공개 MXFP8 팩
   - LoRA 두 개
   - 오프라인용 `basalt-v0.7.2-windows-x64.zip`(7장)
3. **LoRA 합치기.** PEFT를 통째로 올리지 말고 텐서 단위로 합칩니다(BF16 원본이 메모리의 대부분을 차지함).
   - LoRA 키 이름(`base_model.model....q_proj.lora_A.weight` 등)을 체크포인트의 텐서 이름과 맞춰 봅니다. **q/k/v/o가 어느 층에 있는지**(Qwen4는 GDN 30층 + QSA 어텐션 10층) 확인하고, LoRA의 모든 키가 짝을 찾는지 검사합니다. 하나라도 짝이 없으면 멈추고 보고합니다.
   - `W' = W + (alpha / r) · B·A`를 FP32로 계산해 BF16으로 저장합니다. 바뀐 텐서가 든 safetensors 파일만 새로 쓰고, 나머지 파일은 원본으로 링크한 새 폴더를 만듭니다(문서의 "MTP만 바뀐 리비전" 방식과 같음). `model.safetensors.index.json`도 맞춥니다.
   - 확인: 바뀐 텐서 수와 이름, 바뀌지 않은 텐서가 원본과 바이트 단위로 같은지, 몇 텐서에서 `‖W'−W‖ / ‖W‖`.
   - 합치는 스크립트는 `basalt/qwen4_lora_merge.py` 같은 이름으로 저장소에 남깁니다.
4. **팩 만들기.**
   - 위의 MXFP8 명령으로 P1, P2를 만듭니다. 바뀐 부분만 다시 만드는 `--splice`(예: 출력층이나 dense 투영만)가 되는지 문서와 `convert.py --help`를 먼저 보고, 되면 그쪽이 빠릅니다. 어느 쪽이든 실제 명령을 기록합니다.
   - 공개 P0를 같은 명령으로 직접 만들 필요는 없습니다. 다만 P1/P2와 변환 조건이 다를 수 있으니(예: 전문가 반올림 방식), 공개 팩의 `meta`와 비교해 차이를 적습니다.
   - `verify_pack` 같은 검사 도구가 있으면 돌립니다.
5. **한자 없는 지시문 S6n.** `basalt/sysprompt/S6.txt`에서 한자 예시(`"인(仁)" 대신 "인"` 등)만 빼서 `basalt/sysprompt/S6n.txt`로 만듭니다. 다른 문장은 그대로 둡니다.

## 5. 시험 (모두 합쳐 1시간)

시간을 재면서 하고, 60분이 되면 하던 것까지만 마치고 멈춥니다. 못 한 것은 그대로 기록합니다. 서버 옵션 공통: `--kv int8 --max-context 65536 --ple-io ram --vision dynamic`. 샘플링은 기본값(temp 1.0)입니다.

| 순서 | 시간 | 내용 |
|---|---|---|
| A | 10분 | **기동.** P0, P1, P2를 차례로 띄워 `/health` loaded, 짧은 한국어 질문 1개, 도구 호출 1개, 그림 1개(작은 PNG). 메모리 사용량과 기동 시간을 기록합니다. P2는 `xhigh`가 실제로 들어가는지(서버 로그나 렌더링된 프롬프트) 확인합니다 |
| B | 20분 | **한자 섞임.** `strata_eval.py`의 질문 6개 × 1회를 네 조건으로: P0(지시 없음), P0 + `--script-filter auto`, P1, P1 + `--script-filter auto`. 답변·생각 구간의 한자, 가나, 악센트 라틴 낱말 수(`basalt/s8_metrics.py`)와 tok/s |
| C | 20분 | **코딩·토큰.** `basalt/basalt_coding_eval.py`의 과제에서 언어마다 1개씩 6개(C, C++, C#, Python, PowerShell, HWPX) × 1회를 세 조건으로: P0 `high`, P0 `xhigh`, P2 `xhigh`. 통과 여부, 출력 토큰(생각 포함), 걸린 시간 |
| D | 10분 | **동시 요청과 필터.** P1(또는 고른 팩)을 `--max-running 2 --script-filter auto`로 띄워 요청 2개를 동시에 보내 둘 다 정상인지. 같은 설정에서 `logit_bias`가 거부되는지(HTTP 400)도 한 번. 그리고 S6n을 프록시(`--no-bias --system-append S6n.txt`)로 붙여 한 번 |

- 시간이 모자라면 D, C, B 순으로 줄입니다. A는 꼭 합니다.
- 생각이 길어 `max_tokens`에 걸리면 16000으로 둡니다. 그래도 끊기면 끊김으로 셉니다.
- 사용자의 8081을 내렸다면, 시험이 끝나는 즉시 다시 띄우고 `/health`와 짧은 요청 하나로 확인합니다.

## 6. 고르는 기준 (가져갈 팩)

1. A를 통과하지 못한 팩은 제외합니다.
2. P2가 C에서 P0 `xhigh`보다 통과 수가 적지 않고 출력 토큰이 뚜렷이 적으면 P2, 아니면 P1. P1이 B에서 P0보다 섞임이 많으면 P0.
3. 표본이 작으니 "판단 근거가 약하다"는 점을 그대로 적습니다. 사용자가 다음 날 직접 써 보고 정합니다. **그래서 묶음에는 고른 팩과 함께 P0도 넣습니다**(되돌리기용, 7장).

## 7. 오프라인 윈도우 PC용 묶음

Spark의 `~/basalt-qwen4-offline/`(이름은 바꿔도 됨)에 만들고, 사용자가 그대로 외장 디스크로 옮기게 합니다. **이 묶음이 다음 날의 출발점입니다.**

- `basalt-v0.7.2-windows-x64.zip`과 해시
- 고른 팩 + P0(각 62 GB). 디스크가 모자라면 사용자에게 묻습니다
- `ko-filter/`: 최신 `ko_filter_proxy.py`(저장소 main), `S6.txt`, `S6n.txt`
- `run-basalt-qwen4.bat` (**CP949 + CRLF**, 저장 뒤 한글 확인): 팩 경로, `--kv int8 --max-context 262144 --ple-io ram --vision dynamic`, `--script-filter`(B의 결과대로), `--max-running`(D의 결과대로), 추론 강도(P2면 `xhigh`), 포트, API 키 파일. 경로는 bat 위치 기준. 필터 방식은 B와 D의 결과로 정한 하나를 기본으로 하고, 다른 방식은 주석으로 남깁니다
- `오프라인-안내.md`:
  - 오프라인 PC 사양(RTX PRO 5000 72 GB, Blackwell sm_120, RAM 224 GB, 윈도우)에서의 예상 메모리 배치: 전문가 33.2 GB는 카드, n-gram 표 Q8_0 20.3 GiB는 `--ple-io ram`으로 RAM
  - NVIDIA 드라이버 최소 버전(Basalt 윈도우 문서에서 찾아 적음), 필요한 런타임
  - 순서: 해시 확인 → 풀기 → bat 실행 → `/health` → 짧은 요청, 그림, 도구 호출 → 클라이언트(Claude Code 등) 연결
  - 팩 바꾸는 법(고른 팩 ↔ P0), 추론 강도 바꾸는 법, 필터 끄는 법
  - 5장의 결과 요약과 "다음에 더 볼 것"
- `SHA256SUMS`: 묶음 안 모든 파일

## 8. 기록

`basalt/RESULTS-basalt-qwen4-lora.md`와 `results/basalt-qwen4-*.json`:

- 결론(고른 팩과 이유, 근거가 약한 부분)
- 환경: Basalt 버전, 원본 리비전, LoRA 리비전, 변환 명령, 팩 크기와 SHA-256, 걸린 시간(받기, 합치기, 변환)
- LoRA 합치기 확인 결과
- A ~ D 표, 섞임이 나온 답변 원문
- 추론 강도를 어떻게 넣었는지, `--script-filter`와 `--max-running`, `logit_bias`의 관계
- 사용자 서비스(8081)를 내린 시간과 다시 띄운 확인
- 못 한 것, 다음에 할 것

## 9. 지켜야 할 것

- 사용자의 Basalt v0.6.2, 팩, 프록시(8080/8081)는 허락 없이 끄거나 바꾸지 않습니다. 시험용 서버는 다른 포트에서 띄웁니다.
- 저장소에 개인 경로, IP, API 키, 계정 이름을 넣지 않습니다. 팩, BF16 원본, 합친 체크포인트는 저장소에 넣지 않습니다.
- LoRA 라이선스(둘 다 apache-2.0)와 출처를 안내서에 적습니다.
- 막히면 우회해서 밀고 나가지 말고 기록하고 사용자에게 알립니다. 특히 LoRA 키가 체크포인트와 맞지 않을 때, 변환이 실패할 때, 디스크가 모자랄 때.
