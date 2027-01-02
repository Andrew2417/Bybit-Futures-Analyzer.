"""Минимальный кодировщик бинарного AndroidManifest.xml (AXML) без Android SDK.

Формат ResXMLTree описан в AOSP frameworks/base/libs/androidfw/include/androidfw/ResourceTypes.h.
Используется для сборки CMA Android APK в scripts/build_apk.py.
"""

from __future__ import annotations

import struct

RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_NAMESPACE_TYPE = 0x0100
RES_XML_END_NAMESPACE_TYPE = 0x0101
RES_XML_START_ELEMENT_TYPE = 0x0102
RES_XML_END_ELEMENT_TYPE = 0x0103
RES_XML_RESOURCE_MAP_TYPE = 0x0180

TYPE_REFERENCE = 0x01
TYPE_STRING = 0x03
TYPE_INT_DEC = 0x10
TYPE_INT_HEX = 0x11
TYPE_INT_BOOLEAN = 0x12

ANDROID_NS = "http://schemas.android.com/apk/res/android"
ANDROID_ATTRS: dict[str, int] = {
    "theme": 0x01010000, "label": 0x01010001, "icon": 0x01010002,
    "name": 0x01010003, "permission": 0x01010006, "debuggable": 0x0101000F,
    "exported": 0x01010010, "process": 0x01010011, "taskAffinity": 0x01010012,
    "launchMode": 0x0101001D, "screenOrientation": 0x0101001E,
    "configChanges": 0x0101001F, "value": 0x01010024, "resource": 0x01010025,
    "windowSoftInputMode": 0x0101022B, "allowBackup": 0x01010280,
    "versionCode": 0x0101021B, "versionName": 0x0101021C,
    "hardwareAccelerated": 0x010102D3, "supportsRtl": 0x010103AF,
    "uiOptions": 0x01010398, "usesCleartextTraffic": 0x010104EC,
    "networkSecurityConfig": 0x01010527, "roundIcon": 0x0101052C,
}


def _chunk(tag: int, header_size: int, body: bytes) -> bytes:
    # body начинается сразу после 8-байтового общего заголовка чанка
    return struct.pack("<HHI", tag, header_size, 8 + len(body)) + body


def _utf8_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    return bytes([((n >> 8) & 0x7F) | 0x80, n & 0xFF])


class StringPool:
    def __init__(self) -> None:
        self.strings: list[str] = []
        self._idx: dict[str, int] = {}

    def add(self, s: str) -> int:
        if s not in self._idx:
            self._idx[s] = len(self.strings)
            self.strings.append(s)
        return self._idx[s]

    def to_bytes(self) -> bytes:
        # Строки сначала, затем смещения (relative to stringsStart)
        blobs = [_utf8_len(len(s.encode("utf-8"))) + _utf8_len(len(s)) +
                 s.encode("utf-8") + b"\x00" for s in self.strings]
        offsets: list[int] = []
        cur = 0
        for b in blobs:
            offsets.append(cur)
            cur += len(b)
        strings_data = b"".join(blobs)
        header = struct.pack("<IIIII", len(self.strings), 0, 0x100, 28 + 4 * len(offsets), 0)
        body = b"".join(struct.pack("<I", o) for o in offsets) + strings_data
        # заголовок пула (20 байт) входит в headerSize=28 (8+20)
        return struct.pack("<HHI", RES_STRING_POOL_TYPE, 28, 28 + len(body)) + header + body


class Attr:
    def __init__(self, name: str, value, ns: str | None = ANDROID_NS,
                 data_type: int | None = None) -> None:
        self.name = name
        self.ns = ns
        self.value = value
        self.data_type = data_type

    def resource_id(self) -> int:
        return ANDROID_ATTRS.get(self.name, 0)


class Element:
    def __init__(self, name: str, attrs: list[Attr] | None = None, ns: str | None = None) -> None:
        self.name = name
        self.ns = ns
        self.attrs = attrs or []
        self.children: list[Element] = []


def _encode_element(el: Element, pool: StringPool, line: int = 1) -> bytes:
    name_idx = pool.add(el.name)
    ns_idx = pool.add(el.ns) if el.ns else -1
    attrs_bytes = bytearray()
    for a in el.attrs:
        a_ns = pool.add(a.ns) if a.ns else -1
        a_name = pool.add(a.name)
        if a.data_type == TYPE_INT_BOOLEAN or isinstance(a.value, bool):
            raw = -1
            dtype = TYPE_INT_BOOLEAN
            data = 0xFFFFFFFF if a.value else 0
        elif isinstance(a.value, int):
            raw = -1
            dtype = a.data_type or TYPE_INT_DEC
            data = a.value
        else:
            txt = str(a.value)
            raw = pool.add(txt)
            dtype = TYPE_STRING
            data = raw
        attrs_bytes += struct.pack("<III", a_ns & 0xFFFFFFFF, a_name & 0xFFFFFFFF, raw & 0xFFFFFFFF)
        attrs_bytes += struct.pack("<HBBI", 8, 0, dtype, data & 0xFFFFFFFF)
    body = struct.pack("<IIIIHHHHHH", line, 0xFFFFFFFF, ns_idx & 0xFFFFFFFF,
                       name_idx & 0xFFFFFFFF, 20, 20, len(el.attrs), 0, 0, 0) + bytes(attrs_bytes)
    out = [_chunk(RES_XML_START_ELEMENT_TYPE, 16, body)]
    for child in el.children:
        out.append(_encode_element(child, pool, line))
    out.append(_chunk(RES_XML_END_ELEMENT_TYPE, 16,
                      struct.pack("<IIII", line, 0xFFFFFFFF, ns_idx & 0xFFFFFFFF,
                                  name_idx & 0xFFFFFFFF)))
    return b"".join(out)


def encode_manifest(root: Element) -> bytes:
    """Собрать бинарный AndroidManifest.xml из дерева элементов."""
    pool = StringPool()
    # resource map covering all attribute-name indices
    attr_names = []
    def collect(el: Element) -> None:
        for a in el.attrs:
            attr_names.append(a.name)
        for c in el.children:
            collect(c)
    collect(root)
    for n in sorted(set(attr_names)):
        pool.add(n)

    prefix_idx = pool.add("android")
    uri_idx = pool.add(ANDROID_NS)
    start_ns = _chunk(RES_XML_START_NAMESPACE_TYPE, 16,
                      struct.pack("<IIII", 0, 0xFFFFFFFF, prefix_idx, uri_idx))
    end_ns = _chunk(RES_XML_END_NAMESPACE_TYPE, 16,
                    struct.pack("<IIII", 0, 0xFFFFFFFF, prefix_idx, uri_idx))
    body = start_ns + _encode_element(root, pool) + end_ns

    pool_bytes = pool.to_bytes()
    res_ids = [ANDROID_ATTRS.get(s, 0) for s in pool.strings]
    res_map = _chunk(RES_XML_RESOURCE_MAP_TYPE, 8,
                     b"".join(struct.pack("<I", r) for r in res_ids))
    xml_body = pool_bytes + res_map + body
    return _chunk(RES_XML_TYPE, 8, xml_body)


def build_cma_manifest(version_code: int = 1, version_name: str = "1.0.0") -> bytes:
    """AndroidManifest.xml для CMA Android Client (WebView + JS bridge)."""
    def A(name: str, value, ns: str | None = "android"):
        return Attr(name, value, ns=ns)

    manifest = Element("manifest", [
        A("versionCode", version_code),
        A("versionName", version_name),
        Attr("package", "com.cma.analyzer", ns=None),
    ])
    for perm in ("android.permission.INTERNET",
                 "android.permission.ACCESS_NETWORK_STATE",
                 "android.permission.WAKE_LOCK"):
        manifest.children.append(Element("uses-permission", [A("name", perm)]))
    manifest.children.append(Element("uses-sdk", [
        A("minSdkVersion", 21), A("targetSdkVersion", 30),
    ]))
    app = Element("application", [
        A("label", "CMA"),
        A("allowBackup", True),
        A("usesCleartextTraffic", True),
        A("hardwareAccelerated", True),
        A("supportsRtl", True),
    ])
    act = Element("activity", [
        A("name", ".CmaActivity"),
        A("exported", True),
        A("configChanges", "orientation|screenSize|keyboardHidden"),
        A("windowSoftInputMode", "adjustResize"),
    ])
    intent = Element("intent-filter")
    intent.children.append(Element("action", [A("name", "android.intent.action.MAIN")]))
    intent.children.append(Element("category", [A("name", "android.intent.category.LAUNCHER")]))
    act.children.append(intent)
    app.children.append(act)
    manifest.children.append(app)
    return encode_manifest(manifest)
