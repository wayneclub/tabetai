"""Tell a picture of a menu or a notice from a photo of food or a room, without an image library.

Reads the blocks of a small JPEG as they are stored: the brightness of each 8 x 8 block and how much detail it has.
Paper is bright, nearly the same all over, and full of fine strokes. Measured on 2026-12-30 with 160 px copies:
all 9 menus and notices among 38 pictures of Kaohsiung restaurants, and 1 wrong of 65 photos of platforms. A dark menu,
or one that is mostly pictures of dishes, passes as a photo.
"""
from statistics import median

_BRIGHT, _DETAIL = 160, 200


def is_printed(data: bytes) -> bool:
    """Whether most of the picture is paper with writing on it. False for anything that cannot be read."""
    try:
        blocks = _brightness_blocks(data)
    except (IndexError, KeyError, ValueError, ZeroDivisionError):
        return False
    if not blocks:
        return False
    page, count = median(light for light, _ in blocks), len(blocks)
    if page < _BRIGHT:
        return False
    even = sum(abs(light - page) < 28 for light, _ in blocks) / count
    busy = sum(detail > 250 for _, detail in blocks) / count
    written = sum(abs(light - page) < 40 and detail > _DETAIL for light, detail in blocks) / count
    return even >= .55 and busy >= .45 and written >= .34 or even >= .75 and written >= .2


def _brightness_blocks(data):
    """[(mean brightness, detail)] of a baseline JPEG, in the order of the file."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    scales, codes, parts, at = {}, {}, {}, 2
    while True:
        marker, size = data[at + 1], int.from_bytes(data[at + 2:at + 4], "big")
        body = data[at + 4:at + 2 + size]
        at += 2 + size
        if marker == 0xDB:
            for n in range(0, len(body), 65):
                if body[n] > 15:
                    raise ValueError("16-bit scales")
                scales[body[n]] = body[n + 1:n + 65]
        elif marker == 0xC4:
            _read_codes(body, codes)
        elif marker == 0xC0:
            height, width = int.from_bytes(body[1:3], "big"), int.from_bytes(body[3:5], "big")
            for n in range(6, 6 + 3 * body[5], 3):
                parts[body[n]] = {"across": body[n + 1] >> 4, "down": body[n + 1] & 15, "scale": body[n + 2], "last": 0}
        elif marker in (0xC1, 0xC2, 0xC3, 0xDD):
            raise ValueError("not a plain baseline JPEG")
        elif marker == 0xDA:
            for n in range(1, 1 + 2 * body[0], 2):
                parts[body[n]].update(first=codes[body[n + 1] >> 4], rest=codes[16 | body[n + 1] & 15])
            break
    if not parts or width * height > 640 * 640:
        raise ValueError("no picture, or one too large to read here")
    raw = data[at:].replace(b"\xff\x00", b"\xff")
    bits, place = bin(int.from_bytes(b"\x01" + raw, "big"))[3:], 0

    def code(table):
        nonlocal place
        for length in range(1, 17):
            value = table.get(bits[place:place + length])
            if value is not None:
                place += length
                return value
        raise ValueError("unknown code")

    def number(length):
        nonlocal place
        if not length:
            return 0
        text = bits[place:place + length]
        place += length
        value = int(text, 2)
        return value if text[0] == "1" else value - (1 << length) + 1

    blocks, bright = [], next(iter(parts))
    across, down = (8 * max(part[way] for part in parts.values()) for way in ("across", "down"))
    for _ in range(-(-width // across) * -(-height // down)):
        for name, part in parts.items():
            scale = scales[part["scale"]]
            for _ in range(part["across"] * part["down"]):
                part["last"] += number(code(part["first"]))
                step, detail = 1, 0
                while step < 64:
                    run = code(part["rest"])
                    if not run & 15:
                        if run != 0xF0:
                            break  # the rest of the block is flat
                        step += 16
                        continue
                    step += run >> 4
                    detail += abs(number(run & 15)) * scale[step]
                    step += 1
                if name == bright:
                    blocks.append((part["last"] * scale[0] / 8 + 128, detail))
    return blocks


def _read_codes(body, codes):
    at = 0
    while at < len(body):
        name, counts, table, code = body[at], body[at + 1:at + 17], {}, 0
        at += 17
        for length, count in enumerate(counts, 1):
            for _ in range(count):
                table[f"{code:0{length}b}"] = body[at]
                at += 1
                code += 1
            code <<= 1
        codes[name] = table
