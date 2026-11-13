# Physi-C 설계 결정

각 결정마다 "무엇을, 왜"를 남긴다. 마일스톤마다 추가한다.

## 0. 확정된 전제 (M1 전 질의응답, 2026-11-13)

| 항목 | 결정 | 이유 |
|---|---|---|
| 실행 환경 | Docker의 Linux gcc 컨테이너에서 어셈블·링크·실행 | 명세가 System V ABI(ELF)다. 개발 PC가 Windows라 MinGW(Win64 ABI)를 쓰면 호출 규약이 달라진다. |
| `[m] h = 100;` 유효숫자 | 끝의 0은 유효숫자가 아님 → 1자리, Warning | 물리 교과서 관례. 경고 문구("100. 이나 1.00e2로 쓰라")와도 일관된다. |
| 반올림 | ROUND_HALF_EVEN (`--precision` 반올림, 유효숫자 출력 반올림 모두) | Python `decimal` 기본 context와 같아서 "Python decimal로 같은 계산을 해서 비교"하는 검증이 그대로 맞는다. |
| 미초기화 변수 | 0, 정확한 값(유효숫자 제한 없음) | 명세에 없음. 가장 단순하고 결정적인 선택. |

## 1. 단계 분리 (M1)

```
source → lexer_parser (Lark: tokens → parse tree → AST) → semantic → ir/tac → opt → codegen → runtime.s + gcc(as/ld)
```

각 단계는 별도 모듈이고 `--emit=<단계>`로 중간 결과를 출력한다. 테스트는 이 출력을 골든 파일과 비교한다
(`tests/test_golden.py`). 과제 조건인 "단계별 분리, 단계별 검증"을 CLI 옵션 하나로 해결하려는 구조다.

## 2. 문법 (M1, `physic/grammar/physic.lark`)

- **Lark LALR(1)**, lexer는 `basic`. 터미널끼리 겹치지 않도록 정리했기 때문에(아래) 문맥 의존 lexer가 필요 없다.
  그래서 `--emit=tokens`가 파서가 실제로 보는 토큰열과 같다.
- **물리량 타입을 `[단위식]`로 쓰는 이유**: C에는 `[`로 시작하는 식이 없다. 문장 맨 앞의 `[`는 무조건 선언이므로
  LALR 파서가 첫 토큰 하나로 선언과 식 문장을 구분할 수 있고, 충돌(shift/reduce, reduce/reduce)이 생기지 않는다.
  반대로 `m d = 1.0;`처럼 단위를 타입 이름 자리에 쓰면 `NAME NAME`이 C의 typedef 문제처럼 심볼 테이블 없이는 구분이 안 된다.
- **연산자 터미널 공유**: 식과 단위식이 모두 `STAR`/`SLASH`/`MINUS`를 쓴다. 처음엔 단위용 연산자 터미널을 따로 뒀는데,
  같은 문자열 `*`를 두 터미널이 가지면 basic lexer가 구분할 수 없어서 하나로 합쳤다. 단위식 `1`도 `INT_LIT`으로 받고
  값이 1인지는 AST 변환에서 검사한다.
- **우선순위**: `comparison < + - < * / < 단항 - < 인덱스`. 비교는 비결합(`a < b < c`는 문법 오류). C와 달리
  연쇄 비교는 물리량에서 의미가 없어서 막았다.
- **dangling else**: `if` 뒤 `else`는 고전적인 shift/reduce 충돌이다. Lark LALR은 shift를 택하고, 그 결과 `else`가
  가장 가까운 `if`에 붙는다(C와 같음). `tests/parser/dangling_else`가 이를 확인한다.
- **decimal 리터럴**: `.`이나 지수가 있으면 `DEC_LIT`, 아니면 `INT_LIT`. 리터럴 텍스트를 AST에 그대로 남긴다.
  유효숫자는 "어떻게 썼는가"(`100.0` vs `100`)로 결정되므로 float로 바꾸면 정보가 사라진다.

## 3. AST (M1, `physic/ast_nodes.py`)

- `dataclass` 노드. 모든 노드가 `line, col, end_col`을 가지지만 `compare=False, repr=False`라서
  동등성 비교와 `--emit=ast` 출력에는 나오지 않는다. 골든 파일이 공백 변경에 흔들리지 않게 하려는 것이다.
- 단위식도 AST(`UnitSym`, `UnitPow`, `UnitBin`, `UnitOne`)로만 남기고, 해석(→ `QuantityType`)은 M2의 `units.py`가 한다.
  파서는 단위 테이블을 모르게 해서 단계를 분리했다.

## 4. 에러 형식 (M1, `physic/errors.py`)

모든 진단은 `CompileError(kind, message, line, col, length)` 하나로 표현하고 다음 형식으로 출력한다.

```
SyntaxError(line 2, col 12): expected ']' but found 'g'
   2 |     [m/s^2 g = 9.81;
     |            ^
```

- **"expected X"를 정확하게 만드는 법**: Lark 예외의 `expected`는 LALR 상태의 lookahead 집합인데, LALR은 core가 같은
  상태를 합치므로 다른 문맥의 토큰이 섞인다. 실제로 `int i = 0 return`에서 `expected ']'`가 나왔다.
  그래서 `interactive_parser.accepts()`로 후보 토큰마다 파서를 실제로 진행해 보고, 받아들여지는 것만 남긴다.
  그중 닫는 괄호류(`]`, `)`, `}`, `;`)를 먼저 보여준다. 닫는 괄호를 빠뜨리는 실수가 가장 흔해서다.
