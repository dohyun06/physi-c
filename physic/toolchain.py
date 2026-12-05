"""Assemble, link and run generated code: gcc directly on Linux x86-64, otherwise gcc:14 in Docker.

gcc only assembles and links here (generated main + physic/runtime/runtime.s); no C is compiled.
"""

import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

RUNTIME = (Path(__file__).parent / "runtime" / "runtime.s").resolve()
IMAGE = "gcc:14"
NO_TOOLCHAIN = "no toolchain: need gcc on Linux x86-64, or Docker with the gcc:14 image"


class ToolchainError(Exception):
    pass


def _native():
    return sys.platform.startswith("linux") and platform.machine() == "x86_64" and shutil.which("gcc")


def available():
    """True if programs can be built and run (native gcc, or Docker with the gcc:14 image)."""
    if _native():
        return True
    if not shutil.which("docker"):
        return False
    r = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True)
    return r.returncode == 0


def _sh(script, workdir):
    """Run a sh script in workdir; {rt} in the script is the runtime.s path."""
    if _native():
        return subprocess.run(["sh", "-c", script.replace("{rt}", shlex.quote(str(RUNTIME)))],
                              cwd=workdir, capture_output=True, text=True)
    if not shutil.which("docker"):
        raise ToolchainError(NO_TOOLCHAIN)
    # pin amd64: on arm64 hosts a plain gcc:14 resolves to the arm64 image, which can't assemble x86-64
    cmd = ["docker", "run", "--rm", "--platform", "linux/amd64", "-v", f"{workdir}:/work",
           "-v", f"{RUNTIME.parent}:/rt:ro", "-w", "/work", IMAGE, "sh", "-c", script.replace("{rt}", "/rt/runtime.s")]
    return subprocess.run(cmd, capture_output=True, text=True)


def assemble_and_link(asm_text, output_path):
    """Write <output>.s next to output_path and link it with the runtime into an ELF executable."""
    if not _native() and not shutil.which("docker"):
        raise ToolchainError(NO_TOOLCHAIN)   # before writing anything
    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_name(out.name + ".s").write_text(asm_text, encoding="utf-8", newline="\n")
    name = shlex.quote(out.name)
    r = _sh(f"gcc -o {name} {name}.s {{rt}}", out.parent)
    if r.returncode != 0:
        raise ToolchainError(f"gcc failed:\n{r.stdout}{r.stderr}")


def run_binary(path):
    """Run a built program -> (stdout and stderr merged, exit code)."""
    path = Path(path).resolve()
    r = _sh(f"./{shlex.quote(path.name)} 2>&1", path.parent)
    return r.stdout, r.returncode


def build_and_run_many(workdir, programs):
    """Build and run many programs with one toolchain call (one `docker run`).
    programs: name -> asm text. Returns name -> (output, exit code)."""
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    steps = []
    for name, asm in programs.items():
        (workdir / f"{name}.s").write_text(asm, encoding="utf-8", newline="\n")
        n = shlex.quote(name)
        steps.append(f"rm -f {n}.out {n}.code; gcc -o {n} {n}.s {{rt}} > {n}.out 2>&1 "
                     f"&& {{ ./{n} > {n}.out 2>&1; echo $? > {n}.code; }}")
    r = _sh("; ".join(steps), workdir)
    results = {}
    for name in programs:
        out_file = workdir / f"{name}.out"
        output = out_file.read_text(encoding="utf-8") if out_file.exists() else r.stderr
        code_file = workdir / f"{name}.code"
        if not code_file.exists():
            raise ToolchainError(f"{name}: build failed:\n{output}")
        results[name] = (output, int(code_file.read_text()))
    return results
