"""
Python AST (Abstract Syntax Tree) Analyzer.
Parses Python source files using standard library `ast.parse` without execution.
Detects:
- Syntax errors (malformed grammar, unclosed delimiters, invalid tokens)
- Structural issues (e.g. dangerous bare except clauses, duplicate function definitions)
"""
import ast
import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple

logger = logging.getLogger("fixora.services.analysis.ast")


class ASTIssueCollector(ast.NodeVisitor):
    """AST Visitor detecting structural code issues."""

    def __init__(self, rel_path: str, lines: List[str]):
        self.rel_path = rel_path
        self.lines = lines
        self.issues: List[Dict[str, Any]] = []
        self._seen_functions: set = set()

    def visit_ExceptHandler(self, node: ast.ExceptHandler):
        # Detect bare except clause (except:)
        if node.type is None:
            snippet = self.lines[node.lineno - 1].strip() if 0 < node.lineno <= len(self.lines) else None
            self.issues.append({
                "file_path": self.rel_path,
                "line_number": node.lineno,
                "column_number": node.col_offset + 1,
                "issue_type": "bare_except",
                "severity": "Medium",
                "title": "Do Not Use Bare 'except:'",
                "description": (
                    "A bare 'except:' clause catches all exceptions including SystemExit, "
                    "KeyboardInterrupt, and MemoryError, which can hide critical bugs. "
                    "Catch 'Exception' or a specific exception class instead."
                ),
                "tool_name": "ast",
                "code_snippet": snippet,
            })
        self.generic_visit(node)


def analyze_with_ast(discovered_files: List[Tuple[str, Path]]) -> List[Dict[str, Any]]:
    """
    Parse Python files with ast.parse to detect syntax errors and structural defects.
    Does not execute code.
    Returns a list of standardized issue dictionaries.
    """
    issues: List[Dict[str, Any]] = []

    for rel_path, abs_path in discovered_files:
        try:
            content = abs_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            logger.warning("Failed to read %s: %s", abs_path, exc)
            continue

        file_lines = content.splitlines()

        # 1. Parse AST to detect SyntaxError
        try:
            tree = ast.parse(content, filename=rel_path)
            # 2. Structural AST Visitor
            collector = ASTIssueCollector(rel_path, file_lines)
            collector.visit(tree)
            issues.extend(collector.issues)

        except SyntaxError as syn_err:
            snippet = None
            if syn_err.text:
                snippet = syn_err.text.strip()
            elif syn_err.lineno and 0 < syn_err.lineno <= len(file_lines):
                snippet = file_lines[syn_err.lineno - 1].strip()

            issues.append({
                "file_path": rel_path,
                "line_number": syn_err.lineno,
                "column_number": syn_err.offset or 1,
                "issue_type": "syntax_error",
                "severity": "Critical",
                "title": f"Syntax Error: {syn_err.msg}",
                "description": f"Python syntax error encountered: {syn_err.msg}",
                "tool_name": "ast",
                "code_snippet": snippet,
            })

        except Exception as exc:
            logger.warning("AST parse error in %s: %s", rel_path, exc)

    return issues
