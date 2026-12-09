# 에러 코드 목록

컴파일러가 낼 수 있는 진단 전부다. 형식은 한 줄:

```text
FILE:LINE:COL: error[CODE]: message      위치가 있는 에러
FILE: error[CODE]: message               위치가 없는 프로그램 에러 (SYN004, SYN005, SEM012)
physic: error[DRV00x]: message           드라이버 에러 (파일, 옵션, 툴체인)
FILE:LINE:COL: warning[SF001]: message   경고 (컴파일은 계속된다)
```

종료 코드: 성공 0, 에러 2(아래 표의 모든 error, 명령줄 사용법 오류 포함), 컴파일러 내부 버그 1(`internal compiler error: ...`).
`--context`를 주면 위치가 있는 진단 아래에 소스 줄과 `^` 표시가 붙는다. 오타 에러(SEM003, UNIT005)는 첫 줄 뒤에
"Did you mean:" 후보 목록이 이어진다.

예시 열의 코드는 별도 표시가 없으면 `int main() { ... return 0; }` 안에 넣은 본문이다. `tests/test_errors_doc.py`가 이 표를
읽어 모든 예시를 실제로 컴파일하고 표의 코드가 나오는지 확인하며, `physic/` 소스에 있는 코드가 모두 이 표에 있는지도 확인한다.

| 코드 | 단계 | 메시지 | 예시 |
|---|---|---|---|
| LEX001 | 어휘 | `unexpected character 'C'` | `[m] d = 100.0$;` |
| LEX002 | 어휘 | `unterminated /* comment` | `print(1); /* never closed` |
| LEX003 | 어휘 | `integer literal does not fit in 64 bits` | `int a = 9223372036854775808;` |
| LEX004 | 어휘 | `decimal literal has too many digits (coefficient must fit in 64 bits)` | `[m] x = 12345678901234567890.0;` |
| LEX005 | 어휘 | `decimal literal exponent is out of range (at most 999 in magnitude)` | `print(1.0e2000);` |
| SYN001 | 구문 | `unexpected end of input` | 전체 프로그램 `int main() { print(1);` |
| SYN002 | 구문 | `expected X but found 'T'` | `[m/s^2 g = 9.81;` |
| SYN003 | 구문 | `only '1' may appear as a number in a unit, found 'N'` | `[2/s] x;` |
| SYN004 | 구문 | `empty program: the file contains no code` | 빈 파일, 공백이나 주석만 있는 파일 |
| SYN005 | 구문 | `program is nested too deeply` | `int a = ` 뒤에 `-` 5000개와 `1;` |
| UNIT001 | 단위 | `cannot add A and B` | `[m] d = 1.0; [s] t = 1.0; auto x = d + t;` |
| UNIT002 | 단위 | `cannot subtract A and B` | `[m] d = 1.0; [s] t = 1.0; auto x = d - t;` |
| UNIT003 | 단위 | `cannot compare A and B` | `[m] d = 1.0; [s] t = 1.0; if (d < t) print(d);` |
| UNIT004 | 단위 | `cannot assign A to B` | `[s] t = 1.0; [m] d = t;` |
| UNIT005 | 단위 | `unknown unit 'U'` (+ 후보 목록) | `[mx] z = 1.0;` |
| UNIT006 | 단위 | `unit scale is too large` | `[((((km)^9)^9)^9)^9] a = 1.0;` |
| UNIT007 | 단위 | `unit exponent must be at most 9, found 'N'` | `[km^10] a = 1.0;` |
| UNIT008 | 단위 (IR) | `unit conversion factor F is too large for 64-bit decimals` | `[Gm^3] big = 1.0; [m^3] small = big;` |
| SEM001 | 의미 | `a program must contain exactly one function, 'int main()'` | 전체 프로그램 `int foo() { return 0; }` |
| SEM002 | 의미 | `'X' is already declared in this scope` | `int a = 1; int a = 2;` |
| SEM003 | 의미 | `'X' is not declared` (+ 후보 목록) | `int a = 1; print(b);` |
| SEM004 | 의미 | `'auto X' needs an initializer to infer its type` | `auto x;` |
| SEM005 | 의미 | `an array cannot be declared auto` | `auto xs[3];` |
| SEM006 | 의미 | `array size must be between 1 and 100000` | `int xs[0];` |
| SEM007 | 의미 | `condition must be an int or a comparison, not T` | `[m] d = 1.0; if (d) print(d);` |
| SEM008 | 의미 | `'X' is an array; use 'X[index]'` | `int xs[3]; print(xs);` |
| SEM009 | 의미 | `'X' is not an array` | `int i = 0; print(i[0]);` |
| SEM010 | 의미 | `array index must be int, not T` | `int xs[3]; print(xs[1.0]);` |
| SEM011 | 의미 | `cannot assign T to int` | `int i = 1.5;` |
| SEM012 | 의미 (오타) | `gave up after 20 typo fixes` | `--auto-fix`, 오타 `velocty` 21개 |
| SF001 | 유효숫자 (경고) | `ambiguous significant figures in 'N'; write 'N.' or '...' to state them` | `[m] h = 100;` |
| DRV001 | 드라이버 | `cannot read 'P': R` (없는 파일, 디렉터리, UTF-8 아님, 권한) | 없는 파일 이름 |
| DRV002 | 드라이버 | `--precision must be between 1 and 18, got N` | `--precision=0` |
| DRV003 | 드라이버 | `cannot write 'P': R` | `-o README.md/out/x` |
| DRV004 | 드라이버 | 툴체인 실패 (`no toolchain: ...`, `gcc failed: ...`) | gcc도 Docker도 없이 `-o`로 빌드 |
| DRV005 | 드라이버 | `compilation aborted by user` | 오타 메뉴에서 `0` 입력 |

SYN002는 숫자 바로 뒤에 단위를 쓴 경우(`[m] d = 100m;`, `while (i < 123.2 m^2)`)에만 `hint: ...` 줄을 덧붙인다.
보통은 에러 줄 바로 다음(둘째 줄)이고, `--context`를 주면 소스 줄과 `^` 표시 다음(넷째 줄)이다. 코드는 그대로 SYN002다.

- 선언: 단위를 타입으로 옮기라고 안내한다(`[m] d = 100m;` → `[m] d = 100;`, `auto d = -5 m;` → `[m] d = -5;`).
  타입에 다른 단위가 이미 적혀 있으면(`[km] d = 2 m;`) 타입은 그대로 두고, 단위를 빼거나 변환용 변수를 쓰라고 안내한다.
- 대입: 단위를 빼면 대입하는 변수의 단위가 된다고 알리고, 변환용 변수를 쓰는 방법도 함께 안내한다.
- 그 밖의 식: 단위를 빼거나 값을 먼저 선언하라고 안내한다.
- 단위 타입이나 배열 인덱스의 `[` 안, 단위 기호가 아닌 이름(`10 x`)에는 안내하지 않는다.

명령줄 사용법 오류(모르는 옵션, 파일 인자 없음, `--phase` 값 오류)는 argparse가 사용법을 출력하고 종료 코드 2로 끝난다(코드 없음).
빌드한 프로그램의 런타임 에러(`runtime error: decimal division by zero` 등)는 컴파일러가 아니라 프로그램이 내는 것이라 이 표에
없고, `--phase run`의 종료 코드는 프로그램 자신의 종료 코드다(런타임 에러는 1).
