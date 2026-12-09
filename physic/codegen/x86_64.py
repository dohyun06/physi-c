"""TAC -> x86-64 assembly (AT&T syntax, System V ABI, PIE), one stack slot per TAC name.

Every variable and temp lives in main's frame (int: 8 bytes, dec: 16 = coef, exp; arrays:
size x element). Each TAC instruction loads its operands into registers, operates, and stores
the result back. int arithmetic is inline; dec arithmetic calls physic/runtime/runtime.s.
"""

from ..ir import tac as T

JUMP_IF_FALSE = {"<": "jge", ">": "jle", "<=": "jg", ">=": "jl", "==": "jne", "!=": "je"}
DEC_FUNCS = {"+": "phc_dec_add", "-": "phc_dec_sub", "*": "phc_dec_mul", "/": "phc_dec_div"}
INT_OPS = {"+": "addq", "-": "subq", "*": "imulq"}


def _asm_string(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


class Codegen:
    def __init__(self, func, precision):
        self.f = func
        self.precision = precision
        self.out = []
        self.strings = {}       # unit text -> label
        self.decs = {}          # (coef, exp) -> label of a .rodata constant (sf_add needs an address)
        self.slots = {}         # name -> offset from %rbp (lowest address of the slot)
        self.uses_div_zero = False
        size = 0
        for name, v in func.vars.items():
            size += (16 if v.kind == "dec" else 8) * (v.size or 1)
            self.slots[name] = -size
        self.frame = (size + 15) // 16 * 16

    def emit(self, line):
        self.out.append("        " + line)

    def label(self, name):
        return f".Lmain_{name}"

    def string(self, text):
        if text not in self.strings:
            self.strings[text] = f".Lstr{len(self.strings)}"
        return self.strings[text]

    # ---------- operands ----------

    def load_int(self, op, reg):
        if isinstance(op, T.IntConst):
            if -2**31 <= op.value < 2**31:
                self.emit(f"movq ${op.value}, {reg}")
            else:
                self.emit(f"movabsq ${op.value}, {reg}")
        else:
            self.emit(f"movq {self.slots[op]}(%rbp), {reg}")

    def load_dec(self, op, coef, exp):
        if isinstance(op, T.DecConst):
            self.load_int(T.IntConst(op.coef), coef)
            self.load_int(T.IntConst(op.exp), exp)
        else:
            self.emit(f"movq {self.slots[op]}(%rbp), {coef}")
            self.emit(f"movq {self.slots[op] + 8}(%rbp), {exp}")

    def dec_addr(self, op, reg):
        """Address of a dec operand: its stack slot, or a .rodata copy of a constant."""
        if isinstance(op, T.DecConst):
            key = (op.coef, op.exp)
            if key not in self.decs:
                self.decs[key] = f".Ldec{len(self.decs)}"
            self.emit(f"leaq {self.decs[key]}(%rip), {reg}")
        else:
            self.emit(f"leaq {self.slots[op]}(%rbp), {reg}")

    def store_int(self, name, reg="%rax"):
        self.emit(f"movq {reg}, {self.slots[name]}(%rbp)")

    def store_dec(self, name, coef="%rax", exp="%rdx"):
        self.emit(f"movq {coef}, {self.slots[name]}(%rbp)")
        self.emit(f"movq {exp}, {self.slots[name] + 8}(%rbp)")

    def call_dec(self, func, a, b=None):
        self.load_dec(a, "%rdi", "%rsi")
        if b is not None:
            self.load_dec(b, "%rdx", "%rcx")
        self.emit(f"call {func}")

    # ---------- function ----------

    def generate(self):
        self.out += ["        .text", "        .globl main", "main:"]
        self.emit("pushq %rbp")
        self.emit("movq %rsp, %rbp")
        if self.frame:
            self.emit(f"subq ${self.frame}, %rsp")
            self.out.append("        # zero every slot: uninitialized variables and arrays start at 0")
            self.emit(f"leaq -{self.frame}(%rbp), %rdi")
            self.emit("xorl %eax, %eax")
            self.emit(f"movl ${self.frame // 8}, %ecx")
            self.emit("rep stosq")
        for name, v in self.f.vars.items():
            if v.init:
                step = 16 if v.kind == "dec" else 8
                self.out.append(f"        # fill {name}[{v.size or 1}] with {v.init}")
                for i in range(v.size or 1):
                    self.emit(f"movq ${v.init}, {self.slots[name] + i * step}(%rbp)")
        self.out.append(f"        # --precision={self.precision}")
        self.emit(f"movq ${self.precision}, phc_precision(%rip)")
        for ins in self.f.code:
            self.out.append(f"        # {ins}" if not isinstance(ins, T.Label) else "")
            getattr(self, "ins_" + type(ins).__name__)(ins)
        # TAC always ends with return; this is only reached through the div-zero path below
        if self.uses_div_zero:
            self.out.append(self.label("div_zero") + ":")
            self.emit("call phc_int_div_zero")
        if self.strings or self.decs:
            self.out.append("        .section .rodata")
        if self.decs:
            self.emit(".p2align 3")
            for (coef, exp), lab in self.decs.items():
                self.out.append(f"{lab}:")
                self.emit(f".quad {coef}, {exp}")
        if self.strings:
            for text, lab in self.strings.items():
                self.out.append(f"{lab}:")
                self.emit(f".string {_asm_string(text)}")
        self.out.append('        .section .note.GNU-stack,"",@progbits')
        return "\n".join(self.out) + "\n"

    # ---------- instructions ----------

    def ins_Copy(self, ins):
        if self.f.vars[ins.dst].kind == "dec":
            self.load_dec(ins.src, "%rax", "%rdx")
            self.store_dec(ins.dst)
        else:
            self.load_int(ins.src, "%rax")
            self.store_int(ins.dst)

    def ins_Bin(self, ins):
        if ins.kind == "dec":
            if ins.wide:
                self.emit(f"movq ${T.WIDE_PRECISION}, phc_precision(%rip)")
            self.call_dec(DEC_FUNCS[ins.op], ins.a, ins.b)
            if ins.wide:
                self.emit(f"movq ${self.precision}, phc_precision(%rip)")
            self.store_dec(ins.dst)
            return
        self.load_int(ins.a, "%rax")
        self.load_int(ins.b, "%rcx")
        if ins.op == "/":
            # C semantics: truncate toward zero; x / -1 is a negation (idiv would trap on INT64_MIN)
            self.uses_div_zero = True
            self.emit("testq %rcx, %rcx")
            self.emit(f"jz {self.label('div_zero')}")
            self.emit("cmpq $-1, %rcx")
            self.emit("jne 1f")
            self.emit("negq %rax")
            self.emit("jmp 2f")
            self.out.append("1:")
            self.emit("cqto")
            self.emit("idivq %rcx")
            self.out.append("2:")
        else:
            self.emit(f"{INT_OPS[ins.op]} %rcx, %rax")
        self.store_int(ins.dst)

    def ins_Neg(self, ins):
        if ins.kind == "dec":
            self.call_dec("phc_dec_neg", ins.a)
            self.store_dec(ins.dst)
        else:
            self.load_int(ins.a, "%rax")
            self.emit("negq %rax")
            self.store_int(ins.dst)

    def ins_IntToDec(self, ins):
        self.load_int(ins.src, "%rax")
        self.store_dec(ins.dst, "%rax", "$0")

    def ins_Min(self, ins):
        self.load_int(ins.a, "%rax")
        self.load_int(ins.b, "%rcx")
        self.emit("cmpq %rcx, %rax")
        self.emit("cmovg %rcx, %rax")
        self.store_int(ins.dst)

    def ins_Call(self, ins):
        # the only call is sf_add(a, a_sf, b, b_sf, r); the runtime takes the decimals by address
        a, a_sf, b, b_sf, r = ins.args
        self.dec_addr(a, "%rdi")
        self.load_int(a_sf, "%rsi")
        self.dec_addr(b, "%rdx")
        self.load_int(b_sf, "%rcx")
        self.dec_addr(r, "%r8")
        self.emit("call phc_sf_add")
        self.store_int(ins.dst)

    def element(self, array, index, reg):
        """Address operand of array[index]; the index goes in reg (no bounds check)."""
        self.load_int(index, reg)
        if self.f.vars[array].kind == "dec":
            self.emit(f"shlq $4, {reg}")
            return lambda off=0: f"{self.slots[array] + off}(%rbp,{reg})"
        return lambda off=0: f"{self.slots[array] + off}(%rbp,{reg},8)"

    def ins_Load(self, ins):
        at = self.element(ins.array, ins.index, "%rcx")
        self.emit(f"movq {at()}, %rax")
        if self.f.vars[ins.array].kind == "dec":
            self.emit(f"movq {at(8)}, %rdx")
            self.store_dec(ins.dst)
        else:
            self.store_int(ins.dst)

    def ins_Store(self, ins):
        dec = self.f.vars[ins.array].kind == "dec"
        if dec:
            self.load_dec(ins.src, "%rax", "%rdx")
        else:
            self.load_int(ins.src, "%rax")
        at = self.element(ins.array, ins.index, "%rcx")
        self.emit(f"movq %rax, {at()}")
        if dec:
            self.emit(f"movq %rdx, {at(8)}")

    def ins_Label(self, ins):
        self.out.append(self.label(ins.name) + ":")

    def ins_Goto(self, ins):
        self.emit(f"jmp {self.label(ins.label)}")

    def ins_IfFalse(self, ins):
        if ins.kind == "dec":
            self.call_dec("phc_dec_cmp", ins.a, ins.b)    # eax = -1, 0, 1; then compare it with 0
            self.emit("cmpl $0, %eax")
        else:
            self.load_int(ins.a, "%rax")
            self.load_int(ins.b, "%rcx")
            self.emit("cmpq %rcx, %rax")
        self.emit(f"{JUMP_IF_FALSE[ins.op]} {self.label(ins.label)}")

    def ins_Print(self, ins):
        if ins.kind == "dec" and ins.sf is not None:
            self.load_dec(ins.value, "%rdi", "%rsi")
            self.load_int(ins.sf, "%rdx")
            self.emit(f"leaq {self.string(ins.unit)}(%rip), %rcx")
            self.emit("call phc_print_dec_sf")
            return
        if ins.kind == "dec":
            self.load_dec(ins.value, "%rdi", "%rsi")
            self.emit(f"leaq {self.string(ins.unit)}(%rip), %rdx")
            self.emit("call phc_print_dec")
            return
        self.load_int(ins.value, "%rsi")
        if ins.unit:
            self.emit(f"leaq {self.string(ins.unit)}(%rip), %rdx")
        fmt = "%ld %s\n" if ins.unit else "%ld\n"
        self.emit(f"leaq {self.string(fmt)}(%rip), %rdi")
        self.emit("xorl %eax, %eax")
        self.emit("call printf@PLT")

    def ins_Return(self, ins):
        self.load_int(ins.value, "%rax")
        self.emit("leave")
        self.emit("ret")


def generate(func, precision=14):
    """Assembly text for one TacFunction (the runtime is linked separately)."""
    return Codegen(func, precision).generate()
