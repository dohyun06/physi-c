# Physi-C

Physi-C는 GIST EC3204(컴파일러) 텀 프로젝트로 만든 언어와 그 컴파일러다. miniC(`int main()` 하나, `int`, 배열, `if`/`while`, `print`)에
**물리 단위 타입**(`[m/s^2] g = 9.81;`), **정확한 decimal 수**, **유효숫자** 계산, **대화형 오타 교정**을 더했다. 단위가 맞지 않는 식
(`d + t`, m + s)은 컴파일 에러이고, 같은 차원의 다른 단위(km와 m, km/h와 m/s)는 정확한 분수 계수로 자동 변환된다. 컴파일러는
Python + Lark로 썼고 x86-64 어셈블리(AT&T, System V ABI)를 낸다. decimal 산술과 유효숫자 출력은 손으로 쓴 어셈블리 런타임
(`physic/runtime/runtime.s`)이 하며, gcc는 어셈블·링크에만 쓴다.

## 데모/채점용 실행

`run.sh`가 모든 단계의 공통 입구다. 필요한 것은 Python 3.10 이상과 `lark` 하나(`pip install lark`)이고, `pip install -e .`은
필요 없다(스크립트가 `PYTHONPATH`를 저장소로 잡는다). 어느 디렉터리에서 실행해도 되고, 파일 확장자는 상관없다.

```sh
./run.sh --phase lex   myfile.src    # 토큰: 줄:열 종류 '텍스트'
./run.sh --phase parse myfile.src    # AST (연산자 우선순위가 트리 깊이로 보인다)
./run.sh --phase sema  myfile.src    # 타입·단위가 붙은 AST, 변환 노드
./run.sh --phase ir    myfile.src    # 3주소 코드 (최적화 전, 레이블/goto, 임시 변수, 단위 변환 곱셈)
./run.sh --phase opt   myfile.src    # 최적화한 3주소 코드
./run.sh --phase asm   myfile.src    # x86-64 어셈블리
./run.sh --phase run   myfile.src    # build/myfile로 빌드하고 실행, 프로그램 출력만 (툴체인 필요)
```

뒤에 컴파일러 옵션을 더 붙일 수 있다(`./run.sh --phase run x.phc --sigfigs=off`). Python은 `python3 -c ''`가 실제로 성공할 때만
`python3`, 아니면 `python`을 쓴다(Windows Store의 `python3` 스텁 대비).

| 종료 코드 | 뜻 |
|---|---|
| 0 | 성공, 결과는 stdout |
| 2 | 잘못된 프로그램(어휘·구문·단위·의미 에러, 빈 파일, UTF-8 아닌 파일, 없는 파일)이나 잘못된 사용법. stderr에 에러 한 줄. 단 코드가 없는 파일(빈 파일, 공백·주석만)은 `--phase lex`에서 토큰 없이 0이고 `parse`부터 `SYN004`로 2 |
| 1 | 컴파일러 자체 버그. `internal compiler error: ...` 한 줄 (traceback 없음) |

`--phase run`은 빌드한 프로그램의 종료 코드를 그대로 돌려준다(런타임 에러 `runtime error: decimal division by zero`는 1).

에러는 한 줄이다. 오타일 때만 그 뒤에 후보 목록이 붙는다. `--context`를 주면 소스 줄과 `^` 표시도 나온다.

```text
myfile.src:4:14: error[UNIT001]: cannot add m and s
myfile.src: error[SYN004]: empty program: the file contains no code
physic: error[DRV001]: cannot read 'x.src': not a UTF-8 text file (invalid byte at offset 4)
myfile.src:2:13: warning[SF001]: ambiguous significant figures in '100'; write '100.' or '1.00e2' to state them
```

- 에러 코드 전체 목록과 예시: [docs/errors.md](docs/errors.md)
- 데모 대본과 예제: [demo/README.md](demo/README.md)
- AI 사용 보고: [docs/AI_USAGE.md](docs/AI_USAGE.md)

## 언어 맛보기

명세 예제 (`examples/example.phc`):

```c
int main() {
    [m] d = 100.0;
    [s] t = 9.80;
    [km] trip = 2.5;
    [m/s^2] g = 9.81;
    auto v = d / t;            // m/s로 추론
    [m] total = d + trip;      // km → m 자동 변환
    [m] xs[3];
    int i = 0;
    while (i < 3) { xs[i] = total * i; i = i + 1; }
    print(v);
    print(total);
    return 0;
}
```

| 모드 | 출력 |
|---|---|
| `--sigfigs=on` (기본) | `10.2 m/s` / `2.6e3 m` |
| `--sigfigs=off` | `10.204081632653 m/s` / `2600.0 m` |

- 리터럴은 문맥의 단위를 받는다(`[m] d = 100.0;`은 100.0 m). 유효숫자는 쓴 모양으로 정한다: `100.0`은 4자리, `9.80`은 3자리,
  `100`은 1자리이고 모호하다는 경고가 나온다.
- `d / t`는 min(4, 3) = 3자리 → `10.2`. `d + trip`은 2.5 km = 2500 m(마지막 자리 10^2)를 따라 2자리 → `2.6e3`
  (마지막 유효 자리가 10 이상이면 지수 표기로 어느 0이 유효숫자인지 보인다).
- 다른 예제: `examples/projectile.phc`(운동학, while), `units_tour.phc`(단위 변환), `sigfigs_demo.phc`(유효숫자 규칙),
  `typo_demo.phc`(오타 교정).

## 설치

- Python 3.10 이상: `pip install -e ".[test]"` (의존성은 `lark`, 테스트용 `pytest`)
  - macOS(Homebrew Python)는 시스템 pip 설치가 막혀 있으니 레포에 venv를 만든다:
    `python3 -m venv .venv && .venv/bin/pip install -e ".[test]"`. `run.sh`는 `.venv/bin/python`이 있으면 venv를 켜지 않아도 그것을 쓴다.
- 어셈블·링크·실행용 x86-64 Linux 툴체인
  - **Windows**: Docker Desktop을 켜고 `docker pull --platform linux/amd64 gcc:14`. 컴파일러가 `gcc:14` 컨테이너 안에서 gcc를 부른다.
  - **macOS**: Docker Desktop이나 OrbStack을 켜고 `docker pull --platform linux/amd64 gcc:14`. Apple Silicon에서도 amd64 이미지를 에뮬레이션으로 돌린다.
  - **Linux x86-64**: `gcc`가 있으면 직접 쓴다(Docker 불필요).
- 툴체인은 전체 컴파일(`-o`)과 e2e 테스트에만 필요하다. `--emit`으로 보는 중간 단계와 나머지 테스트는 Python만 있으면 된다.

## 사용법

전체 컴파일(`build/example`과 생성한 어셈블리 `build/example.s`가 생긴다. `-o`의 디렉터리가 없으면 만든다):

```sh
python -m physic examples/example.phc -o build/example
python -m physic examples/example.phc --sigfigs=off -o build/example_off
```

실행. 결과물은 Linux ELF라서 Windows·macOS에서는 Docker로 실행한다.

```sh
# Linux
./build/example

# macOS
docker run --rm --platform linux/amd64 -v "$PWD/build:/work" -w /work gcc:14 ./example

# Windows PowerShell
docker run --rm --platform linux/amd64 -v "${PWD}/build:/work" -w /work gcc:14 ./example

# Windows Git Bash: MSYS가 /work 같은 경로를 Windows 경로로 바꾸지 않게 MSYS_NO_PATHCONV=1
MSYS_NO_PATHCONV=1 docker run --rm --platform linux/amd64 -v "$PWD/build:/work" -w /work gcc:14 ./example
# 10.2 m/s
# 2.6e3 m
```

### 옵션

| 옵션 | 뜻 |
|---|---|
| `source` | 소스 파일(UTF-8) |
| `-o PATH` | 출력 실행 파일(기본 `a.out`). `PATH.s`도 남는다 |
| `--emit=STAGE` | 한 단계의 결과를 출력하고 멈춤: `tokens`, `ast`, `typed-ast`, `tac`, `opt-tac`, `asm` |
| `--phase=NAME` | `run.sh`용 이름: `lex`, `parse`, `sema`, `ir`, `opt`, `asm`, `run`(빌드 후 실행) |
| `--context` | 에러 줄 아래에 소스 줄과 `^` 표시 |
| `-O0` / `-O1` | 최적화 끔 / 켬(기본 `-O1`: 상수 전파·폴딩, int 대수 단순화, 복사 전파, 죽은 코드 제거) |
| `--sigfigs=on\|off` | 유효숫자 추적·출력(기본 `on`). `off`면 계산값을 그대로 출력하고 모호한 리터럴 경고도 끈다 |
| `--precision=N` | decimal 계산 정밀도(유효 자리 수, 1~18, 기본 14, ROUND_HALF_EVEN) |
| `--auto-fix` | 오타의 1순위 후보가 차원까지 맞으면 자동으로 고치고 한 줄만 알린다 |
| `--no-interactive` | 오타 메뉴 없이 에러와 후보만 출력하고 종료 코드 2(입력이 TTY가 아니면 자동으로 이 모드) |

명령줄 인자 오류(argparse)는 사용법과 함께, 그 밖의 모든 컴파일 에러는 `FILE:LINE:COL: error[CODE]: message` 한 줄과 함께
종료 코드 2로 끝난다(위 "데모/채점용 실행"). `--context`를 주면:

```text
x.phc:4:14: error[UNIT001]: cannot add m and s
   4 |     auto x = d + t;
     |              ^^^^^
```

오타 교정(`examples/typo_demo.phc`). 메뉴는 터미널(TTY)에서만 뜬다. Git Bash(mintty)에서는 Python이 TTY로 보이지 않을 수 있으니
PowerShell이나 `winpty python ...`으로 실행한다.

```text
$ python -m physic examples/typo_demo.phc --emit=typed-ast
examples/typo_demo.phc:14:16: error[SEM003]: 'velocty' is not declared
Did you mean:
  [1] velocity  : m/s  <- dimension matches
  [2] velocity2 : m    (mismatch: cannot assign m*s to m)
  [0] cancel compilation
>
```

### `--emit` 단계 예시

```c
int main() {
    [km] trip = 2.5;
    [m] d = trip;
    print(d);
    return 0;
}
```

| 단계 | 출력(일부) |
|---|---|
| `tokens` | `2:5 LSQB '['` / `2:6 NAME 'km'` / `2:17 DEC_LIT '2.5'` ... |
| `ast` | `VarDecl name='trip'` → `QuantityTypeSpec` → `UnitSym symbol='km'`, `DecLit text='2.5' coef=25 exp=-1` |
| `typed-ast` | `VarDecl name='d' : QuantityType(dimension=(1,0,0,0,0,0,0), scale=1, display='m')`, `Convert factor=1000 : m sf=trip_sf` |
| `tac` | `t1 = trip * 1000` / `d = t1` / `d_sf = trip_sf` / `print d sf=d_sf "m"` |
| `opt-tac` | `print 2500.0 sf=2 "m"` / `return 0` |
| `asm` | `movq $25000, %rdi` / `movq $-1, %rsi` / `movq $2, %rdx` / `call phc_print_dec_sf` |

## 구조

```
source.phc
  │  physic/lexer_parser.py      Lark LALR(1) (physic/grammar/physic.lark) → 토큰 → parse tree → AST (ast_nodes.py)
  │  physic/decimal_lit.py       decimal 리터럴 → 정확한 (coef, exp)와 유효숫자 개수
  ▼
  physic/semantic/checker.py     단위 검사, auto 추론, Convert 노드 삽입 (units.py, symbols.py)
  physic/semantic/typo.py        오타 교정 루프 (고칠 때마다 checker를 처음부터 다시)
  physic/semantic/sigfigs.py     유효숫자 기호 주석, 모호한 리터럴 경고
  ▼
  physic/ir/tac.py               AST → 3주소 코드 (단위는 여기서 사라짐)   physic/ir/interp.py: TAC 인터프리터(테스트 기준)
  ▼
  physic/opt/                    cfg, constprop, algebra, copyprop, dce (-O1, 고정점까지 반복)
  ▼
  physic/codegen/x86_64.py       TAC → x86-64 asm (스택 슬롯)
  ▼
  physic/toolchain.py            gcc -o out out.s physic/runtime/runtime.s  (Linux gcc 또는 Docker gcc:14)
```

드라이버는 `physic/cli.py`, 진단 형식은 `physic/errors.py`.

## 테스트

```sh
python -m pytest          # 전체 (툴체인이 없으면 e2e만 skip)
python -m pytest -q tests/test_spec_cases.py     # 명세 표
ruff check .              # lint
vulture                   # 죽은 코드 (설정은 pyproject.toml)
```

| 위치 | 확인하는 것 |
|---|---|
| `tests/{lexer,parser,semantic,typo,tac,opt,codegen}/*.phc` | 골든 테스트(`tests/test_golden.py`): 단계별 `--emit` 출력(+ stderr, 종료 코드)을 `.expected`와 비교. 첫 줄 `// args:`로 옵션 지정 |
| `tests/semantic/test_*.py` | decimal 리터럴, 단위 테이블 단위 테스트 |
| `tests/typo/test_interactive.py` | 대화형 메뉴(선택, 취소, 잘못된 입력, EOF), 편집 거리 |
| `tests/tac/test_interp.py` | TAC 인터프리터, 유효숫자 출력 형식 표 |
| `tests/opt/test_opt.py`, `test_equivalence.py` | 최적화 패스, 최적화 전후 인터프리터 등가(모든 프로그램 + 고정 시드 무작위 프로그램) |
| `tests/e2e/test_e2e.py` | 프로그램마다 `-O0`/`-O1`로 실제 빌드·실행해 `.expected` **그리고** 인터프리터 출력과 비교 |
| `tests/e2e/test_random_decimal.py`, `test_random_sigfigs.py` | 무작위 식으로 어셈블리 런타임을 Python `decimal`·인터프리터와 차분 비교 |
| `tests/e2e/test_examples.py` | `examples/`의 데모를 빌드·실행 |
| `tests/cli/test_cli_errors.py` | 없는 파일, 디렉터리, 권한, UTF-8 아님, 빈 파일, `-o` 실패, 툴체인 없음 → 종료 코드 2와 한 줄 에러 |
| `tests/cli/test_robustness.py` | 빈 파일, 공백, 주석만, 무작위 유니코드, 제어 문자, 1 MB 한 줄, 바이너리 → 2와 코드 한 줄. 내부 예외 → 1 |
| `tests/test_errors_doc.py` | `docs/errors.md`의 모든 코드가 예시로 실제로 나오고, 소스의 모든 코드가 문서에 있음 |
| `tests/test_demo.py` | `demo/`의 모든 파일이 약속한 종료 코드(0 또는 2)를 냄 |
| `tests/test_fuzz.py` | 변이 퍼징(고정 시드 600개 × 4모드): 성공 아니면 `CompileError`뿐, CLI 경로 종료 코드는 0 또는 2, 크래시 회귀 테스트 |
| `tests/test_spec_cases.py` | 명세의 필수 테스트 표(아래) |

e2e 테스트(`tests/e2e/`, `test_spec_cases.py`의 `test_e2e`)는 Linux gcc나 Docker `gcc:14`가 없으면 skip된다. 모든 프로그램을
`docker run` 한 번으로 빌드·실행하므로 Windows에서도 전체가 20초 안팎이다.

### 명세 테스트 표 → 테스트

모두 `tests/test_spec_cases.py`에 있다. 같은 내용의 골든 파일도 괄호에 적었다.

| 단계 | 입력 | 기대 | 테스트 |
|---|---|---|---|
| Lexer | `[m] d = 100.0$;` | `spec.phc:2:18: error[LEX001]: unexpected character '$'` | `test_lexer_unexpected_character` (`tests/lexer/bad_char`) |
| Parser | `[m/s^2 g = 9.81;` | `error[SYN002]: expected ']'` | `test_parser_missing_rsqb` (`tests/parser/missing_rsqb`) |
| Parser | `[m/s^2]` | `QuantityType(dimension=(1,0,-2,0,0,0,0), scale=1)` | `test_parser_quantity_type` (`tests/semantic/unit_type`) |
| Semantic | `d + t` | `error[UNIT001]: cannot add m and s` | `test_semantic_cannot_add` (`tests/semantic/add_mismatch`) |
| Semantic | `[m] y = v;` | `error[UNIT004]: cannot assign m/s to m` | `test_semantic_cannot_assign` (`tests/semantic/assign_mismatch`) |
| Semantic | `if (d < t)` | `error[UNIT003]: cannot compare m and s` | `test_semantic_cannot_compare` (`tests/semantic/compare_mismatch`) |
| Semantic | `[m] h = 100;` | `warning[SF001]: ambiguous significant figures` | `test_semantic_ambiguous_sigfigs_warning` (`tests/semantic/ambiguous_int`) |
| Typo | `[m] dist = velocty * t;` | 1순위 후보 `velocity` | `test_typo_velocity_first_candidate` (`tests/typo/velocty_no_interactive`) |
| Typo | `[mx] z = 1.0;` | `error[UNIT005]: unknown unit 'mx'`, 후보 `m` 등 | `test_typo_unknown_unit_candidates` (`tests/typo/unknown_unit_mx`) |
| TAC | `total = d + trip` | `t2 = trip * 1000`, `t3 = d + t2` | `test_tac_unit_conversion` (`tests/tac/example_on`) |
| Opt | 명세 예제 | v, total 상수 폴딩, `_sf` 코드 제거 | `test_opt_example_folded` (`tests/opt/example_on`) |
| E2E | 명세 예제 | `10.2 m/s` / `2.6e3 m` (off: `10.204081632653 m/s` / `2600.0 m`) | `test_e2e[example_on]`, `test_e2e[example_off]` |
| 까다로운 경우 | `[km/h] a = 72.0; [m/s] b = a;` | 자동 변환, `20.0 m/s` | `test_e2e[kmh_to_ms]` |
| 까다로운 경우 | `[J] e; [N*m] tq; e = tq;` | 허용(같은 차원, 알려진 한계). `tq`를 값 없이 읽어서 `SEM016` 경고 | `test_joule_equals_newton_metre_allowed`, `test_e2e[joule_newton_metre]` |
| 까다로운 경우 | `1.0 / 3.0`, `--sigfigs=off` | precision 5에서 `0.33333`, 기본 `0.33333333333333` | `test_e2e[third_precision5]`, `test_e2e[third_default]` |
| 까다로운 경우 | `--precision=0`, `--precision=19` | `physic: error[DRV002]`, 종료 코드 2(툴체인 호출 전) | `test_precision_out_of_range[0]`, `test_precision_out_of_range[19]` |
| 까다로운 경우 | 유효숫자가 바뀌는 루프 | 런타임 `sf_add`가 실제로 실행됨 | `test_precision_change_in_loop_keeps_sf_add`, `test_e2e[sf_changes_in_loop]` |

명세 표의 `[m/s^2]` 줄은 Parser 단계로 적혀 있지만, 이 구현에서 `QuantityType` 해석은 의미 분석(`units.py`)이 하므로
`--emit=typed-ast`로 확인한다(DESIGN 13절).

## 최적화 효과 (-O0 / -O1)

`python -m physic.opt.stats`가 표를 다시 만든다. 명세 예제는 TAC 명령 29 → 7(76%), asm 명령 125 → 32(74%), 실행된 TAC 명령 46 → 14(70%).
`tests/e2e` 전체 합계는 TAC 50%, asm 53%, 실행 44% 감소. 전체 표와 해석은 [DESIGN.md 12절](docs/DESIGN.md#12-최적화-m8-physicopt).

```sh
python -m physic examples/example.phc --emit=tac       # 최적화 전
python -m physic examples/example.phc --emit=opt-tac   # print 10.204081632653 sf=3 "m/s" ...
```

## 알려진 한계

전체 목록과 이유는 [DESIGN.md 13절](docs/DESIGN.md#13-마무리-m9).

- J와 N*m을 구분하지 않는다(차원이 같다). `[J] e = tq;`가 허용된다.
- 함수는 `int main()` 하나뿐이다.
- 첫 에러에서 멈춘다(오타 교정 루프만 예외).
- 오타 자동 수정은 차원 일치를 편집 거리보다 우선한다(`dst`가 `dist` 대신 차원이 맞는 `t`로 고쳐질 수 있다).
- 배열 인덱스 범위 검사가 없다(C와 같음).
- −0이 없다(Python의 `-0.00`이 여기서는 `0.00`).
- 런타임 지수 범위를 검사하지 않는다. 리터럴 지수는 |e| ≤ 999.
- `--precision`은 1~18이고, 출력 자릿수는 precision을 넘지 않는다.
- ROUND_HALF_EVEN이라 `10.5`를 2자리로 반올림하면 `10`이다.
- 단위 변환 계수는 64비트에 들어가야 한다(`Gm^3` 불가). 단위 지수 ≤ 9, 배열 크기 ≤ 100000, 배열 전체 ≤ 7 MiB(스택 8 MiB, `SEM017`).
- 레지스터 할당, 공통 부분식 제거, 루프 최적화는 없다.

## 문서

- 설계 결정: [docs/DESIGN.md](docs/DESIGN.md) (체크리스트 대응은 14절)
- 에러 코드: [docs/errors.md](docs/errors.md)
- AI 사용 보고(요약): [docs/AI_USAGE.md](docs/AI_USAGE.md)
- LLM 사용 기록: [docs/LLM_USAGE.md](docs/LLM_USAGE.md)
