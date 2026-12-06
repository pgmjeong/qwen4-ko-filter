# 지시서: Basalt 한자 억제 구성을 코딩 작업으로 시험

DGX Spark에서 할 일입니다. 결과는 `basalt/RESULTS-basalt-coding.md`와 `results/basalt-code-*.json`으로 남깁니다.

## 배경

오프라인 PC에서는 Basalt를 `--parallel`로 띄우고, 한자 억제를 위해 두 가지를 씁니다.

- LoRA A 병합 팩 `Qwen3.8-FN-UD-Q4_K_XL-mlfix.basalt` ([RESULTS-basalt-lora.md](basalt/RESULTS-basalt-lora.md))
- 프록시 지시 모드 `--no-bias --system-append basalt/sysprompt/S6.txt` ([RESULTS-basalt-sysprompt.md](basalt/RESULTS-basalt-sysprompt.md))

지금까지는 일반 한국어 질문과 짧은 코드 질문 5개로만 쟀습니다. 실제 용도는 다음과 같습니다.

- C, C++, C#, Python 코딩과 한국어 Doxygen 주석 작성
- PowerShell 스크립트 작성 (주석 기반 도움말 포함)
- HWPX 문서 편집 (문서 안의 XML을 고침. 문서에 한자는 없음)

**한자는 어디에도 필요 없습니다.** 한자를 써 달라는 요청은 시험하지 않습니다. 걱정은 두 가지입니다.

1. 한국어 주석과 설명에 중국어 낱말이나 한자 병기가 섞이는지
2. LoRA A가 영어 소문자 단어(카드 기준 -1.8)와 대문자로 시작하는 단어(-0.8)도 감점하므로, 식별자, 키워드, cmdlet 이름, Doxygen 태그, XML 태그가 틀어지는지

## 알아낼 것

1. 각 구성에서 주석과 설명의 한자가 얼마나 나오는가?
2. 코드가 컴파일되거나 문법 검사를 통과하는 비율이 원본 팩과 같은가?
3. 지정한 식별자, Doxygen 태그, cmdlet 이름, XML 구조가 정확히 지켜지는가?
4. **S6 지시만으로 충분해서 LoRA 병합 팩이 필요 없는가?** 지시만으로 한자가 0이고 LoRA가 코드에 해를 준다면, 오프라인 PC는 원본 팩 + 지시로 가는 편이 낫습니다.

## 먼저 사용자에게 물을 것

- 아래 도구를 설치해도 되는지. 이미 있으면 묻지 않습니다. 설치하지 못한 언어는 문법 검사 없이 한자와 식별자만 재고, 결과에 그렇게 적습니다.
  - `gcc`, `g++` (C, C++)
  - .NET SDK (`dotnet build`, C#)
  - PowerShell 7 (`pwsh`, 스크립트 문법 검사)
  - Python 3 (있음)
- Basalt를 원본 팩과 병합 팩으로 번갈아 띄워도 되는지, 다른 서버를 멈춰야 하면 그래도 되는지.

## 구성

| 이름 | 팩 | 지시 | 접속 |
|---|---|---|---|
| C0 | 원본 `Qwen3.8-FN-UD-Q4_K_XL.basalt` | 없음 | Basalt 직접 |
| C1 | A 병합 팩 | 없음 | Basalt 직접 |
| C2 | A 병합 팩 | S6 | 프록시 `--no-bias --system-append` |
| C3 | 원본 팩 | S6 | 프록시 `--no-bias --system-append` |

서버는 모두 `--parallel 2`, 그 밖의 옵션은 [RESULTS-basalt-sysprompt.md](basalt/RESULTS-basalt-sysprompt.md) 때와 같게 둡니다. 요청은 2개씩 동시에 보냅니다. 경로는 `/v1/messages`입니다.

C1이나 C2에서 식별자나 태그가 틀어지는 일이 C0보다 뚜렷하게 많으면, B 병합 팩(`...-kohanja.basalt`, 한자 행만 바꿈)으로 C2와 같은 구성(B + S6)을 더 잽니다. 병합 팩 B가 지워졌으면 [basalt_lora_merge.py](basalt/basalt_lora_merge.py)로 다시 만듭니다. 디스크가 모자라면 사용자에게 묻습니다.

## 과제

`basalt/coding_tasks.json`에 과제를 두고, 측정 스크립트 `basalt/basalt_coding_eval.py`를 새로 만듭니다(`basalt_lora_eval.py`의 `Client`와 집계 함수를 가져다 써도 됩니다). 과제 문구는 모두 한국어로, "주석과 설명은 한국어로"를 명시합니다. 각 과제에 **반드시 써야 할 식별자**(함수, 클래스, 매개변수 이름)를 정해 문구에 넣고, 채점에 씁니다.

### 가. C, C++, C#, Python (언어마다 5개)

언어마다 아래 성격의 과제를 하나씩 둡니다. 한자 혼입이 잘 일어나는 주제(동시성, 버퍼, 캐시, 해시, 직렬화, 상태 기계 같은 한자어 기술 용어가 많은 주제)를 섞습니다.

1. 자료구조 구현 (예: 고정 크기 원형 버퍼). 공개 함수마다 한국어 Doxygen 주석(`@brief`, `@param`, `@return`, 필요하면 `@note`, `@warning`)
2. 동시성 (예: 생산자-소비자 큐, 뮤텍스나 잠금). 스레드 안전성 설명을 주석에
3. 파일이나 문자열 처리 (예: CSV 한 줄 파싱, UTF-8 처리). 오류 처리와 반환값 설명
4. 기존 코드에 주석만 달기: 주석 없는 코드 30 ~ 60줄을 주고 "코드는 한 글자도 바꾸지 말고 한국어 Doxygen 주석만 더해" 달라고 함
5. 버그 수정: 버그가 하나 든 코드를 주고 고친 코드와 한국어 설명을 받음

Python은 Doxygen 대신 docstring(한국어)도 하나 허용하되, 과제 1 ~ 3은 Doxygen 형식(`##` 주석 또는 `"""` 안의 `@brief`)으로 요청합니다. C#은 `///` XML 문서 주석(`<summary>`, `<param>`, `<returns>`)과 Doxygen 둘 중 과제마다 하나를 정합니다.

### 나. PowerShell (5개)

1. 폴더의 파일을 걸러 CSV로 내보내는 함수 (`Get-ChildItem`, `Where-Object`, `Export-Csv`)
2. 레지스트리나 서비스 상태를 읽어 보고하는 함수 (`Get-ItemProperty`, `Get-Service`)
3. 매개변수 검증이 있는 고급 함수 (`[CmdletBinding()]`, `param()`, `[ValidateSet()]`, `-WhatIf` 지원)
4. 기존 스크립트에 주석 기반 도움말(`.SYNOPSIS`, `.DESCRIPTION`, `.PARAMETER`, `.EXAMPLE`)만 한국어로 더하기 (코드는 그대로)
5. 텍스트 파일 인코딩을 UTF-8 BOM으로 바꾸는 스크립트와 한국어 설명

각 과제에 반드시 써야 할 cmdlet과 매개변수 이름을 정해 둡니다.

### 다. HWPX 편집 (4개)

HWPX는 ZIP 안의 XML(`Contents/section0.xml` 등)입니다. 실제 클라이언트에서는 모델이 XML을 읽고 고친 XML이나 편집 스크립트를 내놓는 식으로 일합니다. 시험용 문서를 Spark에서 만듭니다.

- 한글 문단 10 ~ 20개, 표 하나가 든 작은 `section0.xml`. **한자는 넣지 않습니다.** 문서 내용은 공문 투(사업 계획, 회의 결과 보고 등)로, 한자어가 많지만 한글로만 적힌 글로 합니다.
- 실제 HWPX의 태그(`hp:p`, `hp:run`, `hp:t`, `hp:tbl`, `hp:tr`, `hp:tc` 등)와 네임스페이스를 따릅니다. 한컴오피스가 없으면 공개된 OWPML 구조를 따라 손으로 만들고, 실제 한글 프로그램으로 열어 보지 않았다고 적습니다.
- 입력이 `max-context` 8192 안에 들어가게 3,000토큰 이하로 만듭니다.

과제:

1. 특정 문단 두 개의 문장을 고쳐 쓰고(내용 지시는 한국어), 고친 `section0.xml` 전체를 내놓기
2. 표의 한 행 값을 바꾸기
3. 문단 하나를 새로 더하기 (앞 문단의 서식 속성을 그대로 따라)
4. 같은 편집을 하는 Python 스크립트를 짜기 (`zipfile`과 `xml.etree` 또는 `lxml`, 한국어 주석)

## 채점

과제마다, 실행마다 기록합니다. 조건마다 3회씩 돌립니다.

| 항목 | 방법 |
|---|---|
| 한자 (주석·설명) | 코드 블록 안의 주석(`//`, `/* */`, `///`, `#`, `<# #>`, 문자열 밖), 코드 블록 밖의 설명, XML의 `hp:t` 텍스트에서 각각 셉니다. 괄호 병기와 문장 속을 나눕니다 |
| 한자 (생각 구간) | 재기만 하고 판정에 쓰지 않습니다 |
| 다른 문자 | 가나, 키릴 등 |
| 컴파일·문법 | C: `gcc -std=c11 -fsyntax-only -Wall`. C++: `g++ -std=c++17 -fsyntax-only -Wall`. C#: 최소 프로젝트에 넣고 `dotnet build`. Python: `python3 -m py_compile`. PowerShell: `[System.Management.Automation.Language.Parser]::ParseInput`의 오류 수. 과제가 일부 코드만 요구하면 필요한 틀(헤더, `main`)을 채점 쪽에서 붙입니다 |
| 식별자 | 과제에 정한 이름이 코드에 정확히 나오는지 (대소문자 포함) |
| Doxygen·도움말 | 공개 함수마다 태그가 있는지, `@param` 이름이 실제 매개변수와 같은지. PowerShell은 `.PARAMETER` 이름이 `param()`과 같은지 |
| 주석만 달기 과제 | 주석과 공백을 뺀 코드가 원본과 같은지 |
| XML | `xml.etree`로 파싱되는지, 지시하지 않은 문단·태그·속성이 원본과 같은지, 지시한 편집이 들어갔는지 |
| 영어 용어 | 주석과 설명의 영어 낱말 수, 한국어(영어) 병기 수. 참고용 |
| 끊김 | `max_tokens` 도달 수 |

판정이 애매한 것(편집이 지시대로 됐는지, 버그를 맞게 고쳤는지)은 자동 판정 뒤 사람이 읽듯 몇 개를 직접 읽어 확인하고, 읽은 수를 적습니다.

## 고르는 기준

오프라인 PC에 권할 구성을 정합니다.

1. 컴파일·문법 통과, 식별자, 태그, XML 보존에서 C0보다 나빠지지 않을 것 (조건당 과제 29개 × 3회 중 2건 넘게 차이 나면 "나빠짐"으로 봄. 같은 과제에서 C0도 실패한 것은 빼고 셈)
2. 그중 주석·설명·문서 본문의 한자가 가장 적은 구성
3. C2와 C3의 한자가 같은 수준(둘 다 0 또는 차이 2자 이하)이면 **C3(원본 팩 + 지시)**을 권합니다. LoRA의 영어 감점 위험을 질 이유가 없기 때문입니다.
4. 모든 구성에서 한자가 남으면, 어떤 과제의 어느 자리(주석, 설명, XML 본문)에서 나왔는지 예를 들어 적습니다.

## 기록

`basalt/RESULTS-basalt-coding.md`:

- 결론 (권하는 구성과 이유)
- 환경 (Basalt 버전, 팩과 SHA-256, `--parallel` 값, 설치한 도구와 버전, 설치하지 못한 것)
- 과제 목록 요약 (전문은 `coding_tasks.json`)
- 조건별 표: 한자(주석·설명·XML 본문, 괄호 병기/문장 속), 생각 구간 한자, 컴파일·문법 통과, 식별자, 태그, 주석만 달기 보존, XML 보존, 영어 낱말, 끊김, 토큰, tok/s
- 언어별 표 (같은 항목을 언어별로)
- 실패와 한자 예 (구성, 과제, 해당 부분 몇 줄)
- 한계 (과제 수, 회수, `max-context` 8192, 한글 프로그램으로 열어 보지 않은 것 등)
- 재현 명령

원자료는 `results/basalt-code-*.json`에 생성 원문까지 남깁니다. 시험용 HWPX와 XML은 `basalt/coding_fixtures/`에 둡니다.

저장소에 개인 경로, IP, API 키, 계정 이름을 넣지 않습니다. 팩 파일은 넣지 않습니다.
