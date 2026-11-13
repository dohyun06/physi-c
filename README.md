# Physi-C

GIST EC3204 텀 프로젝트. miniC에 물리 단위 타입, decimal 수, 유효숫자, 대화형 오타 교정을 더한 언어의 컴파일러
(Python + Lark → x86-64 어셈블리).

```sh
pip install -e ".[test]"
python -m physic examples/example.phc --emit=tokens   # tokens | ast | typed-ast | tac | asm
python -m pytest
```

전체 컴파일. Linux에서는 gcc로, Windows에서는 Docker `gcc:14`로 어셈블·링크한다. `--sigfigs`는 기본 `on`(유효숫자로 출력).

```sh
python -m physic examples/example.phc -o build/example                  # build/example.s도 남는다
docker run --rm -v "$PWD/build:/work" -w /work gcc:14 ./example
# 10.2 m/s
# 2.6e3 m
python -m physic examples/example.phc --sigfigs=off -o build/example     # 유효숫자 없이 계산값 그대로
# 10.204081632653 m/s
# 2600.0 m
```

설계: [docs/DESIGN.md](docs/DESIGN.md) · LLM 사용 기록: [docs/LLM_USAGE.md](docs/LLM_USAGE.md)
