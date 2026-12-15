"""生成 Tauri 占位图标（纯标准库）：草方块像素图 PNG/ICO/ICNS。

二进制图标不进 snapshot 推送，CI 构建前运行本脚本生成到 src-tauri/icons/。
正式图标：npx @tauri-apps/cli icon <1024.png> 重生成后替换本脚本产物。
"""
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src-tauri" / "icons"


def pixel(x: int, y: int, n: int) -> tuple[int, int, int, int]:
    """草方块：上 1/4 草绿（带噪点），下泥土棕（带斑点），圆角透明。"""
    r = n * 0.18
    cx = min(x, n - 1 - x)
    cy = min(y, n - 1 - y)
    if cx < r and cy < r and (r - cx) ** 2 + (r - cy) ** 2 > r * r:
        return (0, 0, 0, 0)
    noise = ((x * 73856093) ^ (y * 19349663)) % 23
    if y < n * 0.28 + (noise % 5) * n / 128:
        base = (86, 160, 64) if noise % 3 else (64, 128, 48)
    else:
        base = (134, 96, 67) if noise % 4 else (104, 72, 48)
    return (*base, 255)


def png(n: int) -> bytes:
    raw = b"".join(
        b"\x00" + b"".join(bytes(pixel(x, y, n)) for x in range(n))
        for y in range(n))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def ico(pngs: dict[int, bytes]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in sorted(pngs.items()):
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0,
                               1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return header + entries + blobs


def icns(pngs: dict[int, bytes]) -> bytes:
    types = {16: b"icp4", 32: b"icp5", 64: b"icp6", 128: b"ic07",
             256: b"ic08", 512: b"ic09", 1024: b"ic10"}
    body = b"".join(types[s] + struct.pack(">I", len(d) + 8) + d
                    for s, d in sorted(pngs.items()) if s in types)
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    sizes = {s: png(s) for s in (16, 32, 64, 128, 256, 512)}
    (OUT / "32x32.png").write_bytes(sizes[32])
    (OUT / "128x128.png").write_bytes(sizes[128])
    (OUT / "128x128@2x.png").write_bytes(sizes[256])
    (OUT / "icon.png").write_bytes(sizes[512])
    (OUT / "icon.ico").write_bytes(
        ico({s: sizes[s] for s in (16, 32, 64, 128, 256)}))
    (OUT / "icon.icns").write_bytes(icns(sizes))
    print(f"icons written to {OUT}")


if __name__ == "__main__":
    main()
