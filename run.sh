#!/bin/sh
# ./run.sh --phase <lex|parse|sema|ir|opt|asm|run> FILE [compiler flags]   (exit 0 ok, 2 bad program, 1 compiler bug)
dir=$(cd "$(dirname "$0")" && pwd)
py=python3; "$py" -c '' 2>/dev/null || py=python   # the Windows Store python3 stub exists but fails
[ -x "$dir/.venv/bin/python" ] && py="$dir/.venv/bin/python"
PYTHONPATH="$dir" exec "$py" -m physic "$@"
