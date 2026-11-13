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
- `Min`과 `sf_add`(7절의 lsd 규칙, msd(0) = 0)도 실행한다. 유효숫자 출력은 M7이라 sigfigs 모드의 print는 아직
  `NotImplementedError`이고, 테스트는 `run_vars()`로 최종 sf 값을 확인한다(예제의 `v_sf == 3`, `total_sf == 2`).

### 한계

- 배열 인덱스 범위 검사가 없다(C와 같음). 인터프리터는 Python 리스트라 범위 밖이면 예외이거나 음수 인덱스가 뒤에서 읽힌다.
