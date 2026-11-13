# Physi-C

GIST EC3204 텀 프로젝트. miniC에 물리 단위 타입, decimal 수, 유효숫자, 대화형 오타 교정을 더한 언어의 컴파일러
(Python + Lark → x86-64 어셈블리).

```sh
pip install -e ".[test]"
python -m physic examples/example.phc --emit=tokens   # tokens | ast | typed-ast | tac | asm
python -m pytest
```

전체 컴파일(M6: `--sigfigs=off`만). Linux에서는 gcc로, Windows에서는 Docker `gcc:14`로 어셈블·링크한다.

```sh
python -m physic examples/example.phc --sigfigs=off -o build/example     # build/example.s도 남는다
docker run --rm -v "$PWD/build:/work" -w /work gcc:14 ./example
```

설계: [docs/DESIGN.md](docs/DESIGN.md) · LLM 사용 기록: [docs/LLM_USAGE.md](docs/LLM_USAGE.md)
