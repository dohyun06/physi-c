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

## 5. 단위와 QuantityType (M2, `physic/units.py`)

- **세 가지 정보를 따로 둔다.** `dimension`(SI 기본 단위 지수 벡터, 순서 m kg s A K mol cd)은 검사용,
  `scale`(SI 대비 정확한 배율, `Fraction`)은 변환용, `display`(`(접두어, 단위, 지수)` 목록)는 출력용이다.
  검사와 변환은 정규화된 값으로, 출력은 사용자가 쓴 그대로 하기 위해서다.
- **scale을 `Fraction`으로**: km/h = 1000/3600 = 5/18은 유한 소수가 아니다. float로 두면 변환 계수가 부정확해지고,
  decimal로 두면 반올림이 생긴다. 분수로 두고 TAC에서 "분자 곱하기, 분모 나누기"로 바꾼다.
- **질량의 기본 단위는 kg**: 테이블에는 `g`(scale 1/1000)만 두고 `kg`는 접두어 `k` + `g`로 해석한다(scale 1).
- **기호 해석 순서**: 전체 문자열을 먼저 테이블에서 찾고, 없을 때만 "접두어 1글자 + 단위"로 나눈다.
  그래서 `m`=미터, `min`=분, `mm`=밀리미터.
- **연산**: 곱셈은 차원 벡터 덧셈, scale 곱셈, display 항 병합. 나눗셈은 `a * b^-1`, 거듭제곱은 차원 × n, scale ** n.
  display 병합은 같은 (접두어, 단위) 항의 지수를 더하고 0이 된 항을 지운다(`m*s/s` → `m`).
- **알려진 한계**: J와 N*m은 차원 벡터가 같아서(2,1,-2,...) 구분할 수 없다. `[J] e = tq;`(tq는 N*m)는 허용된다
  (`tests/semantic/joule_newton_metre`). 토크와 에너지를 구분하려면 차원 외에 "종류" 태그가 필요한데 범위 밖이다.

## 6. 의미 분석 (M2, `physic/semantic/`)

- **타입은 셋**: `int`(정확한 64비트 정수, 무차원), `QuantityType`(단위가 있는 decimal),
  `number`(아직 단위가 없는 decimal 리터럴, 또는 리터럴끼리의 연산).
- **리터럴은 문맥의 단위를 받는다.** `[m] d = 100.0;`의 `100.0`은 "100.0 m"이다. 대입, `+ -`, 비교에서 리터럴은
  상대편 단위를 그대로 받는다. `* /`에서는 무차원 계수로 취급한다(`2.0 * d`는 m). 리터럴마다 단위를 쓰게 하면
  `[m] d = 100.0 m;` 같은 새 문법이 필요해서 이렇게 했다. int 리터럴도 물리량 자리에 오면 decimal이 된다
  (`[m] h = 100;`, M3에서 유효숫자 경고). 단, 리터럴만으로 된 식만 이렇게 한다. `int` 변수가 섞이면(`i * 1.0`) 무차원 `[1]`로 고정한다.
- **int 변수와 물리량**: `* /`는 허용한다(int는 무차원). `+ -`, 대입, 비교는 무차원 물리량일 때만 허용한다.
  `d + i`는 `UnitError: cannot add m and int`.
- **변환 노드 삽입**: 차원은 같고 scale이 다르면 checker가 `Convert(expr, factor)` 노드를 AST에 끼워 넣는다.
  factor = 원래 scale / 목표 scale(정확한 분수). `+ - 비교`는 오른쪽을 왼쪽 단위로 맞춘다
  (`d + trip` → `d + trip*1000`). 변환을 AST에 명시해 두면 `--emit=typed-ast`에서 눈으로 확인할 수 있고,
  TAC 생성기는 단위를 몰라도 된다.
- **auto 추론**: 초기화 식의 타입을 그대로 쓴다. 단위는 피연산자의 display를 조합한다(`d / t` → `m/s`).
  리터럴만 있는 식(`1.0 / 3.0`)은 무차원 물리량 `[1]`이 된다.
- **조건식**은 int(비교 결과 포함)만 허용한다. 물리량을 참/거짓으로 쓰는 것은 대개 실수라서다.
- **첫 에러에서 멈춘다.** 에러 복구(계속 분석)는 연쇄 오류 메시지를 만들기 쉽다. M4의 오타 교정은 고친 뒤
  의미 분석을 처음부터 다시 돌리는 방식이라 첫 에러에서 멈추는 쪽이 맞다.
- **스코프**: 블록마다 스코프를 하나 쌓고, 안쪽 이름이 바깥 이름을 가린다. 같은 스코프 재선언은 NameError다.

## 7. Decimal 리터럴과 유효숫자 (M3, `physic/decimal_lit.py`, `physic/semantic/sigfigs.py`)

- **리터럴은 `(coef, exp)`로 정확히 표현한다.** 값 = coef × 10^exp이고 coef는 "쓴 숫자 전부"다. `9.80` → (980, -2),
  `1.00e2` → (100, 0), `100.` → (100, 0). 끝의 0까지 coef에 남기므로 마지막으로 쓴 자리가 항상 10^exp 자리다.
- **유효숫자는 텍스트에서 정한다.** 앞의 0(소수점 위치만 정함)을 뺀 나머지 숫자 개수다. `0.050` → 2자리,
  `100.0` → 4자리. 0(`0.0`)은 관례상 1자리. float로 바꾼 뒤에는 `100.0`과 `100`이 구분되지 않는다.
- **coef는 int64에 들어가야 한다.** 런타임 decimal이 int64 계수라서, 넘치면 `LexError: decimal literal has too many digits`.
- **표현: 유효숫자 "개수", 정확한 값은 EXACT = 무한대.** int, 단위 변환 계수, 미초기화 변수(0)는 정확한 값이다.
  무한대로 두면 곱셈·나눗셈 규칙 `min(a, b)`가 정확한 값을 자연히 무시한다(`d * 3` → `d_sf`). 명세에서 런타임 도우미가
  필요한 연산이 덧셈뿐이라는 점과도 맞는다.
- **덧셈·뺄셈은 값이 필요하다.** 결과는 "마지막 유효 자리(lsd)가 더 높은 쪽"을 따르고, lsd = 최상위 자리(msd) − 개수 + 1이라
  피연산자 값의 크기를 알아야 한다. 예: `100.0 m + 2.5 km` → 100.0은 msd 2, 4자리 → lsd −1. 2.5 km = 2500 m는
  msd 3, 2자리 → lsd 2. 더 높은 lsd 2를 따르므로 2600.0 → 2.6e3 (2자리). 그래서 일반적으로 런타임 도우미
  `sf_add(L, R)`로 남긴다. 한쪽이 EXACT여도 값의 크기로 개수를 다시 세야 하므로 접지 않는다.
- **기호 주석**: 각 decimal 식 노드에 `sf`를 달고 `--emit=typed-ast`에 보인다. `Const(3)`, `exact`, `d_sf`(변수 d의
  런타임 보조 변수, 배열은 `xs_sf[]`), `min(...)`, `sf_add(...)`. `min`만 정리한다(중첩 펼치기, EXACT 제거, 상수 합치기).
  두 쪽이 모두 상수인 `sf_add`처럼 값까지 접는 것은 M8(상수 접기)에 맡긴다.
  예: `auto v = d / t;` → `sf=min(d_sf, t_sf)`, `[m] total = d + trip;` → `sf=sf_add(d_sf, trip_sf)`(Convert는 개수 유지).
  흐름 분석은 하지 않는다. 변수 읽기는 항상 `x_sf`이고, 대입이 `x_sf`를 갱신하는 것은 TAC(M5)가 한다.
- **모호한 정수 리터럴**: 물리량 자리의 `100`은 끝의 0이 유효숫자가 아니어서 1자리이고 Warning을 낸다
  (`write '100.' or '1.00e2' to state them`). `25`처럼 끝이 0이 아니면 경고 없음. 단항 `-`를 거쳐도(`-120`) 같다.
- **경고는 `--sigfigs=on`일 때만** 낸다. 유효숫자에 관한 경고라서다. 분석 결과(typed-ast)는 두 모드가 같고,
  `off`에서는 TAC·코드 생성이 sf 계산을 건너뛸 예정이다.
- **precision과 유효숫자의 차이**: `--precision`은 계산 중 decimal 계수를 몇 자리로 반올림해 저장할지(계산 정확도)이고,
  유효숫자는 측정값이 얼마나 믿을 만한지(출력 자릿수)다. 그래서 precision은 1~18로 고정 범위, 유효숫자는 값마다 다르다.

## 8. 대화형 오타 교정 (M4, `physic/semantic/typo.py`)

- **언제**: 선언되지 않은 변수(`NameError`)와 모르는 단위(`UnitError: unknown unit`)에서만 동작한다. 에러를 낼 때
  `e.typo`(종류, 위치, 틀린 글자, 변수면 그 지점에서 보이는 이름들 `symbols.visible()`)를 붙여 둔다.
- **후보**: 변수는 그 지점에서 보이는 이름, 단위는 테이블의 모든 기호와 모든 접두사+기호 조합. 편집 거리 2 이하만 남긴다.
- **편집 거리**: 삽입·삭제·치환이 각각 1인 Levenshtein 거리. `d[i][j]` = a의 앞 i글자와 b의 앞 j글자 사이 거리이고
  `d[i][j] = min(d[i-1][j] + 1, d[i][j-1] + 1, d[i-1][j-1] + (a[i-1] != b[j-1]))`, `d[i][0] = i`, `d[0][j] = j`.
  예: `velocty`→`velocity` 1, `velocty`→`velocity2` 2, `kitten`→`sitting` 3.
- **차원 일치는 시험 재검사로 정한다.** 후보를 넣은 AST로 checker를 실제로 다시 돌려 보고, 통과하거나 첫 에러가 오타가 있던
  문장 밖(뒤의 다른 에러)이거나 그 자체가 또 다른 오타면 "일치", 같은 문장에서 에러가 나면 "불일치"이고 그 메시지가 이유가 된다.
  단위 방정식을 풀지 않아도 대입, `+`, 비교, 곱의 일부 등 어떤 식 문맥에서든 그대로 맞는다. 후보가 몇 개뿐이라 비용도 작다.
  "같은 문장"은 checker가 검사 중인 가장 안쪽 단순 문장(VarDecl/ArrayDecl/Assign/Print/Return, if·while은 조건식)을
  `e.stmt`로 기록해 두고 위치(line, col)로 비교한다.
- **pristine AST 복사**: checker는 AST를 고친다(`ty` 설정, `Convert` 삽입). 검사한 AST를 다시 검사하면 변환이 두 번 들어가므로,
  파서 출력을 그대로 보관하고 시도마다 `deepcopy`한 뒤 지금까지 고른 수정을 모두 적용해서 쓴다.
- **고친 뒤에는 의미 분석을 처음부터 다시** 돌린다(6절의 "첫 에러에서 멈춘다"와 짝). 오타가 여러 개면 하나씩 차례로 고친다.
  무한 반복을 막으려고 최대 20번까지만 돈다. 그 뒤 유효숫자 패스와 이후 단계는 고친 AST로 진행한다.
- **순위**: 차원 일치 → 편집 거리 작은 순 → (단위) 테이블 기호가 접두사 조합보다 먼저 → 알파벳 순. 최대 8개만 보인다.
- **출력**: 머리말은 다른 에러와 같은 `NameError(line 8, col 14): ...` 형식이다(명세 예시의 `error(line 8): ...` 대신,
  모든 에러와 일관되게). 그 아래 목록에 변수는 타입(배열은 `m[3]`), 단위는 SI 기본 단위로 본 뜻(`mm : 1/1000 m`, `min : 60 s`)을 보인다.
  화살표는 `<-`(ASCII)다. Windows 콘솔의 옛 코드 페이지에서도 깨지지 않게 하려는 것이다.
- **모드**: 기본은 대화형(`[0] cancel compilation`과 `> ` 프롬프트, 숫자로 선택, 잘못된 입력은 다시 묻고 `0`이나 EOF는
  `Compilation aborted by user`로 종료 코드 1). 입력이 TTY가 아니면 플래그가 없어도 `--no-interactive`처럼 동작한다.
  파이프와 CI가 프롬프트에서 멈추지 않게 하려는 것이다. `--no-interactive`는 에러와 후보 목록만 출력하고 1로 끝난다.
  `--auto-fix`는 1순위 후보가 차원 일치면 적용하고 `auto-fix: 'velocty' -> 'velocity' (line 8, col 14)` 한 줄만 출력하며,
  아니면 `--no-interactive`와 같다.

## 9. TAC (M5, `physic/ir/tac.py`, `physic/ir/interp.py`)

- **단위는 여기서 사라진다.** checker가 단위 변환을 모두 `Convert` 노드로 명시해 두었기 때문에 TAC는 단위를 몰라도 된다.
  값은 `int`(int64)와 `dec`(decimal) 둘뿐이다. 단위는 `print`의 출력 문자열(`print v "m/s"`)로만 남는다.
- **명령 집합**: `x = y`(Copy), `t = a op b`(Bin, `+ - * /`, kind `int`|`dec`), `t = - a`(Neg), `t = itod i`(IntToDec),
  `t = min a, b`(Min, 유효숫자용), `t = call sf_add(...)`(Call), `t = xs[i]`/`xs[i] = t`(Load/Store), `L1:`, `goto L1`,
  `ifFalse a op b goto L`(IfFalse, op는 비교), `print v [sf=s] ["단위"]`, `return v`. 피연산자는 변수·임시 이름,
  정수 상수, decimal 상수 `(coef, exp)`(지수 없이 출력, `(1000, -1)` → `100.0`).
- **함수 하나 = 변수표 + 평평한 명령 목록.** 변수표는 이름 → (kind, 배열 크기)이고 사용자 변수, 임시(`t1`...), sf 변수를
  모두 담는다. `--emit=tac`은 머리에 사용자 변수와 sf 변수만 kind별(`dec` 줄, `int` 줄)로 선언 순서대로 보인다.
- **Convert 내리기**: factor = p/q(정확한 분수)이면 `t = x * p`(p ≠ 1일 때), `t' = t / q`(q ≠ 1일 때). 분자를 먼저 곱하고
  분모로 나눈다. 상수는 정확한 decimal 상수라서 반올림은 `/ q` 한 번에서만 생긴다. 예: km → m는 `t2 = trip * 1000`,
  km/h → m/s는 `* 5` 후 `/ 18`. int 식을 감싼 Convert는 `itod` 먼저.
- **int와 dec 혼합**(`total * i`, `i * 1.5`)은 int 쪽을 `itod`로 바꾼다. int 상수는 바로 decimal 상수로 바꾼다.
- **임시와 복사**: 복합 식은 매번 새 임시를 만들고, 변수에 대입할 때도 `t1 = d / t; v = t1`처럼 복사를 남긴다.
  리터럴·변수 초기화는 바로 복사(`d = 100.0`). 복사 전파·상수 접기는 M8 최적화가 한다. 단계를 나눠 두면 TAC 생성은
  단순하고, 최적화 효과를 `--emit=tac`과 `--emit=opt-tac` 비교로 보일 수 있다.
- **임시와 레이블 번호**는 만든 순서대로 `t1, t2, ...`, `L1, L2, ...`. sf 코드는 t 번호를 쓰지 않는다(아래).
- **제어 흐름**: 교과서 패턴. `while`은 `L_start: ifFalse cond goto L_end; body; goto L_start; L_end:`,
  `if`는 `ifFalse cond goto L_end; then; L_end:`, `if/else`는 `ifFalse cond goto L_else; then; goto L_end; L_else: else; L_end:`.
  조건이 비교가 아닌 int 식이면 `ifFalse c != 0 goto L`. 비교의 kind는 한쪽이라도 dec면 dec(int 쪽은 `itod`).
  비교를 값으로 쓰면(`int b = x < y;`) `t = 0; ifFalse x < y goto L; t = 1; L:`.
- **가리기(shadowing)**: 함수 안에서 이미 쓴 이름을 다시 선언하면 `a.2`, `a.3`, ...으로 바꾼다. `.`은 소스 식별자에
  올 수 없어서 충돌이 없다. sf 변수는 `a.2_sf`. 형제 블록의 같은 이름도 바꾼다(kind가 다를 수 있어서). 임시 이름(`t1`)이나
  다른 변수의 sf 이름(`d_sf`)과 겹치는 사용자 이름도 같은 방식으로 바꾼다.
- **미초기화**: 스칼라는 `x = 0`(int·dec)과 `x_sf = 99`(정확)를 명시적으로 넣는다. 배열은 명령 없이 코드 생성이 0으로
  채운다. `xs_sf` 배열만 99로 채워야 해서 변수표에 채움 값을 두고 `xs_sf[3]=99`로 보인다. 배열은 함수 시작에 한 번만 채운다.
- `return`이 맨 끝에 없으면 `return 0`을 붙인다.

### 유효숫자 코드 (`--sigfigs=on`일 때만)

- `--sigfigs=off`면 sf 명령도 `*_sf` 변수도 만들지 않는다.
- **EXACT = 99.** 7절의 "무한대"를 런타임 int로 표현한 값이다. 최대 precision 18보다 크므로 `min`에서 이기지 않고,
  `sf_add`는 개수가 99인 피연산자를 **명시적으로 건너뛴다**. 처음에는 lsd = msd − 99 + 1이 충분히 아래라 괜찮다고 봤지만,
  정확한 0과 1e-100 같은 아주 작은 값을 더하면 가짜 자리(1e-98)가 이겨서 유효숫자가 줄었다(Codex 리뷰). 둘 다 정확하면 99.
  결과 개수는 [1, 99]로 자른다. 출력하면 그냥 `99`.
- **기호 sf → 피연산자**: `Const(n)` → `n`, EXACT → `99`, `Var("d")` → `d_sf`(가린 이름이면 `d.2_sf`),
  `Var("xs[]")` → 원소 Load와 같은 인덱스로 `t1_sf = xs_sf[i]`, `min(...)` → `Min` 명령 사슬,
  `sf_add(l, r)` → `t3_sf = call sf_add(a, a_sf, b, b_sf, t3)`(a, b, t3는 그 `+ -` 노드의 값 피연산자).
  Convert는 개수를 유지하므로 `d + trip`의 오른쪽은 변환된 값 `t2`와 `trip_sf`를 넘긴다(값은 크기, 개수는 원래 변수).
- **sf 이름**: 임시 `t3`의 sf는 `t3_sf`, 변수 `d`는 `d_sf`. 새 t 번호를 쓰지 않으므로 sf를 켜도 끄도 값 코드의
  임시 번호가 같다(`example_off`와 `example_on`의 t1~t6이 같음).
- **언제 내보내나**: 문장의 값이 쓰이는 곳(대입, 배열 저장, print)에서 필요한 만큼만, 변수에 복사하기 전에 낸다.
  `s = s + 4.0`에서 `sf_add`가 이전 `s`를 읽어야 하므로 순서가 중요하다. 비교식 안의 sf는 쓰이지 않으니 만들지 않는다.
  대입 뒤에 `x_sf = <sf>`(이미 `x_sf`면 생략), 배열 저장은 `xs_sf[i] = <sf>`.

### TAC 인터프리터 (테스트 기준)

- `run(func, precision=14)`은 프로그램의 stdout을 돌려준다. 이후 최적화(M8)와 코드 생성(M6)의 결과를 이 출력과 비교한다.
- dec는 Python `Decimal`, `Context(prec=precision, rounding=ROUND_HALF_EVEN)`(0절 결정). 상수는 Python 리터럴처럼
  만들 때 반올림하지 않는다. 그래서 테스트가 같은 계산을 Python `decimal`로 직접 해서 비교할 수 있다.
- int는 int64 C 의미: 나눗셈은 0 쪽으로 버림(`-7 / 2 == -3`), 넘치면 2의 보수로 감김. 0으로 나누면 int·dec 모두 런타임 에러.
- `--sigfigs=off` 출력: dec는 `format(v, 'f')`(지수 표기 없이), 뒤에 공백과 단위(무차원·int는 단위 없음). print 하나가 한 줄.
- `Min`과 `sf_add`(7절의 lsd 규칙, msd(0) = 0의 지수)도 실행한다. sigfigs 모드의 print는 `format_sigfigs`(11절, M7)로 출력하고,
  테스트는 `run_vars()`로 최종 sf 값도 확인한다(예제의 `v_sf == 3`, `total_sf == 2`).

### 한계

- 배열 인덱스 범위 검사가 없다(C와 같음). 인터프리터는 Python 리스트라 범위 밖이면 예외이거나 음수 인덱스가 뒤에서 읽힌다.

## 10. x86-64 코드 생성과 런타임 (M6, `physic/codegen/x86_64.py`, `physic/runtime/runtime.s`, `physic/toolchain.py`)

- **M6은 `--sigfigs=off`만 컴파일했다.** 코드 생성과 decimal 런타임이 가장 위험한 부분이라, 유효숫자(`sf_add`, 유효숫자 출력)를
  얹기 전에 값 계산만 끝까지 맞춰 두려는 것이었다. `--sigfigs=on`(기본값)은 M7에서 붙였다(11절).
- **스택 슬롯 방식**: TAC 변수와 임시마다 `main` 프레임에 슬롯 하나(int 8바이트, dec 16바이트, 배열은 크기 × 원소).
  명령마다 피연산자를 레지스터로 읽고, 계산하고, 슬롯에 다시 쓴다. 레지스터 할당이 없어 단순하고 틀리기 어렵다.
  먼저 맞게 만들고, 명령 수는 M8 최적화에서 잰다. 각 TAC 명령은 주석(`# t3 = d + t2`)으로 asm 위에 남겨 데모에서 읽을 수 있게 했다.
- **AT&T 문법, System V AMD64 ABI, PIE**: 데이터는 RIP 상대 주소, libc는 `call printf@PLT`. `main`은 `push %rbp` 뒤
  16의 배수만큼 `sub`하고 그 뒤로 push가 없어서 모든 call에서 스택이 16바이트 정렬이다.
- **진입 시**: 프레임 전체를 `rep stosq`로 0으로 채운다(미초기화 변수·배열 = 0). 채움 값이 있는 배열(`xs_sf`=99)은 그 뒤에 채운다.
  그리고 `--precision` 값을 `phc_precision`에 저장한다.
- **int**: `add/sub/imul`은 인라인(2의 보수 감김). `/`는 `cqto; idivq`(0 쪽 버림, C와 같음). 0으로 나누면
  `phc_int_div_zero`(런타임 에러, 종료 코드 1). `x / -1`은 `neg`로 처리한다. `INT64_MIN / -1`에서 `idiv`가 SIGFPE를 내지만
  인터프리터는 감김 결과를 내기 때문이다. `min`은 `cmp` + `cmovg`. 비교 분기는 `cmp` 뒤 뒤집은 조건 점프(`<` → `jge`).
- **dec 값 = (coef, exp)** 두 qword, 값 = coef × 10^exp(7절 리터럴 표현 그대로). 연산은 런타임 함수를 부른다:
  `(ca, ea, cb, eb)`를 `rdi, rsi, rdx, rcx`로 넘기고 결과는 `rax`(coef):`rdx`(exp)로 받는다. System V가 INTEGER 두 개짜리
  16바이트 구조체를 돌려주는 방식과 같아서 C에서 봐도 `struct { long coef, exp; }`를 반환하는 함수다.
  `itod`는 인라인(coef = i, exp = 0), dec 복사는 두 qword 복사(Python 대입처럼 반올림 없음), 단항 `-`는 `phc_dec_neg`
  (Python의 `-x`는 context로 반올림한다). dec 비교 분기는 `phc_dec_cmp`(-1/0/1)를 0과 비교한다.
- **print**: int는 `printf("%ld\n")`, dec는 `phc_print_dec(coef, exp, unit)`이 `format(Decimal, 'f')`와 같은 글자를 `putchar`로
  내고, 단위가 있으면 `printf(" %s\n", unit)`. 단위 문자열은 `.rodata`.
- **precision은 런타임 전역 변수** `phc_precision`(runtime.s의 `.data`, 기본 14)이다. runtime.s는 모든 프로그램이 함께 쓰는
  손으로 쓴 파일 하나라서 precision을 상수로 박아 넣을 수 없다. 컴파일러는 `main` 시작에서 한 번 값을 쓸 뿐이다.

### decimal 런타임 (손으로 쓴 어셈블리)

과제 규칙상 decimal 산술을 C로 쓰고 gcc로 컴파일하면 안 된다. 그래서 `runtime.s`를 직접 썼고 gcc는 어셈블·링크만 한다.
libc는 출력(`printf`, `putchar`, `fputs`, `fflush`)과 `exit`만 쓴다. 목표는 Python `Context(prec=N, ROUND_HALF_EVEN)`와
같은 결과다(N = 1..18, 피연산자 coef는 int64). 내부는 부호(rbx) + 부호 없는 크기(64비트, 또는 r9:r8의 128비트)로 계산한다.

- **반올림 `round`**: 자릿수 d를 10^k 표(128비트, k = 0..38)로 센다. d ≤ prec면 그대로(정확한 지수 유지, `100.0 + 2500 → 2600.0`).
  아니면 k = d − prec 자리를 버리고 exp += k. 아래 k−1자리는 "0이 아닌 게 있나"만 중요하므로 나누면서 나머지를 sticky에 OR하고,
  마지막으로 10으로 한 번 더 나눠 반올림 자리 rd를 얻는다. rd > 5이거나, rd = 5이고 (sticky 또는 몫이 홀수)면 올린다(HALF_EVEN).
  올림으로 99..9가 10^prec이 되면 10으로 한 번 더 나누고 exp + 1. 10^(k−1)이 64비트를 넘을 수 있어 19자리씩 나눈다.
- **128비트 ÷ 64비트**: `div`는 rdx:rax를 나누지만 몫이 64비트를 넘으면 예외다. 그래서 64비트 "자리"로 긴 나눗셈을 한다.
  상위 qword ÷ m → 몫 상위와 나머지 r1(< m), (r1:하위) ÷ m → 몫 하위. r1 < m이라 두 번째 몫은 64비트에 들어간다.
- **덧셈·뺄셈**: 뺄셈은 b의 부호를 뒤집은 덧셈. 지수가 큰 쪽을 a로 두고 diff = ea − eb만큼 |ca|에 10^diff를 곱해(128비트) 맞춘 뒤
  같은 부호면 더하고, 다르면 큰 크기에서 작은 크기를 뺀다. digits(ca) + diff ≤ 38이면 정확히 계산된다.
  더 벌어지면 b가 a에 비해 아주 작다. 이때 a를 21자리로 늘리고(지수 s = ea + digits(ca) − 21) b를 지수 s의 sticky ±1로 바꾼다.
  이유: a는 u = 10^(s+1)의 배수이고 |b| < u라서 정확한 값은 a와 a ± u 사이에 있다. a ± 1(10^s 단위)도 그 사이에 있다.
  결과가 20자리 이상이고 prec ≤ 18이라 반올림이 2자리 이상을 버리므로, 반올림 경계(마지막 남는 자리의 반·한 단위)는 모두 u의 배수다.
  a와 a ± u 사이에는 경계가 없으니 두 값은 같은 쪽으로 반올림된다. b = 0이면 sticky 0으로 역시 정확하고, a = 0이면 늘리지 않는다.
- **곱셈**: `mul`로 |ca| × |cb|의 정확한 128비트 곱(< 2^126), exp = ea + eb, 부호는 XOR, 그리고 반올림 한 번.
- **나눗셈**: CPython `Decimal.__truediv__`와 같은 단계. shift = digits(cb) − digits(ca) + prec + 1, exp = (ea − eb) − shift,
  (q, r) = divmod(|ca| × 10^shift, |cb|) (shift < 0이면 |cb| × 10^−shift로 나눔). q는 prec+1 또는 prec+2자리라 반올림이 항상
  한 자리 이상 버리고, r ≠ 0은 sticky가 된다. 피제수는 digits(cb) + prec + 1 ≤ 38자리라 128비트에 들어간다.
  r = 0이면 정확한 몫이므로 exp가 이상적 지수 ea − eb에 닿을 때까지만 끝의 0을 지운다(`72000.0/3600 = 20.0`, `1.0/4.0 = 0.25`,
  `10.0/2.0 = 5`). 0으로 나누면 `runtime error: decimal division by zero`, 종료 코드 1.
- **비교**: `a − b`를 계산해 부호만 본다. 반올림은 0이 아닌 값의 부호를 바꾸거나 0으로 만들지 않으므로 정확한 차의 부호와 같다.
- **런타임 에러**는 `fflush(NULL)`로 그때까지의 stdout을 먼저 내보낸 뒤 stderr에 메시지를 쓰고 `exit(1)`. 출력 순서가 인터프리터와 같다.

### 툴체인과 테스트

- `toolchain.py`: Linux x86-64에 gcc가 있으면 직접, 아니면(개발 PC는 Windows) Docker `gcc:14` 컨테이너에서
  `gcc -o out out.s runtime.s`. 생성한 asm은 `-o` 옆에 `<out>.s`로 남는다. 둘 다 없으면 `Error: ... no toolchain`.
- `tests/codegen/`: `--emit=asm` 골든 4개(int만, dec 연산 + print, while + 배열, M7의 sigfigs=on `sf_add` + sf print). 코드 배치를 고정한다.
- `tests/e2e/`: 프로그램마다 바이너리를 실제로 실행해 `.expected` **그리고** TAC 인터프리터 출력과 비교한다. 모든 프로그램을
  `docker run` 한 번으로 빌드·실행한다. 툴체인이 없으면(Codex 샌드박스) 모듈째 skip.
- `tests/e2e/test_random_decimal.py`: 고정 시드로 precision 14, 7, 18마다 무작위 식 200개(+ − × ÷, 단항 −, 1~18자리 계수,
  지수 ±60, 중첩)를 출력하는 프로그램을 만들어 Python `decimal`로 직접 계산한 값과 줄마다 비교한다. 런타임이 맞다는 주된 증거다.
  개발 중에는 precision 1~18 × 시드 3개 × 1500줄(긴 계수와 짧은 계수 두 벌, 총 162,000줄)도 돌려 불일치 0을 확인했다.

### 한계

- 배열 인덱스 범위 검사 없음(C와 같음).
- **−0이 없다.** 결과가 0이면 항상 +0이다. Python은 `-1.5 * 0.0` → `-0.00`처럼 음의 0을 내므로 이런 경우 출력이 `0.00`으로 다르다.
- 지수 범위를 검사하지 않는다(int64 지수, Python의 Emax/Emin 999999 초과 처리 없음). 실제 물리 계산에서는 닿지 않는다.
- coef가 정확히 `INT64_MIN`인 값(`itod`로만 생김)은 크기를 부호 없는 2^63으로 다뤄 계산은 맞지만, 반올림 없이 그대로 출력·복사된다
  (Python도 상수·복사는 반올림하지 않으므로 같다).
- 코드 크기·속도 최적화 없음(M8).

## 11. 유효숫자 런타임과 출력 (M7, `physic/runtime/runtime.s`, `physic/codegen/x86_64.py`, `physic/ir/interp.py`)

`--sigfigs=on`(기본값)도 끝까지 컴파일된다. 명세 예제의 출력:

| 모드 | 출력 |
|---|---|
| `--sigfigs=on` (기본) | `10.2 m/s` / `2.6e3 m` |
| `--sigfigs=off` | `10.204081632653 m/s` / `2600.0 m` |

### 출력 형식 (인터프리터 `format_sigfigs`와 런타임 `phc_print_dec_sf`가 같은 규칙)

값 x, 유효숫자 개수 n일 때:

1. n ≥ 99(EXACT)면 `--sigfigs=off`와 똑같이 `format(x, 'f')`. 정확한 값(int, 변환 계수, 미초기화 0)에는 "믿을 수 있는 자릿수"가
   없으니 자르지도 채우지도 않고 계산된 값 그대로 보인다. 99자리로 채우는 것은 의미가 없다.
2. n' = min(n, precision)(`--precision`, 런타임은 `phc_precision`). 명세는 "N자리로 계산하고 출력할 때 유효숫자로 반올림"이므로
   계산하지 않은 자리를 0으로 채워 보이면 가짜 정밀도다. precision ≤ 18이라 채운 계수는 int64에 들어간다.
3. x = 0이면 `format(x, 'f')`(자기 지수 유지: `0.0`, `0`). 0에는 최상위 자리가 없어 lsd를 정할 수 없다.
4. x를 n'자리로 반올림한다(`Context(prec=n', ROUND_HALF_EVEN).plus(x)`). 올림이 자리를 하나 늘릴 수 있다: 9.96을 2자리로 →
   `1.0E+1`. 그 뒤 정확히 n'자리가 되도록 0을 채운다: m = 반올림 후 msd, lsd = m − n' + 1, 지수를 lsd로 맞춘다
   (2.5를 3자리로 → `2.50`, 100을 3자리로 → coef 100, 지수 0).
5. lsd ≥ 1(마지막 유효 자리가 10의 자리 이상)이면 지수 표기: 첫 자리, `.`, 나머지 n'−1자리, `e`, m(`+` 없음).
   n' = 1이면 점 없이 `3e3`. 아니면 `format(r, 'f')`의 일반 표기.
   일반 표기로 `2600`을 쓰면 끝의 0이 유효숫자인지 알 수 없어서(0절의 `100` 규칙과 같은 모호함) 이때만 지수 표기를 쓴다.
6. 음수는 `-` 뒤에 크기를 같은 규칙으로. 그 뒤 단위(` m/s`)와 줄바꿈은 off 모드와 같다. int print는 그대로.

| x | n | 출력 | 이유 |
|---|---|---|---|
| 10.204081632653 | 3 | `10.2` | lsd −1, 일반 표기 |
| 2600.0 | 2 | `2.6e3` | lsd 2 ≥ 1, 지수 표기 |
| 100.00 | 3 | `100` | lsd 0이라 일반 표기 |
| 100.00 | 2 | `1.0e2` | lsd 1 |
| 999.5 | 3 | `1.00e3` | 올림으로 1000, 3자리로 채움, lsd 1 |
| 9.96 | 2 | `10` | 올림으로 `1.0E+1`, lsd 0 |
| 99.96 | 2 | `1.0e2` | 올림으로 `1.0E+2`, lsd 1 |
| 1234.5 | 4 | `1234` | HALF_EVEN 동점 → 짝수 |
| 2.5 | 3 | `2.50` | 채우기 |
| 5.0 | 99 | `5.0` | EXACT: off와 같음 |

### 런타임

- **`phc_sf_add(&a, a_n, &b, b_n, &r)` → rax.** `interp.sf_add`와 같다. msd = digits(|coef|) − 1 + exp, msd(0) = exp(`0.0` → −1, `Decimal.adjusted()`와 같음. 처음엔 0으로 둬서 `0.0 + 1.23`이 `1`로 나왔다),
  lsd = msd − n + 1. 개수가 99 이상인 피연산자는 건너뛰고, 둘 다 정확하면 99, 결과는 [1, 99]로 자른다.
  decimal 세 개를 값으로 넘기면 (coef, exp) × 3 + 개수 2 = 8개라 System V의 정수 인자 레지스터 6개를 넘어 스택 인자가 필요하다.
  주소로 넘기면 5개라 레지스터에 다 들어간다. 모든 값이 이미 스택 슬롯에 있으니 `leaq`만 하면 된다. 상수 피연산자(`s + 10.`의
  `10.`)는 주소가 없어서 코드 생성이 `.rodata`에 (coef, exp) 두 qword를 만들어 그 주소를 넘긴다(`.Ldec0`).
- **`phc_print_dec_sf(coef, exp, n, unit)`.** EXACT·0이면 `phc_print_dec`으로 바로 점프. 아니면 |coef|를 n'자리로 반올림하고,
  자릿수 d를 세어 10^(n'−d)를 곱해 채운다. n' ≤ precision ≤ 18자리라 10^18 < 2^63, 64비트를 넘지 않는다.
  lsd ≤ 0이면 부호를 붙여 `phc_print_dec(±mag, lsd, unit)`으로 꼬리 점프해 일반 표기 코드를 다시 쓴다. lsd ≥ 1이면 크기를
  10^(n'−1)로 나눠 첫 자리와 나머지로 쪼개 `printf("%s%ld.%0*lde%ld", 부호, 첫 자리, n'−1, 나머지, msd)`(n' = 1이면 `"%s%lde%ld"`).
  printf는 정수를 찍는 libc 출력 함수로만 쓴다. 반올림·채우기·msd 계산은 모두 어셈블리다.
- **반올림 도우미 재사용.** `round`가 `phc_precision`을 직접 읽었으므로, 정밀도를 rdx로 받는 `round_prec`를 새 진입점으로 두고
  `round`는 `phc_precision`을 rdx에 넣고 그대로 흘러 들어간다. 반올림 도중 rdx는 `div`에 쓰이므로 정밀도는 스택에 보관한다.
  산술 루틴은 전처럼 `round`를 부르므로 동작이 같다(기존 e2e·무작위 테스트 그대로 통과).
- 단위 출력 꼬리(`" %s\n"` 또는 줄바꿈)는 `put_unit`으로 빼서 두 print 루틴이 함께 쓴다.

### 코드 생성

- `Call sf_add` → `leaq` 3개 + 개수 2개 → `call phc_sf_add` → rax를 dst int 슬롯에. sf가 붙은 dec `print` → `phc_print_dec_sf`.
- `Min`은 M6부터 인라인(`cmp` + `cmovg`), `xs_sf` 배열의 99 채우기도 M6의 진입 코드 그대로다(`sf_arrays` e2e로 확인).

### 덧셈 규칙은 런타임에서 전부 지원

명세는 덧셈의 유효숫자를 런타임에서 다루기 어려우면 컴파일 시간에 아는 값에만 지원해도 된다는 축소안을 허용한다. 필요 없었다.
TAC가 이미 `sf_add(a, a_sf, b, b_sf, r)` 호출을 값 피연산자와 함께 내고(9절), 인터프리터의 기준 구현이 있으며, msd는 기존
`digits128`로 바로 구해지기 때문이다. 그래서 개수가 루프 안에서 값에 따라 바뀌는 경우도 맞게 나온다(`tests/e2e/sf_loop.phc`):

- `s = 0.5`에 `10.`(2자리, lsd 10^0)을 네 번 더하면 lsd는 계속 10^0이고 출력은 `10 20 30 40`. 10.5, 20.5, …를 2자리로 반올림할 때
  HALF_EVEN이라 짝수 쪽(`10`, `20`)으로 간다.
- `u = 8.5`에 `0.75`를 더하면 9.25(2자리, `9.2`) → 10.00(msd가 올라 3자리, `10.0`) → 10.75(`10.8`)로 개수가 는다.
  `u - 10.7` = 0.05는 msd(−2)가 lsd(−1)보다 낮아 개수가 0 → 1로 잘려 `0.05`.

### 테스트

- `tests/tac/test_interp.py`: `format_sigfigs` 예시 표, sigfigs 모드 예제 출력(`10.2 m/s`, `2.6e3 m`).
- `tests/e2e/`: `example_on`, `kmh_on`, `sf_loop`, `sf_mul_div`, `sf_exact_int`, `sf_sci_vs_plain`, `sf_rounding_carry`, `sf_negative`,
  `sf_arrays`, `sf_precision5`, `ambiguous_int_on`. e2e 하네스의 인터프리터 기준도 이제 sigfigs 모드로 출력한다.
  `ambiguous_int_on`의 경고는 컴파일러의 stderr라서 `.expected`(프로그램 출력)에는 없다.
- `tests/e2e/test_random_sigfigs.py`: 고정 시드로 precision 14, 7마다 200개 문장(1~8자리 + 끝의 0, 지수, 모호한 int 리터럴,
  `+ − × ÷`, int 곱수)을 출력하는 프로그램을 만들어 인터프리터 출력과 줄마다 비교한다. 개발 중에는 precision 1~18 중 8개 × 시드 3개 ×
  1000줄(24,000줄)도 돌려 불일치 0을 확인했다.

### 한계

- 개수가 `--precision`보다 크면 precision 자리까지만 출력한다(`sf_precision5`: precision 5에서 9자리 → `2.4691`). 반올림하지 않고
  복사만 한 리터럴(`1.23456789`)도 출력은 5자리(`1.2346`)다. 출력 규칙 하나로 통일했다(처음에는 0으로 채웠으나 리뷰에서 수정).
- −0이 없다(10절). 0이 아닌 차를 음수와 곱한 결과가 Python에서는 `-0`이 될 수 있어, 무작위 테스트는 0의 부호를 무시하고 비교한다.
