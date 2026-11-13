# Physi-C runtime: decimal arithmetic, hand-written x86-64 assembly (AT&T syntax, System V ABI).
#
# A decimal value is a pair (coef, exp) of signed 64-bit integers: value = coef * 10^exp.
# Results match Python decimal with Context(prec=phc_precision, rounding=ROUND_HALF_EVEN):
# every operation is done exactly (in 128 bits where needed), then rounded once to
# phc_precision digits. Because precision <= 18, a rounded coefficient always fits int64.
#
# Exported routines (called from generated code):
#   phc_dec_add/sub/mul/div(ca, ea, cb, eb) -> rax = coef, rdx = exp
#       args in rdi, rsi, rdx, rcx. The result is returned the way System V returns a
#       struct of two INTEGER-class qwords: first in rax, second in rdx.
#   phc_dec_neg(ca, ea)                     -> rax:rdx (Python's unary minus rounds too)
#   phc_dec_cmp(ca, ea, cb, eb)             -> eax = -1, 0 or 1
#   phc_print_dec(coef, exp, unit)          prints like format(Decimal, 'f') [+ " " unit] + "\n"
#   phc_print_dec_sf(coef, exp, n, unit)    prints with n significant figures (DESIGN.md §11)
#   phc_sf_add(&a, a_n, &b, b_n, &r)        -> rax = significant figures of r = a +/- b
#   phc_int_div_zero()                      runtime error, exit 1
#
# Internally the arithmetic works in sign-magnitude form: a sign bit (in rbx) and an unsigned
# magnitude, 64-bit or 128-bit (hi:lo in r9:r8). Internal helpers (no leading phc_) use the
# register contracts written above each of them, not the System V ABI.

        .data
        .globl phc_precision
        .p2align 3
phc_precision:                      # digits kept by every operation; main stores --precision here
        .quad 14

        .section .rodata
        .p2align 4
pow10:                              # 10^k as 128-bit (lo, hi), k = 0..38 (10^38 < 2^127)
        .quad 0x1, 0x0    # 10^0
        .quad 0xa, 0x0    # 10^1
        .quad 0x64, 0x0    # 10^2
        .quad 0x3e8, 0x0    # 10^3
        .quad 0x2710, 0x0    # 10^4
        .quad 0x186a0, 0x0    # 10^5
        .quad 0xf4240, 0x0    # 10^6
        .quad 0x989680, 0x0    # 10^7
        .quad 0x5f5e100, 0x0    # 10^8
        .quad 0x3b9aca00, 0x0    # 10^9
        .quad 0x2540be400, 0x0    # 10^10
        .quad 0x174876e800, 0x0    # 10^11
        .quad 0xe8d4a51000, 0x0    # 10^12
        .quad 0x9184e72a000, 0x0    # 10^13
        .quad 0x5af3107a4000, 0x0    # 10^14
        .quad 0x38d7ea4c68000, 0x0    # 10^15
        .quad 0x2386f26fc10000, 0x0    # 10^16
        .quad 0x16345785d8a0000, 0x0    # 10^17
        .quad 0xde0b6b3a7640000, 0x0    # 10^18
        .quad 0x8ac7230489e80000, 0x0    # 10^19
        .quad 0x6bc75e2d63100000, 0x5    # 10^20
        .quad 0x35c9adc5dea00000, 0x36    # 10^21
        .quad 0x19e0c9bab2400000, 0x21e    # 10^22
        .quad 0x2c7e14af6800000, 0x152d    # 10^23
        .quad 0x1bcecceda1000000, 0xd3c2    # 10^24
        .quad 0x161401484a000000, 0x84595    # 10^25
        .quad 0xdcc80cd2e4000000, 0x52b7d2    # 10^26
        .quad 0x9fd0803ce8000000, 0x33b2e3c    # 10^27
        .quad 0x3e25026110000000, 0x204fce5e    # 10^28
        .quad 0x6d7217caa0000000, 0x1431e0fae    # 10^29
        .quad 0x4674edea40000000, 0xc9f2c9cd0    # 10^30
        .quad 0xc0914b2680000000, 0x7e37be2022    # 10^31
        .quad 0x85acef8100000000, 0x4ee2d6d415b    # 10^32
        .quad 0x38c15b0a00000000, 0x314dc6448d93    # 10^33
        .quad 0x378d8e6400000000, 0x1ed09bead87c0    # 10^34
        .quad 0x2b878fe800000000, 0x13426172c74d82    # 10^35
        .quad 0xb34b9f1000000000, 0xc097ce7bc90715    # 10^36
        .quad 0xf436a000000000, 0x785ee10d5da46d9    # 10^37
        .quad 0x98a224000000000, 0x4b3b4ca85a86c47a    # 10^38

msg_dec_div_zero:
        .string "runtime error: decimal division by zero\n"
msg_int_div_zero:
        .string "runtime error: integer division by zero\n"
fmt_unit:
        .string " %s\n"
fmt_sci:                            # sign, first digit, '.', n-1 more digits, 'e', exponent
        .string "%s%ld.%0*lde%ld"
fmt_sci1:                           # one significant figure: no point
        .string "%s%lde%ld"
str_minus:
        .string "-"

        .text

# ---------------------------------------------------------------- 128-bit helpers

# digits128: rax = number of decimal digits of the unsigned 128-bit r9:r8 (0 has 1 digit).
# Finds the smallest d with x < 10^d by walking the table. Clobbers r10, r11.
digits128:
        mov     $1, %eax
        lea     pow10(%rip), %r10
1:      cmp     $39, %eax               # x < 2^128 < 10^39, so 39 digits at most
        jae     3f
        mov     %rax, %r11
        shl     $4, %r11                # table entry offset = d * 16
        cmp     8(%r10,%r11), %r9       # compare high qwords first
        jb      3f                      #   x.hi < p.hi  -> x < 10^d
        ja      2f
        cmp     (%r10,%r11), %r8        # equal high qwords: compare low qwords
        jb      3f
2:      inc     %eax                    # x >= 10^d: at least d+1 digits
        jmp     1b
3:      ret

# mul128: r9:r8 *= rcx (unsigned; the caller guarantees the product fits 128 bits).
# (hi*2^64 + lo) * m = (hi*m)*2^64 + lo*m: the full 128-bit lo*m plus hi*m added to the
# high qword. Clobbers rax, rdx.
mul128:
        mov     %r9, %rax
        imul    %rcx, %rax              # low 64 bits of hi*m
        mov     %rax, %r9
        mov     %r8, %rax
        mul     %rcx                    # rdx:rax = lo*m
        mov     %rax, %r8
        add     %rdx, %r9
        ret

# div128: r9:r8 /= rcx (unsigned), remainder in rdx. Clobbers rax.
# `div` divides rdx:rax by a 64-bit value but faults if the quotient needs more than 64 bits,
# so it is done in two steps like long division with 64-bit "digits":
#   1) hi / m        -> quotient high qword, remainder r1 (< m)
#   2) (r1:lo) / m   -> quotient low qword; since r1 < m this quotient fits 64 bits
div128:
        mov     %r9, %rax
        xor     %edx, %edx
        div     %rcx
        mov     %rax, %r9
        mov     %r8, %rax
        div     %rcx                    # rdx still holds r1
        mov     %rax, %r8
        ret

# mulpow10: r9:r8 *= 10^r11, in steps of at most 10^19 (the largest power of ten in 64 bits).
# The caller guarantees the product fits 128 bits. Clobbers rax, rcx, rdx, r10, r11.
mulpow10:
        lea     pow10(%rip), %r10
1:      test    %r11, %r11
        jz      2f
        mov     $19, %eax
        cmp     %rax, %r11
        cmovb   %r11, %rax              # step = min(k, 19)
        sub     %rax, %r11
        shl     $4, %rax
        mov     (%r10,%rax), %rcx       # 10^step
        call    mul128
        jmp     1b
2:      ret

# ---------------------------------------------------------------- rounding

# round: round the magnitude r9:r8 at exponent rsi to phc_precision digits, ROUND_HALF_EVEN.
# round_prec: the same with the precision in rdx (1..18) instead; phc_print_dec_sf uses it to
# round to a significant-figure count. The precision is kept on the stack while rounding.
# rdi = sticky: 1 if the true value is a little above r9:r8 (a nonzero remainder that was
# already dropped, see phc_dec_div). Result: rax = magnitude (<= precision digits), rdx = exp.
# Clobbers rcx, rsi, rdi, r8-r11.
#
#   d = digits(x). If d <= prec, x is returned unchanged (Python keeps the exact exponent).
#   Otherwise k = d - prec digits are dropped and exp += k:
#     - the lowest k-1 digits only matter as "is anything nonzero": divide them off,
#       OR-ing each remainder into sticky (10^(k-1) can exceed 64 bits, so <= 19 at a time);
#     - one more division by 10 gives the round digit rd and the kept quotient q.
#   HALF_EVEN: round up if rd > 5, or rd == 5 and (sticky or q is odd); rd == 5 with nothing
#   below is an exact tie and goes to the even neighbour.
#   A round up of 99..9 gives 10^prec (prec+1 digits); that is 10^(prec-1) at exp+1.
round:
        mov     phc_precision(%rip), %rdx
round_prec:
        push    %rdx                            # (%rsp) = prec
        call    digits128
        sub     (%rsp), %rax                    # k = d - prec
        jg      1f
        mov     %r8, %rax                       # fits: no rounding
        mov     %rsi, %rdx
        add     $8, %rsp
        ret
1:      add     %rax, %rsi                      # exp += k
        lea     -1(%rax), %r11                  # k - 1 digits go into sticky
2:      test    %r11, %r11
        jz      3f
        mov     $19, %eax
        cmp     %rax, %r11
        cmovb   %r11, %rax                      # step = min(k-1, 19)
        sub     %rax, %r11
        shl     $4, %rax
        lea     pow10(%rip), %rcx
        mov     (%rcx,%rax), %rcx
        call    div128
        test    %rdx, %rdx
        setnz   %al
        movzbl  %al, %eax
        or      %rax, %rdi                      # sticky |= (remainder != 0)
        jmp     2b
3:      mov     $10, %ecx
        call    div128                          # rdx = round digit, r8 = q (r9 is now 0)
        cmp     $5, %rdx
        jb      5f                              # rd < 5: truncate
        ja      4f                              # rd > 5: up
        test    %rdi, %rdi                      # rd == 5
        jnz     4f                              #   something below: more than half, up
        test    $1, %r8
        jz      5f                              #   exact tie, q even: keep
4:      inc     %r8
        mov     (%rsp), %rcx
        shl     $4, %rcx
        lea     pow10(%rip), %rax
        cmp     (%rax,%rcx), %r8                # carried to 10^prec?
        jne     5f
        mov     %r8, %rax
        xor     %edx, %edx
        mov     $10, %ecx
        div     %rcx
        mov     %rax, %r8                       # 10^(prec-1)
        inc     %rsi
5:      mov     %r8, %rax
        mov     %rsi, %rdx
        add     $8, %rsp
        ret

# Shared tail of the arithmetic routines: round r9:r8 at exp rsi (sticky rdi), apply the
# sign in rbx (1 = negative), restore the callee-saved registers pushed on entry, return.
# A zero result stays +0 (neg 0 = 0); Python would sometimes give -0, see DESIGN.md §10.
finish_exact:
        xor     %edi, %edi
finish:
        call    round
        test    %rbx, %rbx
        jz      1f
        neg     %rax
1:      pop     %r15
        pop     %r14
        pop     %r13
        pop     %r12
        pop     %rbx
        ret

.macro SAVE_REGS                        # 5 pushes: rsp is 16-byte aligned again for libc calls
        push    %rbx
        push    %r12
        push    %r13
        push    %r14
        push    %r15
.endm

# ---------------------------------------------------------------- add / sub

# phc_dec_add(ca, ea, cb, eb), phc_dec_sub(ca, ea, cb, eb)
#
# Exact a + b needs both at the same exponent: with ea >= eb (swap if not), diff = ea - eb,
#   a + b = (|ca| * 10^diff  +/-  |cb|) * 10^eb
# |ca| * 10^diff fits 128 bits when digits(ca) + diff <= 38; then the sum is exact and round
# only acts if it has more than prec digits (100.0 + 2500 -> 2600.0 keeps exp -1).
#
# When the gap is bigger, b is tiny next to a. Scale a to exactly 21 digits instead:
#   s = ea + digits(ca) - 21,  A = |ca| * 10^(21 - digits(ca))  (exponent s)
# and replace b by a sticky +/-1 at exponent s. Why the rounded result is the same:
#   - A is a multiple of u = 10^(s+1), and |b| < u (the gap guarantees b's top digit is
#     below s+1), so the exact value lies strictly between A and A +/- u;
#   - A +/- 1 (at 10^s) lies strictly between them too;
#   - A +/- 1 has >= 20 digits and prec <= 18, so rounding drops >= 2 digits: every rounding
#     boundary (a half or whole unit of the last kept digit) is a multiple of u.
#   No boundary lies strictly between A and A +/- u, so both values round the same way.
# A zero b gives sticky 0, which is also exact; a zero a skips the scaling (A = 0).
phc_dec_sub:
        mov     $1, %r10d               # subtract = add with b's sign flipped
        jmp     add_common
        .globl  phc_dec_sub
        .globl  phc_dec_add
phc_dec_add:
        xor     %r10d, %r10d
add_common:
        SAVE_REGS
        xor     %ebx, %ebx              # rbx = sign a, rdi = |ca|
        test    %rdi, %rdi
        jns     1f
        neg     %rdi
        mov     $1, %ebx
1:      mov     %r10, %r12              # r12 = sign b (flipped for sub), rdx = |cb|
        test    %rdx, %rdx
        jns     2f
        neg     %rdx                    # also right for INT64_MIN: 2^63 as unsigned
        xor     $1, %r12
2:      cmp     %rcx, %rsi              # make a the one with the larger exponent
        jge     3f
        xchg    %rdi, %rdx
        xchg    %rsi, %rcx
        xchg    %rbx, %r12
3:      mov     %rsi, %r13
        sub     %rcx, %r13              # r13 = diff >= 0
        mov     %rdx, %r14              # r14 = |cb|
        mov     %rdi, %r8               # r9:r8 = A = |ca|
        xor     %r9d, %r9d
        test    %r8, %r8
        jz      5f                      # a == 0: A = 0 at exponent eb
        call    digits128
        add     %r13, %rax              # digits(ca) + diff
        cmp     $38, %rax
        jg      4f
        mov     %r13, %r11              # exact: A = |ca| * 10^diff at exponent eb
        mov     %rcx, %rsi
        call    mulpow10
        jmp     6f
4:      sub     %r13, %rax              # sticky: rax = digits(ca)
        mov     $21, %r11
        sub     %rax, %r11              # scale by 10^(21 - digits)
        add     %rax, %rsi
        sub     $21, %rsi               # s = ea + digits - 21
        call    mulpow10
        xor     %eax, %eax
        test    %r14, %r14
        setnz   %al
        mov     %rax, %r14              # b -> sticky 1 (or 0 if b == 0)
        jmp     6f
5:      mov     %rcx, %rsi
6:      cmp     %rbx, %r12              # combine A (sign rbx) and B = r14 (sign r12)
        jne     7f
        add     %r14, %r8               # same sign: add magnitudes
        adc     $0, %r9
        jmp     finish_exact
7:      test    %r9, %r9                # different signs: subtract the smaller magnitude
        jnz     8f
        cmp     %r14, %r8
        jae     8f
        mov     %r14, %rax              # |B| > |A|: B - A, sign of b
        sub     %r8, %rax
        mov     %rax, %r8
        mov     %r12, %rbx
        jmp     finish_exact
8:      sub     %r14, %r8               # |A| >= |B|: A - B, sign of a
        sbb     $0, %r9
        jmp     finish_exact

# ---------------------------------------------------------------- mul / neg

# phc_dec_mul(ca, ea, cb, eb): |ca| * |cb| < 2^126 is the exact 128-bit product (mul gives
# rdx:rax), exponent ea + eb, sign = sign a XOR sign b; then round once.
        .globl  phc_dec_mul
phc_dec_mul:
        SAVE_REGS
        xor     %ebx, %ebx
        mov     %rdx, %r8
        add     %rcx, %rsi              # exp = ea + eb
        test    %rdi, %rdi
        jns     1f
        neg     %rdi
        xor     $1, %ebx
1:      test    %r8, %r8
        jns     2f
        neg     %r8
        xor     $1, %ebx
2:      mov     %rdi, %rax
        mul     %r8                     # rdx:rax = |ca| * |cb|
        mov     %rax, %r8
        mov     %rdx, %r9
        jmp     finish_exact

# phc_dec_neg(ca, ea): Python's -x also rounds to the context precision.
        .globl  phc_dec_neg
phc_dec_neg:
        SAVE_REGS
        xor     %ebx, %ebx
        mov     %rdi, %r8
        xor     %r9d, %r9d
        test    %r8, %r8
        js      1f
        setnz   %bl                     # positive -> negative (0 stays 0)
        jmp     finish_exact
1:      neg     %r8                     # negative -> positive
        jmp     finish_exact

# ---------------------------------------------------------------- div

# phc_dec_div(ca, ea, cb, eb), the same steps as CPython's Decimal.__truediv__:
#   shift = digits(cb) - digits(ca) + prec + 1, exp = (ea - eb) - shift
#   q, r = divmod(|ca| * 10^shift, |cb|)      (shift < 0: divmod(|ca|, |cb| * 10^-shift))
# The scaling makes q have prec+1 or prec+2 digits, so round always drops at least one
# digit; r != 0 becomes the sticky bit (the true quotient is a little above q).
# Sizes: digits(ca) + shift = digits(cb) + prec + 1 <= 38, fits 128 bits; with shift < 0,
# digits(cb) - shift = digits(ca) - prec - 1 <= 17, fits 64 bits.
# If r == 0 the quotient is exact: strip trailing zeros while exp < ideal = ea - eb, so the
# result sits as close to the ideal exponent as it can (72000.0 / 3600 = 20.0, 1 / 4 = 0.25).
        .globl  phc_dec_div
phc_dec_div:
        SAVE_REGS
        test    %rdx, %rdx
        jz      div_zero
        xor     %ebx, %ebx
        mov     %rdx, %r12              # r12 = |cb|
        test    %rdi, %rdi
        jns     1f
        neg     %rdi
        xor     $1, %ebx
1:      test    %r12, %r12
        jns     2f
        neg     %r12
        xor     $1, %ebx
2:      mov     %rsi, %r13
        sub     %rcx, %r13              # r13 = ideal exponent ea - eb
        mov     %rdi, %r8
        xor     %r9d, %r9d
        call    digits128
        mov     %rax, %r14              # r14 = digits(ca)
        mov     %r12, %r8
        call    digits128               # rax = digits(cb)
        sub     %r14, %rax
        add     phc_precision(%rip), %rax
        inc     %rax
        mov     %rax, %r15              # r15 = shift
        mov     %r13, %rsi
        sub     %r15, %rsi              # exp = ideal - shift
        test    %r15, %r15
        js      3f
        mov     %rdi, %r8               # dividend = |ca| * 10^shift
        xor     %r9d, %r9d
        mov     %r15, %r11
        call    mulpow10
        mov     %r12, %rcx
        call    div128
        jmp     4f
3:      mov     %r12, %r8               # divisor = |cb| * 10^-shift
        xor     %r9d, %r9d
        mov     %r15, %r11
        neg     %r11
        call    mulpow10
        mov     %r8, %rcx
        mov     %rdi, %r8
        xor     %r9d, %r9d
        call    div128
4:      xor     %edi, %edi
        test    %rdx, %rdx
        setnz   %dil                    # sticky = remainder != 0
        jnz     finish
5:      cmp     %r13, %rsi              # exact: strip zeros down to the ideal exponent
        jge     finish
        mov     %r8, %r14
        mov     %r9, %r15
        mov     $10, %ecx
        call    div128
        test    %rdx, %rdx
        jnz     6f
        inc     %rsi
        jmp     5b
6:      mov     %r14, %r8               # last digit was not 0: undo that division
        mov     %r15, %r9
        jmp     finish

div_zero:
        lea     msg_dec_div_zero(%rip), %rdi
        call    runtime_error

# ---------------------------------------------------------------- compare

# phc_dec_cmp(ca, ea, cb, eb) -> eax = sign(a - b).
# Rounding never changes the sign of a nonzero value nor makes it zero, so the sign of the
# rounded difference is the sign of the exact one.
        .globl  phc_dec_cmp
phc_dec_cmp:
        sub     $8, %rsp
        call    phc_dec_sub
        add     $8, %rsp
        mov     %rax, %rcx
        xor     %eax, %eax
        test    %rcx, %rcx
        setg    %al                     # 1 if positive
        sar     $63, %rcx               # -1 if negative, else 0
        or      %ecx, %eax
        ret

# ---------------------------------------------------------------- print

# phc_print_dec(coef, exp, unit): plain notation like Python's format(Decimal, 'f').
#   exp >= 0: the digits, then exp zeros (but a zero coefficient prints just "0")
#   exp < 0, p = -exp digits after the point:
#     more than p digits: insert the point            12345, -2 -> 123.45
#     otherwise:          "0." + (p - n) zeros + digits  5, -3 -> 0.005
# then " unit" if unit is not empty, then a newline. Characters go out with putchar.
.macro PUTC ch
        mov     $\ch, %edi
        call    putchar@PLT
.endm

        .globl  phc_print_dec
phc_print_dec:
        SAVE_REGS
        sub     $32, %rsp               # digit buffer; keeps rsp 16-byte aligned
        mov     %rsi, %r12              # r12 = exp
        mov     %rdx, %r13              # r13 = unit
        mov     %rdi, %rbx              # rbx = coef
        test    %rbx, %rbx
        jns     1f
        PUTC    45                      # '-'
        neg     %rbx                    # magnitude (as unsigned)
        jmp     2f
1:      jnz     2f
        test    %r12, %r12              # 0 with exp > 0 prints as "0"
        jle     2f
        xor     %r12d, %r12d
2:      lea     32(%rsp), %r14          # write digits backwards, ending at 32(%rsp)
        mov     %rbx, %rax
        mov     $10, %ecx
3:      xor     %edx, %edx
        div     %rcx
        add     $48, %dl               # + '0'
        dec     %r14
        mov     %dl, (%r14)
        test    %rax, %rax
        jnz     3b
        lea     32(%rsp), %r15
        sub     %r14, %r15              # r14 = first digit, r15 = digit count n
        test    %r12, %r12
        js      6f
        mov     %r15, %rbx              # exp >= 0: n digits ...
        call    put_digits
4:      test    %r12, %r12              # ... then exp zeros
        jz      9f
        PUTC    48                      # '0'
        dec     %r12
        jmp     4b
6:      neg     %r12                    # r12 = p
        cmp     %r12, %r15
        jle     7f
        mov     %r15, %rbx              # n > p: n-p digits, '.', p digits
        sub     %r12, %rbx
        call    put_digits
        PUTC    46                      # '.'
        mov     %r12, %rbx
        call    put_digits
        jmp     9f
7:      PUTC    48                      # n <= p: "0." then p-n zeros then n digits
        PUTC    46                      # '.'
        sub     %r15, %r12
8:      test    %r12, %r12
        jz      10f
        PUTC    48                      # '0'
        dec     %r12
        jmp     8b
10:     mov     %r15, %rbx
        call    put_digits
9:      call    put_unit
        add     $32, %rsp
        pop     %r15
        pop     %r14
        pop     %r13
        pop     %r12
        pop     %rbx
        ret

# put_unit: printf(" %s\n", r13) if the unit r13 is not empty, else just a newline.
# Same alignment trick as put_digits.
put_unit:
        sub     $8, %rsp
        cmpb    $0, (%r13)
        je      1f
        lea     fmt_unit(%rip), %rdi
        mov     %r13, %rsi
        xor     %eax, %eax
        call    printf@PLT
        jmp     2f
1:      PUTC    10                      # newline
2:      add     $8, %rsp
        ret

# put_digits: putchar rbx characters starting at r14 (r14 advances). The extra 8 bytes keep
# rsp 16-byte aligned for putchar, since this call pushed a return address.
put_digits:
        sub     $8, %rsp
1:      test    %rbx, %rbx
        jz      2f
        movzbl  (%r14), %edi
        call    putchar@PLT
        inc     %r14
        dec     %rbx
        jmp     1b
2:      add     $8, %rsp
        ret

# ---------------------------------------------------------------- significant figures

.macro RESTORE_REGS
        pop     %r15
        pop     %r14
        pop     %r13
        pop     %r12
        pop     %rbx
.endm

# msd: rax = position of the most significant digit of the decimal at (rdi), the x in 10^x:
#   msd = digits(|coef|) - 1 + exp, and msd(0) = exp (as interp._msd / Decimal.adjusted()):
#   0.0 has its last written digit at 10^-1, so 0.0 + 1.23 must keep the tenths -> 1.2.
# Clobbers r8-r11.
msd:
        mov     (%rdi), %r8
        test    %r8, %r8
        jz      2f
        jns     1f
        neg     %r8
1:      xor     %r9d, %r9d
        call    digits128
        dec     %rax
        add     8(%rdi), %rax
        ret
2:      mov     8(%rdi), %rax
        ret

# phc_sf_add(&a, a_n, &b, b_n, &r) -> rax: significant figures of r = a +/- b (interp.sf_add).
# The last significant digit of x with n figures is lsd = msd(x) - n + 1; the result keeps the
# higher lsd of the two operands, so its count is msd(r) - max(lsd_a, lsd_b) + 1, clamped to
# [1, 99]. An exact operand (n >= 99) puts no limit and is skipped; both exact -> 99.
# The decimals are passed by address (three 16-byte slots would need 6 registers + stack args);
# five pointer/count arguments fit the System V argument registers.
        .globl  phc_sf_add
phc_sf_add:
        SAVE_REGS
        mov     %rdx, %r12              # r12 = &b, r13 = b_n, r14 = &r
        mov     %rcx, %r13
        mov     %r8, %r14
        movabs  $0x8000000000000000, %r15       # r15 = max lsd so far; INT64_MIN = none yet
        cmp     $99, %rsi
        jge     1f
        call    msd                     # lsd_a = msd(a) - a_n + 1
        sub     %rsi, %rax
        inc     %rax
        mov     %rax, %r15
1:      cmp     $99, %r13
        jge     2f
        mov     %r12, %rdi
        call    msd                     # lsd_b = msd(b) - b_n + 1
        sub     %r13, %rax
        inc     %rax
        cmp     %r15, %rax
        cmovl   %r15, %rax
        mov     %rax, %r15
2:      mov     $99, %eax
        movabs  $0x8000000000000000, %rcx
        cmp     %rcx, %r15
        je      4f                      # both exact
        mov     %r14, %rdi
        call    msd                     # count = msd(r) - lsd + 1
        sub     %r15, %rax
        inc     %rax
        mov     $1, %ecx
        cmp     %rcx, %rax
        cmovl   %rcx, %rax              # at least 1
        mov     $99, %ecx
        cmp     %rcx, %rax
        cmovg   %rcx, %rax              # at most 99
4:      RESTORE_REGS
        ret

# phc_print_dec_sf(coef, exp, n, unit): print with n significant figures, like
# interp.format_sigfigs (DESIGN.md §11).
#   - n >= 99 (exact) or a zero value: exactly like phc_print_dec (--sigfigs=off).
#   - n' = min(n, phc_precision): no digits beyond what was computed; round |coef| to n' digits
#     (round_prec: HALF_EVEN, may carry 9.96 -> 10),
#     then pad with zeros to exactly n' digits: mag *= 10^(n' - d), exp -= n' - d. Now exp is
#     the lsd and mag < 10^18 < 2^63, so the padding never leaves 64 bits (phc_precision <= 18).
#   - lsd <= 0: plain notation, phc_print_dec(+/-mag, lsd, unit)   10.2, 0.00123, 10
#   - lsd >= 1: scientific, first digit '.' other n'-1 digits 'e' msd   2.6e3, 3e3
        .globl  phc_print_dec_sf
phc_print_dec_sf:
        cmp     $99, %rdx
        jge     1f
        test    %rdi, %rdi
        jnz     2f
1:      mov     %rcx, %rdx              # exact or zero: phc_print_dec(coef, exp, unit)
        jmp     phc_print_dec
2:      SAVE_REGS
        mov     %rcx, %r13              # r13 = unit
        mov     phc_precision(%rip), %rax
        cmp     %rax, %rdx
        cmovg   %rax, %rdx
        mov     %rdx, %r12              # r12 = n'
        xor     %ebx, %ebx              # rbx = sign, r8 = |coef|
        mov     %rdi, %r8
        test    %r8, %r8
        jns     3f
        neg     %r8
        mov     $1, %ebx
3:      xor     %r9d, %r9d
        xor     %edi, %edi              # no sticky: the value is exact
        call    round_prec              # rax = magnitude (<= n' digits), rdx = exp
        mov     %rdx, %r15              # r15 = exp
        mov     %rax, %r8
        call    digits128               # r9 is 0 from round_prec
        mov     %r12, %r11
        sub     %rax, %r11              # pad by k = n' - d >= 0 zeros
        sub     %r11, %r15              # r15 = lsd
        call    mulpow10                # r8 = mag with exactly n' digits
        mov     %r8, %r14
        test    %r15, %r15
        jg      5f
        mov     %r14, %rdi              # lsd <= 0: plain notation
        test    %rbx, %rbx
        jz      4f
        neg     %rdi
4:      mov     %r15, %rsi
        mov     %r13, %rdx
        RESTORE_REGS
        jmp     phc_print_dec
5:      lea     -1(%r15,%r12), %r9      # lsd >= 1: msd = lsd + n' - 1
        lea     str_minus+1(%rip), %rsi # "" (the NUL after "-")
        test    %rbx, %rbx
        jz      6f
        lea     str_minus(%rip), %rsi
6:      cmp     $1, %r12
        jne     7f
        lea     fmt_sci1(%rip), %rdi    # printf("%s%lde%ld", sign, mag, msd)
        mov     %r14, %rdx
        mov     %r9, %rcx
        jmp     8f
7:      lea     -1(%r12), %rcx          # split mag = first * 10^(n'-1) + rest
        shl     $4, %rcx
        lea     pow10(%rip), %rax
        mov     (%rax,%rcx), %rcx
        mov     %r14, %rax
        xor     %edx, %edx
        div     %rcx
        mov     %rdx, %r8               # r8 = rest
        mov     %rax, %rdx              # rdx = first digit
        lea     -1(%r12), %rcx          # rest printed as n'-1 digits with leading zeros
        lea     fmt_sci(%rip), %rdi     # printf("%s%ld.%0*lde%ld", sign, first, n'-1, rest, msd)
8:      xor     %eax, %eax
        call    printf@PLT
        call    put_unit
        RESTORE_REGS
        ret

# ---------------------------------------------------------------- errors

# runtime_error(msg): flush stdout (so earlier output keeps its order), print msg to stderr,
# exit(1).
runtime_error:
        push    %rbx                    # also aligns rsp for the libc calls
        mov     %rdi, %rbx
        xor     %edi, %edi
        call    fflush@PLT              # fflush(NULL) flushes every stream
        mov     stderr@GOTPCREL(%rip), %rax
        mov     (%rax), %rsi
        mov     %rbx, %rdi
        call    fputs@PLT
        mov     $1, %edi
        call    exit@PLT

        .globl  phc_int_div_zero
phc_int_div_zero:
        lea     msg_int_div_zero(%rip), %rdi
        jmp     runtime_error

        .section .note.GNU-stack,"",@progbits
