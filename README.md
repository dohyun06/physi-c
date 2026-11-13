# Physi-C

GIST EC3204 텀 프로젝트. miniC에 물리 단위 타입, decimal 수, 유효숫자, 대화형 오타 교정을 더한 언어의 컴파일러
(Python + Lark → x86-64 어셈블리).

```sh
pip install -e ".[test]"
python -m physic examples/example.phc --emit=tokens   # tokens | ast | typed-ast (이후 단계는 마일스톤마다 추가)
python -m pytest
```

설계: [docs/DESIGN.md](docs/DESIGN.md) · LLM 사용 기록: [docs/LLM_USAGE.md](docs/LLM_USAGE.md)
