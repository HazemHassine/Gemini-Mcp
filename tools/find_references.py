import os
import re
import logging
from pathlib import Path
from typing import Optional, List, Dict
from services.safeguards import Safeguards

logger = logging.getLogger("mcp_gemini")
safeguards = Safeguards()

# Extensions to scan for references
CODE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs",
    ".java", ".go", ".rs", ".c", ".h", ".cpp", ".hpp",
    ".rb", ".php", ".swift", ".kt", ".scala",
    ".css", ".scss", ".html", ".vue", ".svelte",
    ".json", ".yaml", ".yml", ".toml",
}


async def find_references(
    symbol: str,
    file_pattern: Optional[str] = None,
    include_definitions: bool = False
) -> str:
    """
    Find all usages/references of a symbol across the repository.
    By default excludes definition lines (import/class/def) to focus on usage sites.
    """
    base_path = safeguards.get_safe_base_path()
    results: List[Dict] = []
    files_scanned = 0

    # Patterns that indicate a *definition* (not a usage)
    definition_patterns = [
        re.compile(rf'^\s*(?:async\s+)?(?:def|function)\s+{re.escape(symbol)}\s*\('),
        re.compile(rf'^\s*(?:export\s+)?(?:default\s+)?class\s+{re.escape(symbol)}\s*'),
        re.compile(rf'^\s*(?:export\s+)?(?:const|let|var)\s+{re.escape(symbol)}\s*='),
        re.compile(rf'^\s*type\s+{re.escape(symbol)}\s+'),
        re.compile(rf'^\s*(?:pub\s+)?(?:fn|struct|enum|trait)\s+{re.escape(symbol)}\s*'),
        re.compile(rf'^\s*(?:public|private|protected)?\s*(?:static\s+)?(?:class|interface)\s+{re.escape(symbol)}'),
    ]

    # A word-boundary pattern to match actual references (not substrings)
    usage_pattern = re.compile(rf'(?<![a-zA-Z0-9_]){re.escape(symbol)}(?![a-zA-Z0-9_])')

    for root, dirs, files in os.walk(base_path):
        dirs[:] = [d for d in dirs if safeguards.is_safe_path(os.path.join(root, d))]

        for fname in files:
            file_path = os.path.join(root, fname)
            if not safeguards.is_safe_path(file_path):
                continue

            ext = Path(fname).suffix.lower()
            if ext not in CODE_EXTENSIONS:
                continue

            rel_path = os.path.relpath(file_path, base_path)

            if file_pattern and not re.search(file_pattern, rel_path):
                continue

            try:
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    all_lines = f.readlines()

                for line_num, line in enumerate(all_lines, 1):
                    if not usage_pattern.search(line):
                        continue

                    # Skip definitions unless explicitly requested
                    if not include_definitions:
                        is_def = any(p.search(line) for p in definition_patterns)
                        if is_def:
                            continue

                    idx = line_num - 1
                    context_before = all_lines[idx - 1].rstrip() if idx > 0 else None
                    context_after = all_lines[idx + 1].rstrip() if idx + 1 < len(all_lines) else None

                    results.append({
                        "file": rel_path,
                        "line": line_num,
                        "text": line.strip()[:120],
                        "context_before": context_before,
                        "context_after": context_after,
                    })

                files_scanned += 1
            except Exception:
                continue

            if len(results) >= 100:
                break

    if not results:
        return f"No references found for `{symbol}` (scanned {files_scanned} files)."

    # Group by file for readable output
    grouped: Dict[str, List] = {}
    for r in results:
        grouped.setdefault(r["file"], []).append(r)

    output_lines = [f"**Found {len(results)} reference(s) to `{symbol}` across {len(grouped)} file(s):**\n"]

    for file_path, refs in sorted(grouped.items()):
        output_lines.append(f"**{file_path}**")
        for ref in refs:
            if ref.get("context_before") is not None:
                output_lines.append(f"  {ref['line']-1}  {ref['context_before'][:120]}")
            output_lines.append(f"  {ref['line']}> `{ref['text']}`")
            if ref.get("context_after") is not None:
                output_lines.append(f"  {ref['line']+1}  {ref['context_after'][:120]}")
            output_lines.append("")

    return "\n".join(output_lines)
