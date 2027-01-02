#!/usr/bin/env python3
"""Статическая проверка сгенерированного smali: регистры, типы аргументов, ссылки.

Мини-верификатор для hand-written smali CMA-клиента: проверяет, что
1) локальные регистры не пересекаются с регистрами параметров;
2) каждый invoke-* получает аргументы совместимых типов (в частности объект
   действия/сервиса не передаётся туда, где ожидается int, и наоборот);
3) все ссылки на собственные методы/поля существуют в наборе исходников.

Запуск: python scripts/check_smali.py [каталог]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REG_RE = re.compile(r"\b([vp])(\d+)\b")
METHOD_RE = re.compile(r"^\.method\s+(?P<sig>.+)$")
REGISTERS_RE = re.compile(r"^\s*\.(registers|locals)\s+(\d+)")
REF_RE = re.compile(r"(?P<cls>L[^;]+;)->(?P<name>[^\s(]+)(?P<desc>\([^)]*\)\S+)")
FIELD_RE = re.compile(r"(?P<cls>L[^;]+;)->(?P<name>[^:]+):(?P<type>\S+)")


def parse_params(desc: str) -> list[str]:
    body = desc[1:desc.index(")")]
    out, i = [], 0
    while i < len(body):
        start = i
        while body[i] == "[":
            i += 1
        if body[i] == "L":
            i = body.index(";", i) + 1
        else:
            i += 1
        out.append(body[start:i])
    return out


class Method:
    def __init__(self, name: str, desc: str, static: bool, nreg: int, body: list[str], path: Path, line: int):
        self.name, self.desc, self.static = name, desc, static
        self.nreg, self.body, self.path, self.line = nreg, body, path, line


def parse_fields(path: Path) -> tuple[set[tuple[str, str, str]], dict[str, str]]:
    cls = "Lcom/cma/analyzer/" + path.stem + ";"
    out: set[tuple[str, str, str]] = set()
    supers: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        sm = re.match(r"^\.super (L\S+;)$", stripped)
        if sm:
            supers[cls] = sm.group(1)
            continue
        m = re.match(r"^\.field\s+(?:\S+\s+)*?(\S+):(\S+)\s*$", stripped)
        if m:
            out.add((cls, m.group(1), m.group(2)))
    return out, supers


def parse_file(path: Path) -> list[Method]:
    methods: list[Method] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        m = METHOD_RE.match(lines[i].strip())
        if not m:
            i += 1
            continue
        sig = m.group("sig").strip()
        start_line = i + 1
        i += 1
        nreg = None
        body: list[str] = []
        while i < len(lines) and lines[i].strip() != ".end method":
            rm = REGISTERS_RE.match(lines[i])
            if rm:
                nreg = int(rm.group(2))
            body.append(lines[i])
            i += 1
        i += 1
        name_m = re.search(r"([^\s]+)(\(.*\)\S+)$", sig)
        if not name_m or nreg is None:
            continue
        methods.append(Method(name_m.group(1), name_m.group(2), " static " in f" {sig} ", nreg, body, path, start_line))
    return methods


def reg_index(token: str, method: Method) -> int | None:
    kind, num = token[0], int(token[1:])
    if kind == "v":
        return num
    nparams = len(parse_params(method.desc)) + (0 if method.static else 1)
    return method.nreg - nparams + num


def short(t: str | None) -> str:
    if not t:
        return "?"
    return t


def is_ref(t: str) -> bool:
    return t.startswith("L") or t.startswith("[")


class Framework:
    """Минимальный разбор .class из android-33.jar: методы класса и его предков."""

    def __init__(self, jar: Path | None):
        self.blobs: dict[str, bytes] = {}
        self.cache: dict[str, tuple[set[tuple[str, str]], str]] = {}
        if jar and jar.exists():
            import zipfile
            with zipfile.ZipFile(jar) as z:
                for name in z.namelist():
                    if name.endswith(".class"):
                        self.blobs[name[:-6]] = z.read(name)

    def _parse(self, name: str):
        blob = self.blobs.get(name)
        if blob is None:
            return None
        import struct
        count = struct.unpack_from(">H", blob, 8)[0]
        utf8: dict[int, str] = {}
        classes: dict[int, int] = {}
        pos = 10
        idx = 1
        while idx < count:
            tag = blob[pos]
            pos += 1
            if tag == 1:
                length = struct.unpack_from(">H", blob, pos)[0]
                pos += 2
                utf8[idx] = blob[pos:pos + length].decode("utf-8", "replace")
                pos += length
            elif tag in (7, 8, 16, 19, 20):
                if tag == 7:
                    classes[idx] = struct.unpack_from(">H", blob, pos)[0]
                pos += 2
            elif tag in (15,):
                pos += 3
            elif tag in (3, 4, 9, 10, 11, 12, 17, 18):
                pos += 4
            elif tag in (5, 6):
                pos += 8
                idx += 1
            else:
                return None
            idx += 1
        pos += 2  # access_flags
        this_class, super_class = struct.unpack_from(">HH", blob, pos)
        pos += 4
        this_name = utf8.get(classes.get(this_class, -1), "")
        super_name = utf8.get(classes.get(super_class, -1), "") if super_class else ""
        interfaces = struct.unpack_from(">H", blob, pos)[0]
        pos += 2 + 2 * interfaces
        for _ in range(2):  # fields, затем методы
            n = struct.unpack_from(">H", blob, pos)[0]
            pos += 2
            members: list[tuple[int, int]] = []
            for _ in range(n):
                _, name_i, desc_i, attrs = struct.unpack_from(">HHHH", blob, pos)
                pos += 8
                for _ in range(attrs):
                    _, size = struct.unpack_from(">HI", blob, pos)
                    pos += 6 + size
                members.append((name_i, desc_i))
            if self._stage == "fields":
                self._stage = "methods"
                self._members = members
            else:
                self._methods = members
        methods = {(utf8.get(n, ""), utf8.get(d, "")) for n, d in self._methods}
        return this_name, super_name, methods

    def has_method(self, dex_cls: str, name: str, desc: str) -> bool | None:
        """None — проверить нельзя (нет jar), True/False — результат поиска по иерархии."""
        if not self.blobs:
            return None
        current = dex_cls[1:-1] if dex_cls.startswith("L") and dex_cls.endswith(";") else dex_cls
        seen: set[str] = set()
        while current and current not in seen:
            seen.add(current)
            if current in self.cache:
                methods, current = self.cache[current]
                if (name, desc) in methods:
                    return True
                continue
            if current not in self.blobs:
                return None
            self._stage = "fields"
            self._members: list[tuple[int, int]] = []
            self._methods: list[tuple[int, int]] = []
            parsed = self._parse(current)
            if not parsed:
                return None
            this_name, super_name, methods = parsed
            self.cache[this_name] = (methods, super_name)
            if (name, desc) in methods:
                return True
            current = super_name
        return False


class Checker:
    def __init__(self, methods: list[Method], fields: set[tuple[str, str, str]], framework: Framework | None = None,
                 supers: dict[str, str] | None = None):
        self.methods = methods
        self.defined = {(m.path.stem.replace("$", "$"), m.name, m.desc) for m in methods}
        self.fields = fields
        self.framework = framework or Framework(None)
        self.supers = supers or {}
        self.problems: list[str] = []

    def note(self, method: Method, idx: int, msg: str) -> None:
        self.problems.append(f"{method.path.name}:{method.line + idx}: {method.name}{method.desc}: {msg}")

    def run(self) -> list[str]:
        for m in self.methods:
            self.check_registers(m)
            self.check_flow(m)
            self.check_refs(m)
        return self.problems

    def check_refs(self, m: Method) -> None:
        """Ссылки на собственные методы и поля должны существовать."""
        own = "Lcom/cma/analyzer/"
        for idx, raw in enumerate(m.body):
            line = raw.strip()
            for match in REF_RE.finditer(line):
                cls, name, desc = match.group("cls"), match.group("name"), match.group("desc")
                if not cls.startswith(own) or cls.count("$") > 1:
                    continue
                stem = cls[len(own):-1]
                if (stem, name, desc) in self.defined:
                    continue
                parent = self.supers.get(cls, "Landroid/app/Activity;")
                inherited = self.framework.has_method(parent, name, desc)
                if inherited is False:
                    self.note(m, idx, f"ссылка на несуществующий метод {stem}->{name}{desc}")
            for match in FIELD_RE.finditer(line):
                cls, name, ftype = match.group("cls"), match.group("name"), match.group("type")
                if not cls.startswith(own) or cls.count("$") > 1:
                    continue
                if (cls, name, ftype) not in self.fields and line.startswith(("iget", "iput", "sget", "sput")):
                    self.note(m, idx, f"ссылка на несуществующее поле {cls}->{name}:{ftype}")

    def check_registers(self, m: Method) -> None:
        nparams = len(parse_params(m.desc)) + (0 if m.static else 1)
        p0 = m.nreg - nparams
        for idx, line in enumerate(m.body):
            for kind, num in REG_RE.findall(line):
                reg = reg_index(kind + num, m)
                if reg is not None and reg < 0:
                    self.note(m, idx, f"регистр вне .registers: {kind}{num}")
            if p0 <= 0:
                continue
            # локальные v-регистры не должны заходить в область параметров
            for vm in re.finditer(r"\bv(\d+)\b", line):
                if int(vm.group(1)) >= p0:
                    self.note(m, idx, f"v{vm.group(1)} пересекается с параметрами (p0=v{p0})")
                    break

    def check_flow(self, m: Method) -> None:
        p0 = m.nreg - (len(parse_params(m.desc)) + (0 if m.static else 1))
        types: dict[int, str] = {}
        for i in range(m.nreg):
            types[i] = "?"
        offset = 0 if m.static else 1
        if not m.static:
            types[p0] = "Lcom/cma/analyzer/" + m.path.stem + ";"
        for n, ptype in enumerate(parse_params(m.desc)):
            types[p0 + offset + n] = ptype
        last_invoke: tuple[str, str] | None = None  # (ret_type, note)
        for idx, raw in enumerate(m.body):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith(":"):
                continue
            op, _, rest = line.partition(" ")
            if op.startswith("const-string") or op == "const-class":
                reg = self.target(rest, m)
                if reg is not None:
                    types[reg] = "Ljava/lang/String;" if op.startswith("const-string") else "Ljava/lang/Class;"
                continue
            if op.startswith("const/") or op in ("const", "const-wide", "const-wide/16", "const-wide/32", "const-wide/high16") or op == "const/4":
                reg = self.target(rest, m)
                if reg is not None:
                    literal = rest.split(", ")[-1].strip()
                    zero = literal in {"0x0", "0", "0.0", "0x0L"}
                    if op.startswith("const-wide"):
                        types[reg] = "J"
                    else:
                        types[reg] = "Z" if zero else "I"
                continue
            mi = re.match(r"(new-instance) [vp](\d+), (\S+)", line)
            if mi:
                reg = reg_index("v" + mi.group(2), m)
                types[reg] = mi.group(3)
                continue
            if op in ("iget-object", "sget-object"):
                mm = re.match(r"[vp](\d+), .*?(L[^;]+;)->(\S+):(\S+)$", rest)
                if mm:
                    reg = reg_index("v" + mm.group(1), m)
                    ftype = mm.group(4)
                    types[reg] = ftype
                    self.check_field(ftype, idx, m)
                continue
            if op in ("iget", "iget-boolean", "iget-byte", "iget-char", "iget-short", "iget-wide", "sget", "sget-boolean"):
                mm = re.match(r"[vp](\d+),", rest)
                if mm:
                    reg = reg_index("v" + mm.group(1), m)
                    types[reg] = "J" if op.endswith("wide") else "I"
                continue
            if op in ("move-object", "move-object/from16"):
                src, dst = self.two_regs(rest, m)
                if src is not None and dst is not None:
                    types[dst] = types.get(src, "?")
                continue
            if op in ("move", "move/from16", "move-wide", "move-wide/from16"):
                src, dst = self.two_regs(rest, m)
                if src is not None and dst is not None:
                    types[dst] = types.get(src, "?")
                continue
            if op == "move-result-object":
                reg = self.target(rest, m)
                if reg is not None:
                    types[reg] = last_invoke[0] if last_invoke else "?"
                continue
            if op == "move-result":
                reg = self.target(rest, m)
                if reg is not None:
                    types[reg] = last_invoke[0] if last_invoke else "?"
                continue
            if op == "move-exception":
                reg = self.target(rest, m)
                if reg is not None:
                    types[reg] = "Ljava/lang/Throwable;"
                continue
            if op == "check-cast":
                mm = re.match(r"[vp](\d+), (\S+)", rest)
                if mm:
                    reg = reg_index("v" + mm.group(1), m)
                    types[reg] = mm.group(2)
                continue
            if op.startswith("invoke-"):
                self.check_invoke(op, rest, m, idx, types)
                mr = REF_RE.search(rest)
                last_invoke = (mr.group("desc").split(")")[1], mr.group("name")) if mr else ("?", "")
                continue
            if op in ("return-object", "return"):
                mm = re.match(r"[vp](\d+)", rest)
                if mm:
                    reg = reg_index("v" + mm.group(1), m)
                    self.check_return(op, types.get(reg, "?"), m, idx)
                continue
            if op.startswith("iput"):
                mm = re.match(r"[vp](\d+), ", rest)
                if mm:
                    pass

    def check_field(self, ftype: str, idx: int, m: Method) -> None:
        if not is_ref(ftype):
            pass

    def target(self, rest: str, m: Method) -> int | None:
        mm = re.match(r"([vp]\d+)", rest)
        return reg_index(mm.group(1), m) if mm else None

    def two_regs(self, rest: str, m: Method) -> tuple[int | None, int | None]:
        mm = re.match(r"([vp]\d+), ([vp]\d+)", rest)
        if not mm:
            return None, None
        return reg_index(mm.group(1), m), reg_index(mm.group(2), m)

    def check_return(self, op: str, rtype: str, m: Method, idx: int) -> None:
        declared = m.desc.split(")")[1]
        if op == "return-object" and not is_ref(declared):
            self.note(m, idx, f"return-object в методе с типом {declared}")
        if op == "return" and is_ref(declared):
            self.note(m, idx, f"return в методе с типом {declared}")
        if op == "return-object" and declared == "Ljava/lang/String;" and is_ref(rtype) and rtype != declared:
            self.note(m, idx, f"return-object {short(rtype)} в метод {declared} (нужен String)")
        if op == "return-object" and is_ref(declared) and is_ref(rtype) and rtype != declared:
            own = "Lcom/cma/analyzer/"
            if rtype.startswith(own) and rtype != declared:
                self.note(m, idx, f"return-object {short(rtype)} вместо {declared}")
        if op == "return" and not is_ref(declared) and is_ref(rtype):
            self.note(m, idx, f"return объектного регистра {short(rtype)} в метод {declared}")

    def check_invoke(self, op: str, rest: str, m: Method, idx: int, types: dict[int, str]) -> None:
        mr = REF_RE.search(rest)
        if not mr:
            return
        args_m = re.search(r"\{([^}]*)\}", rest)
        if not args_m:
            return
        raw_args = [a.strip() for a in args_m.group(1).split(",") if a.strip()]
        params = parse_params(mr.group("desc"))
        is_static = op == "invoke-static" or op == "invoke-direct" and mr.group("name") == "<init>" and False
        is_static = op == "invoke-static"
        if op in ("invoke-static", "invoke-static/range"):
            expected = params
        else:
            expected = [mr.group("cls")] + params
        slots = sum(2 if want.startswith(("J", "D")) else 1 for want in expected)
        if len(raw_args) != slots:
            self.note(m, idx, f"{op} {mr.group('name')}: {len(raw_args)} аргументов вместо {slots}")
            return
        expanded: list[tuple[str, str]] = []
        pos = 0
        for want in expected:
            width = 2 if want.startswith(("J", "D")) else 1
            expanded.append((raw_args[pos], want))
            pos += width
        for tok, want in expanded:
            mm = re.match(r"([vp]\d+)", tok)
            if not mm:
                continue
            have = types.get(reg_index(mm.group(1), m), "?")
            if want.startswith(("I", "Z", "B", "S", "C")) and is_ref(have):
                self.note(m, idx, f"{mr.group('name')}: параметр {want}, а регистр {tok} = {short(have)}")
            elif want.startswith(("L", "[")) and not is_ref(have) and have not in ("?", "Z"):
                self.note(m, idx, f"{mr.group('name')}: параметр {want}, а регистр {tok} = {short(have)}")
            elif is_ref(want) and is_ref(have) and want.startswith("Lcom/cma/analyzer/") and have.startswith("Lcom/cma/analyzer/") and want != have:
                self.note(m, idx, f"{mr.group('name')}: параметр {want}, а регистр {tok} = {have}")


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "scripts/android")
    jar = Path(".build_apk/android-33.jar")
    methods: list[Method] = []
    fields: set[tuple[str, str, str]] = set()
    supers: dict[str, str] = {}
    for path in sorted(Path(root).glob("*.smali")):
        methods.extend(parse_file(path))
        file_fields, file_supers = parse_fields(path)
        fields |= file_fields
        supers.update(file_supers)
    problems = Checker(methods, fields, Framework(jar), supers).run()
    print(f"методов: {len(methods)}")
    if problems:
        print(f"найдено проблем: {len(problems)}")
        for p in problems:
            print("  " + p)
        return 1
    print("проблем не найдено")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
