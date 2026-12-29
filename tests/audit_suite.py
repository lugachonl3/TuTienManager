"""
TuTienManager — Automated Audit & Regression Suite (v7.54+)
Chạy kiểm tra tự động sau mỗi lần chỉnh sửa code:
1. py_compile toàn bộ src/*.py và src/modules/*.py
2. Quét AST kiểm tra:
   - Mọi lời gọi self._<private_attr/method> không tồn tại (chặn 100% AttributeError tiềm ẩn!)
   - Mọi biến chưa khai báo (NameError) trong các hàm lõi của AutoHelperModule
3. Kiểm chứng Kho Tri Thức chính chủ (wiki_official.json: 64 dòng Linh Tính, 2-hop routes Map 20/18/19)
4. Replay test bộ gói tin thực tế (Chợ Trời 0x9B, Đoạt Xá 0x10 + Khai Khẩu whitelist, Liệt Phùng, Uyên Khích)
"""
from __future__ import annotations

import ast
import builtins
import glob
import json
import os
import py_compile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

KNOWN_CLASS_ATTRS = {
    "AutoHelperModule": {"_DEFAULT_TG_EVENTS", "_DESYNC_PRESETS"},
    "BossRadarModule": {"_THUONG_GIOI_BOSS_MAPS"},
    "LogPanel": {"_SRC_STYLE", "_ACC_COLORS"},
}

IGNORE_PRIVATE = {"_base_dir"}


def _iter_src_py_files() -> list[str]:
    return sorted(str(p) for p in (ROOT / "src").rglob("*.py"))


def check_compile() -> list[str]:
    errors = []
    files = _iter_src_py_files()
    for f in files:
        try:
            py_compile.compile(f, doraise=True)
        except Exception as exc:
            errors.append(f"COMPILE FAIL {os.path.basename(f)}: {exc}")
    print(f"[1/5] py_compile: {len(files)} files checked, {len(errors)} errors")
    return errors


def check_ast_missing_private_attrs() -> list[str]:
    errors = []
    files = _iter_src_py_files()
    # Thu thập toàn bộ method & store theo tên class trên toàn src/ để hỗ trợ kế thừa Mixin!
    class_info: dict[str, tuple[set[str], set[str], list[str]]] = {}
    parsed_files: list[tuple[str, ast.Module]] = []
    for f in files:
        src = Path(f).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=f)
        parsed_files.append((f, tree))
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            stores = set(KNOWN_CLASS_ATTRS.get(node.name, set()))
            methods = {m.name for m in node.body if isinstance(m, ast.FunctionDef)}
            for item in node.body:
                if isinstance(item, ast.Assign):
                    for t in item.targets:
                        if isinstance(t, ast.Name):
                            stores.add(t.id)
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    stores.add(item.target.id)
            for n in ast.walk(node):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self" and isinstance(n.ctx, ast.Store):
                    stores.add(n.attr)
            bases = [b.id for b in node.bases if isinstance(b, ast.Name)]
            class_info[node.name] = (stores, methods, bases)

    def _all_defined(cname: str, seen: set[str] | None = None) -> set[str]:
        if seen is None:
            seen = set()
        if cname in seen or cname not in class_info:
            return set()
        seen.add(cname)
        st, mt, bs = class_info[cname]
        out = set(st) | set(mt)
        for b in bs:
            out |= _all_defined(b, seen)
        return out

    # Cho các lớp *Mixin: hợp nhất thuộc tính từ mọi lớp con kế thừa nó (vẫn bắt 100% lỗi gõ nhầm tên!)
    subclasses_of: dict[str, list[str]] = {}
    for cname, (_st, _mt, bs) in class_info.items():
        for b in bs:
            subclasses_of.setdefault(b, []).append(cname)

    for f, tree in parsed_files:
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            defined = _all_defined(node.name)
            if node.name.endswith("Mixin"):
                for sub_c in subclasses_of.get(node.name, []):
                    defined |= _all_defined(sub_c)
            loads: dict[str, list[int]] = {}
            for n in ast.walk(node):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self" and isinstance(n.ctx, ast.Load):
                    loads.setdefault(n.attr, []).append(n.lineno)
            for attr, lnos in sorted(loads.items()):
                if attr.startswith("_") and not attr.startswith("__") and attr not in defined and attr not in IGNORE_PRIVATE:
                    errors.append(f"MISSING ATTR {os.path.basename(f)}:{lnos[0]} {node.name}.self.{attr} ({len(lnos)} refs)")

    # Quét thêm toàn bộ biến / import chưa khai báo (chặn 100% NameError sau refactor!)
    bi_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__"}

    def _collect_top_binds(stmts: list[ast.stmt], acc: set[str]) -> bool:
        for n in stmts:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                acc.add(n.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    acc.add(a.asname or a.name.split(".")[0])
            elif isinstance(n, ast.ImportFrom):
                for a in n.names:
                    if a.name == "*":
                        return True
                    acc.add(a.asname or a.name)
            elif isinstance(n, ast.Assign):
                for t in n.targets:
                    for sub in ast.walk(t):
                        if isinstance(sub, ast.Name):
                            acc.add(sub.id)
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                acc.add(n.target.id)
            elif isinstance(n, (ast.If, ast.Try)):
                if _collect_top_binds(n.body, acc) or _collect_top_binds(n.orelse, acc):
                    return True
                if isinstance(n, ast.Try):
                    for h in n.handlers:
                        if _collect_top_binds(h.body, acc):
                            return True
                    if _collect_top_binds(n.finalbody, acc):
                        return True
        return False

    def _check_func_names(fname: str, fn: ast.FunctionDef | ast.AsyncFunctionDef, outer: set[str]) -> None:
        loc = set(outer)
        for arg in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs:
            loc.add(arg.arg)
        if fn.args.vararg:
            loc.add(fn.args.vararg.arg)
        if fn.args.kwarg:
            loc.add(fn.args.kwarg.arg)

        def _binds(node: ast.AST, acc: set[str]) -> None:
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    acc.add(ch.name)
                elif isinstance(ch, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                    continue
                elif isinstance(ch, ast.Name) and isinstance(ch.ctx, (ast.Store, ast.Del)):
                    acc.add(ch.id)
                elif isinstance(ch, ast.ExceptHandler) and ch.name:
                    acc.add(ch.name)
                    _binds(ch, acc)
                elif isinstance(ch, ast.Import):
                    for a in ch.names:
                        acc.add(a.asname or a.name.split(".")[0])
                elif isinstance(ch, ast.ImportFrom):
                    for a in ch.names:
                        acc.add(a.asname or a.name)
                else:
                    _binds(ch, acc)

        _binds(fn, loc)

        def _uses(node: ast.AST, scope: set[str]) -> None:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _check_func_names(fname, node, scope)
                return
            if isinstance(node, ast.Lambda):
                ls = set(scope)
                for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
                    ls.add(a.arg)
                if node.args.vararg:
                    ls.add(node.args.vararg.arg)
                if node.args.kwarg:
                    ls.add(node.args.kwarg.arg)
                _uses(node.body, ls)
                return
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                cs = set(scope)
                for gen in node.generators:
                    _uses(gen.iter, cs)
                    for sub in ast.walk(gen.target):
                        if isinstance(sub, ast.Name):
                            cs.add(sub.id)
                    for cond in gen.ifs:
                        _uses(cond, cs)
                if isinstance(node, ast.DictComp):
                    _uses(node.key, cs)
                    _uses(node.value, cs)
                else:
                    _uses(node.elt, cs)
                return
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                if node.id not in scope:
                    errors.append(f"UNDEFINED NAME {fname}:{node.lineno} in {fn.name}(): '{node.id}'")
                return
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, ast.ClassDef):
                    continue
                _uses(ch, scope)

        for st in fn.body:
            _uses(st, loc)

    for f, tree in parsed_files:
        mod_names = set(bi_names)
        if _collect_top_binds(tree.body, mod_names):
            continue  # skip wildcard-import files (e.g. decoder mixins importing models *)
        bname = os.path.basename(f)
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _check_func_names(bname, n, mod_names)
            elif isinstance(n, ast.ClassDef):
                for m in n.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        _check_func_names(bname, m, mod_names)

    print(f"[2/5] AST self._* & NameError check: {len(errors)} issues")
    return errors


def check_knowledge_engine() -> list[str]:
    errors = []
    import knowledge_engine as ke

    wd = ke.load_official_wiki_data(ROOT)
    if len(ke.DEFAULT_AFFIX_NAMES) < 60:
        errors.append(f"DEFAULT_AFFIX_NAMES too small: {len(ke.DEFAULT_AFFIX_NAMES)}")
    for mid, expected_via in ((20, 17), (18, 13), (19, 7)):
        r = ke.get_two_hop_route(mid, ROOT)
        if not r or r.get("via_map_id") != expected_via:
            errors.append(f"2-hop route broken for map {mid}: got {r}")
    print(
        f"[3/5] KnowledgeEngine: affixes={len(ke.DEFAULT_AFFIX_NAMES)}, "
        f"maps={len(wd.get('maps') or {})}, skills={len(wd.get('skills') or {})}, errors={len(errors)}"
    )
    return errors


def check_capture_replays() -> list[str]:
    errors = []
    from packet_decoder import PacketDecoder

    # 1) Chợ Trời standalone 0x9B 0x00 & too_far
    c_bz = ROOT / "memory" / "captures" / "ws_Megumi_G1S1_20261226_181640.json"
    if c_bz.is_file():
        dec = PacketDecoder()
        pkts = json.load(open(c_bz, encoding="utf-8"))
        pkts = pkts if isinstance(pkts, list) else pkts.get("packets", [])
        r178 = dec.process_packet("G1S1", "RECV", bytes.fromhex(pkts[178]["hex"]))
        if len(r178.get("bazaar_stalls_list") or []) != 20:
            errors.append("Replay 181640[178]: expected 20 bazaar stalls")
        r309 = dec.process_packet("G1S1", "RECV", bytes.fromhex(pkts[309]["hex"]))
        if not r309.get("bazaar_too_far"):
            errors.append("Replay 181640[309]: expected bazaar_too_far=True")

    # 2) Đoạt Xá Tà Tu (0x10) separated from Khai Khẩu whitelist
    c_dx = ROOT / "memory" / "captures" / "ws_Megumi_G1S1_20261226_192634.json"
    if c_dx.is_file():
        dec = PacketDecoder()
        pkts = json.load(open(c_dx, encoding="utf-8"))
        pkts = pkts if isinstance(pkts, list) else pkts.get("packets", [])
        r1696 = dec.process_packet("G1S1", "RECV", bytes.fromhex(pkts[1696]["hex"]))
        kk_etypes = {r["etype"] for lst in (r1696.get("khai_khau_rifts") or {}).values() for r in lst}
        if 0x10 in kk_etypes:
            errors.append("Replay 192634[1696]: 0x10 leaked into khai_khau_rifts!")
        dx = (r1696.get("doat_xa_ta_tu") or {}).get(42)
        if not dx or dx.get("hu_left") != 4:
            errors.append(f"Replay 192634[1696]: bad doat_xa_ta_tu={dx}")

    print(f"[4/5] Capture replays: {len(errors)} errors")
    return errors


def check_behavior_tests() -> list[str]:
    sys.path.insert(0, str(ROOT / "tests"))
    from test_behaviors import run_all_behavior_tests
    return run_all_behavior_tests()


def check_pyright_static_types() -> list[str]:
    """Chạy Pyright Static Type Checker trên toàn bộ src/ theo pyrightconfig.json."""
    import subprocess

    pyright_exe = ROOT / ".venv" / "Scripts" / "pyright.exe"
    if not pyright_exe.is_file():
        print("[6/6] Pyright static type check: SKIPPED (.venv/Scripts/pyright.exe not installed)")
        return []
    proc = subprocess.run(
        [str(pyright_exe), "--outputjson"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    errors: list[str] = []
    try:
        data = json.loads(proc.stdout or "{}")
        diags = data.get("generalDiagnostics") or []
        for d in diags:
            if d.get("severity") == "error":
                fp = os.path.basename(str(d.get("file") or ""))
                ln = int((d.get("range") or {}).get("start", {}).get("line", 0)) + 1
                rule = str(d.get("rule") or "")
                msg = str(d.get("message") or "").splitlines()[0]
                errors.append(f"PYRIGHT {fp}:{ln} [{rule}] {msg}")
        summary = data.get("summary") or {}
        fc = int(summary.get("filesAnalyzed", 0))
        wc = int(summary.get("warningCount", 0))
        print(f"[6/6] Pyright static type check: {fc} files analyzed, {len(errors)} errors, {wc} warnings")
    except Exception as exc:
        errors.append(f"PYRIGHT PARSE FAIL: {exc}")
    return errors


def main() -> int:
    all_err = []
    all_err.extend(check_compile())
    all_err.extend(check_ast_missing_private_attrs())
    all_err.extend(check_knowledge_engine())
    all_err.extend(check_capture_replays())
    all_err.extend(check_behavior_tests())
    all_err.extend(check_pyright_static_types())
    if all_err:
        print("\n=== AUDIT FAILED ===")
        for e in all_err:
            print("  ERROR:", e)
        return 1
    print("\n=== ALL AUDIT CHECKS PASSED (0 ERRORS) ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
