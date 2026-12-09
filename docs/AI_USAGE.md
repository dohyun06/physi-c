# AI 사용 보고

Physi-C(단위 타입이 있는 miniC 컴파일러)를 만들며 AI를 어떻게 썼는지 다섯 가지로 정리한다. 날짜별 상세 기록은
[LLM_USAGE.md](LLM_USAGE.md)에 있다.

## 1. 단계별로 쓴 AI 도구

- **Claude Code (Claude Opus 5.5)**: 마일스톤마다 설계를 먼저 정하고, 구현은 서브에이전트에 맡겼다. M1 Lark 문법과 AST,
  M2 단위 검사, M3 decimal 리터럴과 유효숫자, M4 오타 교정, M5 TAC와 인터프리터, M6 x86-64 코드 생성과 어셈블리 런타임,
  M7 유효숫자 런타임, M8 최적화, M9 테스트와 문서, 마지막으로 데모 체크리스트 대응(`run.sh`, 에러 코드, 종료 코드).
  메인 에이전트는 서브에이전트 결과를 읽고 경계값을 직접 돌려 검토했다.
- **Codex**: 각 마일스톤이 끝날 때 독립 리뷰어로 썼다. 버그 후보를 찾으면 내가 재현한 뒤에만 고쳤다.

## 2. AI가 도움이 된 예

파서 에러 메시지. Lark 예외가 주는 "기대 토큰" 목록은 LALR 상태를 합친 결과라 다른 문맥의 토큰이 섞여서,
`int i = 0 return`에 `expected ']'`가 나왔다. Claude가 `interactive_parser.accepts()`로 후보 토큰마다 파서를 실제로 한 칸
진행해 보고 받아들여지는 것만 남기자고 제안했다. 지금은 `expected ';' but found 'return'`처럼 정확하게 나온다
(`physic/lexer_parser.py`의 `_syntax_error`). 손으로 쓴 어셈블리 decimal 런타임(128비트 곱, HALF_EVEN 반올림)도
초안을 빨리 받고 Python `decimal`과의 무작위 차분 테스트로 검증할 수 있었다.

## 3. AI가 틀린 예와 대처

`0.0 + 1.23`이 `1`로 출력됐다. 유효숫자 덧셈 규칙에서 0의 최상위 자리(msd)를 0으로 계산한 탓이다. AI가 쓴 어셈블리 런타임과
AI가 쓴 인터프리터가 **같은 규칙으로 같이 틀려서** 둘을 비교하는 차분 테스트는 통과했다. 출력값이 물리적으로 맞는지 직접
확인하다가 발견했다. msd(0) = 지수(Python `Decimal.adjusted()`와 같음)로 두 구현을 모두 고치고 e2e 테스트 `sf_zero`를 추가했다.
교훈: 두 구현이 서로 일치하는 것만으로는 부족하고, 정답을 아는 손 계산 사례가 따로 있어야 한다. 비슷한 예로 Codex 리뷰가
`[m] d = i * 1.0;`(int 변수 × 리터럴)에 단위가 붙어 버리는 버그를 찾았고, 재현 후 순수 리터럴 식만 단위를 받게 고쳤다.

## 4. 테스트 방법 (손으로 쓴 것과 생성한 것)

- **손으로 쓴 입력**: 단계별 골든 테스트 `tests/{lexer,parser,semantic,typo,tac,opt,codegen}/*.phc`와 e2e 프로그램.
  기대 출력 `.expected`는 컴파일러로 생성(`UPDATE_GOLDEN=1`)한 뒤 diff를 사람이 검토했다.
- **명세 표**: `tests/test_spec_cases.py`가 명세의 필수 테스트 표를 한 줄씩 확인한다. `tests/test_errors_doc.py`는
  `docs/errors.md`의 모든 에러 코드가 실제로 나오는지 확인한다.
- **생성한 입력**: TAC 인터프리터를 기준(oracle)으로 실제 바이너리와 비교, 고정 시드 무작위 식으로 어셈블리 런타임을 Python
  `decimal`과 차분 비교, 최적화 전후 동치 비교, 변이 퍼징 600개 × 4모드(크래시 없이 0 또는 2만 허용).
- **견고성**: 빈 파일, 주석만, 바이너리, 무작위 유니코드, 1 MB 한 줄 → 종료 코드 2와 에러 한 줄(`tests/cli/test_robustness.py`). 코드가 없는 파일(빈 파일, 공백·주석만)만 `--phase lex`에서 토큰 없이 0이고, `parse`부터 `SYN004`로 2다.

## 5. 한 줄씩 설명할 수 있는 파일 두 개

- **`physic/semantic/symbols.py`** (47줄): 이름이 선언됐는지 확인하는 심볼 테이블. 블록마다 dict 하나를 스택에 쌓고
  (`push`/`pop`), `declare`는 같은 스코프의 중복을 `SEM002`로 막고, `lookup`은 안쪽 스코프부터 바깥으로 찾는다(가림).
  못 찾으면 `checker.py`의 `_lookup`이 `SEM003 'b' is not declared`를 낸다. `visible`은 오타 후보를 모은다.
- **`physic/decimal_lit.py`** (42줄): `9.80` 같은 리터럴을 float 없이 정확한 `(coef, exp)` = (980, -2)와 유효숫자 3으로
  바꾼다. 쓴 자릿수를 전부 보존해야 유효숫자가 맞고, 64비트 계수와 지수 범위(±999)를 넘으면 `LEX004`/`LEX005`.
