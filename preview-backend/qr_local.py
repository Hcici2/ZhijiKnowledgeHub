"""Pure-Python local ISO/IEC 18004 QR Code encoder (Byte mode, EC Level M, Versions 1-10).
Generates QR SVG strictly offline with zero third-party network calls.
"""
import re

# (version, size, ec_per_block, groups: list of (num_blocks, data_codewords_per_block), align_coords)
_VERSIONS = [
    (1, 21, 10, [(1, 16)], []),
    (2, 25, 16, [(1, 28)], [6, 18]),
    (3, 29, 26, [(1, 44)], [6, 22]),
    (4, 33, 18, [(2, 32)], [6, 26]),
    (5, 37, 24, [(2, 43)], [6, 30]),
    (6, 41, 16, [(4, 27)], [6, 34]),
    (7, 45, 18, [(4, 31)], [6, 22, 38]),
    (8, 49, 22, [(2, 38), (2, 39)], [6, 24, 42]),
    (9, 53, 22, [(3, 36), (2, 37)], [6, 26, 46]),
    (10, 57, 26, [(4, 43), (1, 44)], [6, 28, 50]),
]

# Format info bits for EC Level M (00) and masks 0..7 (BCH(15,5) XOR 0x5412)
_FORMAT_M = [0x5412, 0x5125, 0x5E7C, 0x5B4B, 0x45F9, 0x40CE, 0x4F97, 0x4AA0]
_VERSION_BITS = {7: 0x07C94, 8: 0x085BC, 9: 0x09A99, 10: 0x0A4D3}

_EXP = [0] * 512
_LOG = [0] * 256
_v = 1
for _i in range(255):
    _EXP[_i] = _v
    _LOG[_v] = _i
    _v <<= 1
    if _v & 0x100:
        _v ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        factor = _EXP[i]
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, factor)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    buf = list(data) + [0] * degree
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return buf[len(data):]


def _pick_version(payload: bytes):
    n = len(payload)
    for spec in _VERSIONS:
        ver, _, _, groups, _ = spec
        total_data = sum(cnt * dc for cnt, dc in groups)
        header_bits = 4 + (8 if ver < 10 else 16)
        if header_bits + n * 8 <= total_data * 8:
            return spec, total_data
    raise ValueError("配对数据过长，无法编码为本地二维码")


def _build_codewords(payload: bytes, ver: int, ec_len: int, groups: list[tuple[int, int]], total_data: int) -> list[int]:
    bits: list[int] = []

    def push(val: int, width: int):
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(payload), 8 if ver < 10 else 16)
    for b in payload:
        push(b, 8)
    cap_bits = total_data * 8
    push(0, min(4, cap_bits - len(bits)))
    while len(bits) % 8 != 0:
        bits.append(0)
    data = []
    for i in range(0, len(bits), 8):
        byte = 0
        for j in range(8):
            byte = (byte << 1) | bits[i + j]
        data.append(byte)
    pad = (0xEC, 0x11)
    idx = 0
    while len(data) < total_data:
        data.append(pad[idx & 1])
        idx += 1

    blocks_data: list[list[int]] = []
    blocks_ec: list[list[int]] = []
    pos = 0
    for count, dc in groups:
        for _ in range(count):
            blk = data[pos:pos + dc]
            pos += dc
            blocks_data.append(blk)
            blocks_ec.append(_rs_remainder(blk, ec_len))

    result: list[int] = []
    max_dc = max(len(b) for b in blocks_data)
    for i in range(max_dc):
        for blk in blocks_data:
            if i < len(blk):
                result.append(blk[i])
    for i in range(ec_len):
        for ec in blocks_ec:
            result.append(ec[i])
    return result


def _place_functions(size: int, ver: int, align: list[int]):
    grid = [[False] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def set_fn(r: int, c: int, val: bool):
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            func[r][c] = True

    def finder(top: int, left: int):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_fn(r, c, in_outer and (on_border or in_center))

    finder(0, 0)
    finder(0, size - 7)
    finder(size - 7, 0)

    for i in range(8, size - 8):
        set_fn(6, i, i % 2 == 0)
        set_fn(i, 6, i % 2 == 0)

    for r in align:
        for c in align:
            if (r == align[0] and c == align[0]) or (r == align[0] and c == align[-1]) or (r == align[-1] and c == align[0]):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    set_fn(r + dr, c + dc, max(abs(dr), abs(dc)) != 1)

    # Reserve format info areas and dark module
    for i in range(9):
        if i != 6:
            set_fn(8, i, False)
            set_fn(i, 8, False)
    for i in range(8):
        set_fn(8, size - 1 - i, False)
        set_fn(size - 1 - i, 8, False)
    set_fn(size - 8, 8, True)

    # Version info for V7..V10
    if ver in _VERSION_BITS:
        vbits = _VERSION_BITS[ver]
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            a, b = size - 11 + (i % 3), i // 3
            set_fn(a, b, bit)
            set_fn(b, a, bit)
    return grid, func


def _apply_format(grid: list[list[bool]], size: int, mask: int):
    bits = _FORMAT_M[mask]
    # Bit 14 (MSB) -> 0 (LSB)
    for i in range(6):
        grid[8][i] = bool((bits >> (14 - i)) & 1)
    grid[8][7] = bool((bits >> 8) & 1)
    grid[8][8] = bool((bits >> 7) & 1)
    grid[7][8] = bool((bits >> 6) & 1)
    for i in range(6):
        grid[5 - i][8] = bool((bits >> (5 - i)) & 1)
    for i in range(8):
        grid[8][size - 1 - i] = bool((bits >> i) & 1)
    for i in range(7):
        grid[size - 1 - i][8] = bool((bits >> (14 - i)) & 1)


def _mask_bit(mask: int, r: int, c: int) -> bool:
    if mask == 0: return (r + c) % 2 == 0
    if mask == 1: return r % 2 == 0
    if mask == 2: return c % 3 == 0
    if mask == 3: return (r + c) % 3 == 0
    if mask == 4: return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5: return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6: return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty(grid: list[list[bool]]) -> int:
    size = len(grid)
    score = 0
    for r in range(size):
        run_c = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run_c += 1
            else:
                if run_c >= 5: score += run_c - 2
                run_c = 1
        if run_c >= 5: score += run_c - 2
    for c in range(size):
        run_r = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run_r += 1
            else:
                if run_r >= 5: score += run_r - 2
                run_r = 1
        if run_r >= 5: score += run_r - 2
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    dark = sum(1 for row in grid for cell in row if cell)
    pct = abs(dark * 100 // (size * size) - 50)
    score += (pct // 5) * 10
    return score


def encode_matrix(text: str) -> list[list[bool]]:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("配对数据不能为空")
    payload = text.encode("utf-8")
    (ver, size, ec_len, groups, align), total_data = _pick_version(payload)
    codewords = _build_codewords(payload, ver, ec_len, groups, total_data)
    base, func = _place_functions(size, ver, align)

    # Place data bits in upward/downward 2-column zigzag
    bit_idx = 0
    total_bits = len(codewords) * 8
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[r][c]:
                    bit = bool((codewords[bit_idx >> 3] >> (7 - (bit_idx & 7))) & 1) if bit_idx < total_bits else False
                    base[r][c] = bit
                    bit_idx += 1
        col -= 2
        upward = not upward

    best_grid = None
    best_score = None
    for mask in range(8):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not func[r][c] and _mask_bit(mask, r, c):
                    cand[r][c] = not cand[r][c]
        _apply_format(cand, size, mask)
        sc = _penalty(cand)
        if best_score is None or sc < best_score:
            best_score = sc
            best_grid = cand
    return best_grid


def render_svg(text: str, module_size: int = 5, border: int = 4, dark: str = "#252a28", light: str = "#ffffff") -> str:
    if type(module_size) is not int or module_size < 1 or type(border) is not int or border < 0:
        raise ValueError("二维码尺寸或留白无效")
    if not all(isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c) for c in (dark, light)):
        raise ValueError("二维码颜色必须为六位十六进制色值")
    matrix = encode_matrix(text)
    n = len(matrix)
    dim = (n + border * 2) * module_size
    rects = []
    for r, row in enumerate(matrix):
        y = (r + border) * module_size
        c = 0
        while c < n:
            if row[c]:
                start = c
                while c < n and row[c]:
                    c += 1
                rects.append(f'<rect x="{(start + border) * module_size}" y="{y}" width="{(c - start) * module_size}" height="{module_size}"/>')
            else:
                c += 1
    body = "".join(rects)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" width="{dim}" height="{dim}" '
        f'role="img" aria-label="局域网配对二维码" shape-rendering="crispEdges">'
        f'<rect width="100%" height="100%" fill="{light}"/>'
        f'<g fill="{dark}">{body}</g></svg>'
    )
