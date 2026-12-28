# -*- coding: utf-8 -*-
"""从 exe 里抽出图标，存成独立的 .ico（构建后一次性使用）。

为什么需要它：桌面快捷方式的 `IconLocation` 若直接写
`...\\Emu-Script-v2.0.x-portable.exe,0`，每出一版都得跟着改；旧 exe 一旦被清掉，
图标就退化成空白。抽成与版本无关的 `emu.ico` 之后，快捷方式永远指同一个文件。

用法：
    py -3.10 -X utf8 package/extract_icon.py <exe> <out.ico>

实现：直接解析 PE 的 `.rsrc`，取 RT_GROUP_ICON（组内引用各 RT_ICON），
按 ICO 容器格式重新拼装 —— 这样能拿到 exe 里**所有**尺寸，而不是
`ExtractAssociatedIcon` 那种只给 32x32 的降级版。
"""
import struct
import sys

RT_ICON = 3
RT_GROUP_ICON = 14


def _rva_to_off(sections, rva):
    for va, vsize, raw_ptr, raw_size in sections:
        if va <= rva < va + max(vsize, raw_size):
            return raw_ptr + (rva - va)
    raise ValueError("RVA 0x%x 不在任何节内" % rva)


def _parse_sections(buf, pe_off):
    nsec = struct.unpack_from("<H", buf, pe_off + 6)[0]
    opt_size = struct.unpack_from("<H", buf, pe_off + 20)[0]
    sec_off = pe_off + 24 + opt_size
    out = []
    for i in range(nsec):
        o = sec_off + i * 40
        vsize, va, raw_size, raw_ptr = struct.unpack_from("<IIII", buf, o + 8)
        out.append((va, vsize, raw_ptr, raw_size))
    return out, sec_off


def _walk_resource_tree(buf, res_off, sections):
    """返回 {type_id: {name_id: (data_rva, size)}}。"""
    entries = {}

    def walk(dir_off, level, path):
        o = res_off + dir_off
        n_named, n_id = struct.unpack_from("<HH", buf, o + 12)
        for i in range(n_named + n_id):
            e = o + 16 + i * 8
            name, off = struct.unpack_from("<II", buf, e)
            is_dir = bool(off & 0x80000000)
            child = off & 0x7FFFFFFF
            # 顶层只关心 id 型资源（名字型我们不需要）
            ident = name if not (name & 0x80000000) else ("n", name)
            if is_dir:
                walk(child, level + 1, path + [ident])
            else:
                d = res_off + child
                data_rva, data_size = struct.unpack_from("<II", buf, d)
                key = path[0] if path else None
                entries.setdefault(key, {})[path[1] if len(path) > 1 else 0] = (
                    data_rva, data_size)

    walk(0, 0, [])
    return entries


def extract(exe_path, out_path):
    buf = open(exe_path, "rb").read()
    pe_off = struct.unpack_from("<I", buf, 0x3C)[0]
    assert buf[pe_off:pe_off + 4] == b"PE\0\0", "不是 PE 文件"
    sections, _ = _parse_sections(buf, pe_off)
    # 资源目录 RVA 在可选头 DataDirectory[2]
    opt_off = pe_off + 24
    magic = struct.unpack_from("<H", buf, opt_off)[0]
    dd_off = opt_off + (112 if magic == 0x20B else 96)
    res_rva = struct.unpack_from("<I", buf, dd_off + 2 * 8)[0]
    res_off = _rva_to_off(sections, res_rva)

    res = _walk_resource_tree(buf, res_off, sections)
    groups = res.get(RT_GROUP_ICON) or {}
    icons = res.get(RT_ICON) or {}
    if not groups:
        raise RuntimeError("exe 里没有 RT_GROUP_ICON")

    # 取第一个图标组
    grp_rva, grp_size = groups[sorted(groups)[0]]
    g = _rva_to_off(sections, grp_rva)
    reserved, typ, count = struct.unpack_from("<HHH", buf, g)
    assert reserved == 0 and typ == 1
    members = []
    for i in range(count):
        o = g + 6 + i * 14
        (w, h, colors, rsv, planes, bpp, size, icon_id) = struct.unpack_from(
            "<BBBBHHIH", buf, o)
        members.append((w, h, colors, rsv, planes, bpp, size, icon_id))

    blobs = []
    for m in members:
        icon_id = m[7]
        if icon_id not in icons:
            raise RuntimeError("组里引用的 RT_ICON %d 不存在" % icon_id)
        rva, size = icons[icon_id]
        off = _rva_to_off(sections, rva)
        blobs.append(buf[off:off + size])

    # 拼 ICO 容器
    hdr = struct.pack("<HHH", 0, 1, len(members))
    dir_sz = 6 + 16 * len(members)
    offset = dir_sz
    dirs = b""
    for m, blob in zip(members, blobs):
        w, h, colors, rsv, planes, bpp, size, _ = m
        dirs += struct.pack("<BBBBHHII", w, h, colors, rsv, planes, bpp,
                            len(blob), offset)
        offset += len(blob)
    with open(out_path, "wb") as f:
        f.write(hdr + dirs + b"".join(blobs))
    return [(m[0] or 256, m[1] or 256, len(b))
            for m, b in zip(members, blobs)]


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    sizes = extract(sys.argv[1], sys.argv[2])
    print("抽出 %d 个尺寸 → %s" % (len(sizes), sys.argv[2]))
    for w, h, n in sizes:
        print("  %dx%d  %d bytes" % (w, h, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
