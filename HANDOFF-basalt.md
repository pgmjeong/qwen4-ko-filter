# 지시서: DGX Spark의 Basalt에서 한자 필터 검증

DGX Spark에서 [Basalt](https://github.com/jesdga95/basalt)로 Qwen3.8-Flash-Next를 돌릴 수 있는 Claude Code에게 주는 작업 지시입니다.

## 목표

`basalt` 폴더의 묶음이 Basalt에서 실제로 동작하는지 확인하고 결과를 기록해 주세요. 이 묶음은 오프라인 윈도우 PC(Basalt + Qwen3.8-Flash-Next)에 옮겨 쓸 예정이라, 거기서는 인터넷 없이 문서만 보고 적용해야 합니다. Spark에서 확인한 사실이 그 문서의 근거가 됩니다.

## 배경

- 방식은 Strata 때와 같습니다. 프록시가 모든 생성 요청에 `logit_bias`로 금지 토큰 목록을 붙입니다. Strata 결과는 [RESULTS-strata.md](RESULTS-strata.md)에 있습니다.
- Basalt는 Strata의 포크이고, 샘플링 문서에 요청의 `logit_bias`를 읽는다고 적혀 있습니다. 형식(쌍 배열 `[[id,false]]`인지 객체 `{"id":-100}`인지)과 `/v1/messages`에서도 받는지는 문서에서 확인하지 못했습니다.
- Basalt의 모델 파일은 `.basalt` 단일 파일이라 프록시가 어휘를 직접 읽지 못합니다. 그래서 Unsloth GGUF에서 금지 목록을 미리 만들어 `basalt/qwen38-flash-next.foreign.ids.json`에 넣고, 프록시에 `--ids-file` 옵션을 추가했습니다.
- 윈도우 PC(Radeon)에서 확인한 것: 금지 목록은 어휘 248,320개 중 96,037개이고 Strata 팩의 토크나이저로 만든 목록과 같습니다. 프록시의 `--ids-file`, `run_basalt_ko.py`, `check_basalt.py`는 llama.cpp 서버를 상대로 동작했습니다. Basalt에서는 아무것도 실행하지 못했습니다.

## 할 일

1. **점검 스크립트 실행.** Basalt로 Qwen3.8-Flash-Next를 띄우고 서버 주소로 실행합니다.

   ```
   python3 basalt/check_basalt.py --base http://127.0.0.1:8080 --out results/basalt-check.json
   ```

   어휘 대조 결과, 경로·형식별 한자 수, 권장 옵션을 기록합니다. 스크립트가 Basalt의 응답 형식과 맞지 않아 실패하면 스크립트를 고치고 무엇을 고쳤는지 적어 주세요.
2. **어휘 확인.** 점검의 어휘 대조가 "확인 불가"로 나오면 다른 방법으로 확인합니다. 팩에서 토크나이저를 꺼낼 수 있으면 `python3 ko_filter_proxy.py --tokenizer <경로> --export-ids /tmp/x.json`으로 목록을 만들어 `ids`가 같은지 비교하세요. 쓰는 팩이 NVFP4 계열이면 Unsloth GGUF와 어휘가 같다는 보장이 없으니 꼭 확인이 필요합니다.
3. **프록시 경유 측정.** 점검이 권한 옵션으로 프록시를 띄우고, Strata 때와 같은 질문으로 전후를 측정합니다.

   ```
   python3 basalt/run_basalt_ko.py --listen-port 8090 --upstream-port 8080
   python3 strata_eval.py --base http://127.0.0.1:8080 --label basalt-fn-nofilter --out results/
   python3 strata_eval.py --base http://127.0.0.1:8090 --label basalt-fn-proxy-foreign --out results/
   ```

   `/v1/messages`와 `/v1/chat/completions` 두 경로, 스트리밍, 도구 호출이 프록시 경유로 동작하는지도 봅니다. `strata_eval.py`의 API 키 환경변수 이름은 `--api-key-env`로 바꿀 수 있습니다.
4. **실행기 확인.** `run_basalt_ko.py -- <Basalt 실행 명령>` 형태로 띄웠을 때 Basalt가 끝나면 프록시도 끝나는지 확인합니다.
5. **윈도우 쪽에 필요한 정보 수집.** 오프라인 PC는 윈도우입니다. Basalt 윈도우 배포본의 실행 파일 경로(`bin\basalt.exe`가 맞는지), 포트를 정하는 설정 항목 이름과 기본값, API 키 설정 방법을 Basalt 문서나 소스에서 찾아 적어 주세요. `basalt/run-basalt-ko.bat`의 추정값이 틀렸으면 고쳐 주세요. 이 bat은 영문만 쓰고 줄바꿈은 CRLF로 유지합니다.
6. **문서 갱신.** 확인한 내용에 맞춰 `basalt/README-basalt.md`의 "지금 상태" 표와 절차를 고칩니다.

`logit_bias`가 어느 조합에서도 적용되지 않으면 거기서 멈추고 근거(오류 문구, 찾아본 소스 위치)를 기록해 주세요. Basalt 엔진을 고치는 일은 범위 밖입니다.

## 기록

- `basalt/RESULTS-basalt.md`: 환경(Basalt 버전과 커밋, 팩 이름, 드라이버), 점검 결과, 권장 프록시 옵션, 전후 측정 표(한자 수, 다른 문자 수, tok/s), 스트리밍·도구 호출 확인, 실패한 시도, 재현 명령.
- `results/` 아래 원자료 JSON.
- 고친 스크립트와 문서.
- 개인 경로, IP 주소, API 키, 계정 이름은 넣지 마세요.

확인한 것과 추정한 것을 구분해서 써 주세요. 윈도우에서만 확인할 수 있는 것(bat 실행 등)은 "미확인"으로 남기면 됩니다.
