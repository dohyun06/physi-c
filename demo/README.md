# 10분 데모 대본

저장소 루트에서 Git Bash(또는 Linux 셸)로 실행한다. `lark`만 설치돼 있으면 된다(`pip install lark`). 아래 출력은 실제로
돌려서 붙인 것이다. 종료 코드는 성공 0, 잘못된 프로그램 2, 컴파일러 버그 1.

| 파일 | 보여 주는 것 | 종료 코드 |
|---|---|---|
| `lex_easy.phc`, `lex_medium.phc`, `lex_error.phc` | 토큰(종류, 텍스트, 줄, 열) / 주석·decimal·비교 연산자 / `$` | 0, 0, 2 |
| `parse_easy.phc`, `parse_medium.phc`, `parse_error.phc` | `a + b * c - d / e` 우선순위 / while·if-else·괄호·단항 `-` 중첩 / `]` 빠짐 | 0, 0, 2 |
| `sema_easy.phc`, `sema_medium.phc`, `sema_error.phc` | `auto` 추론 / km→m, km/h→m/s 변환 노드 / 오타 `velocty` + 후보 | 0, 0, 2 |
| `ir_easy.phc`, `ir_medium.phc`, `ir_error.phc` | while → 레이블/goto, `trip * 1000` / if-else와 배열 / `cannot add m and s` | 0, 0, 2 |
| `empty.src`, `garbage.src` | 빈 파일 / 바이너리 쓰레기 | 2, 2 |

`tests/test_demo.py`가 이 표의 종료 코드를 확인한다.

## 0–1분: 무엇을 위한 언어인가

Physi-C는 miniC에 **물리 단위 타입**을 붙인 언어다. `[m/s^2] g = 9.81;`처럼 변수에 단위를 적으면 컴파일러가 차원을 검사해서
`m + s` 같은 실수를 컴파일 에러로 잡고, km와 m처럼 같은 차원의 다른 단위는 정확한 분수 계수로 자동 변환한다. 수는 정확한
decimal이고 결과는 유효숫자에 맞춰 출력한다.

```c
int main() {
    [m] d = 100.0;
    [s] t = 9.80;
    auto v = d / t;     // m/s로 추론
    print(v);           // 10.2 m/s
    return 0;
}
```

## 1–2분: 어휘 분석

```text
$ ./run.sh --phase lex demo/lex_easy.phc
1:1 INT 'int'
1:5 NAME 'main'
1:9 LPAR '('
1:10 RPAR ')'
1:12 LBRACE '{'
2:5 LSQB '['
2:6 NAME 'm'
2:7 RSQB ']'
2:9 NAME 'd'
2:11 EQUAL '='
2:13 DEC_LIT '100.0'
2:18 SEMICOLON ';'
3:5 PRINT 'print'
3:10 LPAR '('
3:11 NAME 'd'
3:12 RPAR ')'
3:13 SEMICOLON ';'
4:5 RETURN 'return'
4:12 INT_LIT '0'
4:13 SEMICOLON ';'
5:1 RBRACE '}'
```

한 줄에 토큰 하나: `줄:열 종류 '텍스트'`. `100.0`은 `.`이 있어서 `DEC_LIT`, `0`은 `INT_LIT`이다(유효숫자를 쓴 모양으로
정하므로 두 종류를 나눈다). `lex_medium.phc`는 주석이 사라지는 것과 `1.5e3`, `>=`를 보여 준다.

## 2–4분: 구문 분석과 우선순위

```text
$ ./run.sh --phase parse demo/parse_easy.phc
...
            Print
              .value:
                BinOp op='-'
                  .left:
                    BinOp op='+'
                      .left:
                        Name id='a'
                      .right:
                        BinOp op='*'
                          .left:
                            Name id='b'
                          .right:
                            Name id='c'
                  .right:
                    BinOp op='/'
                      .left:
                        Name id='d'
                      .right:
                        Name id='e'
```

`a + b * c - d / e`의 트리: 맨 위가 `-`(가장 나중에 계산), 그 왼쪽이 `a + (b * c)`, 오른쪽이 `d / e`. `*`, `/`가 더 깊이
있으니 먼저 계산되고, `+`와 `-`는 왼쪽 결합이라 `(a + b*c) - d/e`가 된다. 문법(`physic/grammar/physic.lark`)에서
`sum → product → unary` 순서로 층을 나눈 결과다. `parse_medium.phc`는 while 안의 if-else, `-(1.5 + 2.0) * 2.0`의 단항
`-`와 괄호 중첩을 보여 준다.

## 4–6분: 잘못된 프로그램 세 개

```text
$ ./run.sh --phase lex demo/lex_error.phc
demo/lex_error.phc:2:18: error[LEX001]: unexpected character '$'
$ echo $?
2

$ ./run.sh --phase parse demo/parse_error.phc
demo/parse_error.phc:2:12: error[SYN002]: expected ']' but found 'g'
$ echo $?
2

$ ./run.sh --phase ir demo/ir_error.phc
demo/ir_error.phc:4:14: error[UNIT001]: cannot add m and s
$ echo $?
2
```

에러는 한 줄: `파일:줄:열: error[코드]: 메시지`. 코드 전체 목록은 `docs/errors.md`. 세 번째가 이 언어의 핵심인 단위 검사다
(`d + t`는 m + s).

오타는 후보를 보여 준다. 파이프나 리다이렉트처럼 입력이 터미널이 아니면 목록만 출력하고 끝난다.

```text
$ ./run.sh --phase sema demo/sema_error.phc < /dev/null
demo/sema_error.phc:4:16: error[SEM003]: 'velocty' is not declared
Did you mean:
  [1] velocity : m/s  <- dimension matches
$ echo $?
2
```

터미널에서 그냥 실행하면 `[0] cancel compilation`과 `>` 프롬프트가 나오고, `1`을 고르면 고친 프로그램으로 계속 컴파일한다.
(Windows에서는 `< /dev/null`도 터미널로 보여서 프롬프트가 뜬 뒤 바로 `physic: error[DRV005]: compilation aborted by user`로
끝난다. 종료 코드는 똑같이 2.)

빈 파일과 바이너리 파일도 traceback 없이 2로 끝난다.

```text
$ ./run.sh --phase ir demo/empty.src
demo/empty.src: error[SYN004]: empty program: the file contains no code
$ ./run.sh --phase ir demo/garbage.src
physic: error[DRV001]: cannot read 'demo/garbage.src': not a UTF-8 text file (invalid byte at offset 4)
```

## 6–8분: IR (3주소 코드)

```text
$ ./run.sh --phase ir demo/ir_easy.phc
func main
  dec trip, total
  int trip_sf, total_sf, i
  trip = 2.5
  trip_sf = 2
  total = 0.0
  total_sf = 1
  i = 0
L1:
  ifFalse i < 3 goto L2
  t1 = trip * 1000
  t2 = total + t1
  t2_sf = call sf_add(total, total_sf, t1, trip_sf, t2)
  total = t2
  total_sf = t2_sf
  t3 = i + 1
  i = t3
  goto L1
L2:
  print total sf=total_sf "m"
  return 0
```

설명할 줄: **`t1 = trip * 1000`**. 소스는 `total = total + trip;`뿐이고 트리에도 곱셈은 없다. `trip`은 km, `total`은 m라서
의미 분석이 `Convert factor=1000` 노드를 넣었고, IR에서 그것이 평범한 곱셈이 됐다. IR에는 단위가 없다. 루프는 `L1:`,
`ifFalse i < 3 goto L2`, `goto L1`로 풀렸고, `t1`, `t2`, `t3`은 임시 변수다. `_sf` 줄은 유효숫자 개수를 따라가는 코드다.

명세 예제에서도 같은 변환이 보인다(`./run.sh --phase ir examples/example.phc`의 `t2 = trip * 1000`, `t3 = d + t2`).
`ir_medium.phc`는 if-else가 `ifFalse ... goto L3` / `goto L4`로, 배열 접근이 `xs[i] = 1.5`, `t2 = xs[0]`으로 내려간 모습이다.

## 8–9분: 처음 보는 테스트 실행

받은 파일을 확장자와 상관없이 그대로 넘긴다.

```sh
./run.sh --phase lex   their.src
./run.sh --phase parse their.src
./run.sh --phase sema  their.src
./run.sh --phase ir    their.src
echo $?
```

## 9–10분: 질문

예상 질문과 답할 파일: 이름이 선언됐는지 어디서 확인하나 → `physic/semantic/symbols.py`(`lookup`이 안쪽 스코프부터 찾는다),
호출하는 곳은 `physic/semantic/checker.py`의 `_lookup`(SEM003). 단위 변환 계수는 → `physic/units.py`의 `scale`.

## 보너스: 실제로 실행

x86-64 어셈블리로 컴파일해서 실행한다(Windows·macOS는 Docker `gcc:14`, Linux는 gcc). 프로그램 출력만 나온다.

```text
$ ./run.sh --phase run examples/example.phc
10.2 m/s
2.6e3 m
$ ./run.sh --phase run demo/ir_easy.phc
7.5e3 m
$ ./run.sh --phase asm demo/ir_easy.phc     # 생성된 어셈블리
```

`--phase run`의 종료 코드는 프로그램 자신의 것이다(0으로 나누면 `runtime error: decimal division by zero`와 1).
