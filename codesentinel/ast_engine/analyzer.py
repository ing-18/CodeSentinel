"""AST symbol indexer, cross-file call-graph slicer, git diff mapper, and static security analyzer."""

from __future__ import annotations

import ast
import re
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Set, Tuple


@dataclass
class SymbolNode:
    name: str
    qualname: str
    file_path: str
    start_line: int
    end_line: int
    signature: str
    source: str
    calls: List[str] = field(default_factory=list)


@dataclass
class DiagnosticIssue:
    file_path: str
    line: int
    rule_id: str
    severity: str
    message: str


_DIFF_FILE_RE = re.compile(r"^\+\+\+\s+b/(.+)$")
_DIFF_HUNK_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s+@@")


def parse_unified_diff(diff_text: str) -> Dict[str, List[Tuple[int, int]]]:
    """Parse unified git diff into `{file_path: [(start_line, end_line), ...]}`."""
    touched: Dict[str, List[Tuple[int, int]]] = {}
    current_file: Optional[str] = None

    for line in diff_text.splitlines():
        m_file = _DIFF_FILE_RE.match(line)
        if m_file:
            current_file = m_file.group(1).strip()
            touched.setdefault(current_file, [])
            continue

        m_hunk = _DIFF_HUNK_RE.match(line)
        if m_hunk and current_file:
            start = int(m_hunk.group(1))
            count = int(m_hunk.group(2)) if m_hunk.group(2) is not None else 1
            end = start + max(count - 1, 0)
            touched[current_file].append((start, end))

    return touched


class ASTWorkspaceIndex:
    """Indexes repository source files into an AST symbol table and bidirectional call graph."""

    def __init__(self) -> None:
        self.files: Dict[str, str] = {}
        self.symbols_by_name: Dict[str, List[SymbolNode]] = {}
        self.symbols_by_file: Dict[str, List[SymbolNode]] = {}
        self.reverse_callers: Dict[str, List[SymbolNode]] = {}

    def index_files(self, file_map: Dict[str, str]) -> int:
        self.files = dict(file_map)
        self.symbols_by_name.clear()
        self.symbols_by_file.clear()
        self.reverse_callers.clear()

        all_nodes: List[SymbolNode] = []
        for path, source in self.files.items():
            if not path.endswith(".py"):
                continue
            nodes = self._parse_python_file(path, source)
            self.symbols_by_file[path] = nodes
            for node in nodes:
                self.symbols_by_name.setdefault(node.name, []).append(node)
                all_nodes.append(node)

        for node in all_nodes:
            for callee in node.calls:
                self.reverse_callers.setdefault(callee, []).append(node)

        return len(all_nodes)

    def _parse_python_file(self, file_path: str, source: str) -> List[SymbolNode]:
        try:
            tree = ast.parse(source, filename=file_path)
        except SyntaxError:
            return []

        lines = source.splitlines()
        nodes: List[SymbolNode] = []

        def extract_fn(fn_node: ast.AST, class_prefix: str = "") -> None:
            if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return
            name = fn_node.name
            qualname = f"{class_prefix}.{name}" if class_prefix else name
            start = fn_node.lineno
            end = getattr(fn_node, "end_lineno", start) or start
            arg_names = [a.arg for a in fn_node.args.args]
            sig = f"def {qualname}({', '.join(arg_names)})"
            snippet = "\n".join(lines[max(0, start - 1) : end])

            calls: Set[str] = set()
            for sub in ast.walk(fn_node):
                if isinstance(sub, ast.Call):
                    if isinstance(sub.func, ast.Name):
                        calls.add(sub.func.id)
                    elif isinstance(sub.func, ast.Attribute):
                        calls.add(sub.func.attr)

            nodes.append(
                SymbolNode(
                    name=name,
                    qualname=qualname,
                    file_path=file_path,
                    start_line=start,
                    end_line=end,
                    signature=sig,
                    source=snippet,
                    calls=sorted(calls),
                )
            )

        for top in tree.body:
            if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
                extract_fn(top)
            elif isinstance(top, ast.ClassDef):
                for item in top.body:
                    extract_fn(item, class_prefix=top.name)

        return nodes

    def find_definitions(self, symbol_name: str) -> List[dict]:
        return [asdict(n) for n in self.symbols_by_name.get(symbol_name, [])]

    def trace_callers(self, symbol_name: str) -> List[dict]:
        return [asdict(n) for n in self.reverse_callers.get(symbol_name, [])]

    def symbols_touched_by_diff(self, diff_text: str) -> List[SymbolNode]:
        hunks = parse_unified_diff(diff_text)
        affected: List[SymbolNode] = []
        seen: Set[Tuple[str, str]] = set()

        for fpath, ranges in hunks.items():
            for sym in self.symbols_by_file.get(fpath, []):
                for h_start, h_end in ranges:
                    if not (sym.end_line < h_start or sym.start_line > h_end):
                        key = (sym.file_path, sym.qualname)
                        if key not in seen:
                            seen.add(key)
                            affected.append(sym)
        return affected

    def scan_diagnostics(self, file_path: Optional[str] = None) -> List[DiagnosticIssue]:
        targets = {file_path: self.files[file_path]} if file_path and file_path in self.files else self.files
        issues: List[DiagnosticIssue] = []

        for path, src in targets.items():
            if not path.endswith(".py"):
                continue
            try:
                tree = ast.parse(src, filename=path)
            except SyntaxError as exc:
                issues.append(
                    DiagnosticIssue(path, exc.lineno or 1, "CS001_SYNTAX", "CRITICAL", f"SyntaxError: {exc.msg}")
                )
                continue

            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
                        issues.append(
                            DiagnosticIssue(
                                path,
                                node.lineno,
                                "CS101_DANGEROUS_EVAL",
                                "HIGH",
                                f"Unsafe dynamic code execution via `{node.func.id}()`",
                            )
                        )
                    if (
                        isinstance(node.func, ast.Attribute)
                        and node.func.attr in {"run", "Popen", "call"}
                        and any(kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True for kw in node.keywords)
                    ):
                        issues.append(
                            DiagnosticIssue(
                                path,
                                node.lineno,
                                "CS102_SHELL_INJECTION",
                                "HIGH",
                                "Subprocess invoked with `shell=True` enables command injection",
                            )
                        )
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for default in node.args.defaults:
                        if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                            issues.append(
                                DiagnosticIssue(
                                    path,
                                    node.lineno,
                                    "CS201_MUTABLE_DEFAULT",
                                    "MEDIUM",
                                    f"Function `{node.name}` uses mutable default argument",
                                )
                            )
                elif isinstance(node, ast.ExceptHandler) and node.type is None:
                    issues.append(
                        DiagnosticIssue(
                            path,
                            node.lineno,
                            "CS202_BARE_EXCEPT",
                            "LOW",
                            "Bare `except:` catches SystemExit/KeyboardInterrupt and masks root bugs",
                        )
                    )

        return issues
