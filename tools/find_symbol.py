import os
import re
import ast
import logging
from pathlib import Path
from typing import List, Dict, Optional
from services.safeguards import Safeguards

logger = logging.getLogger("mcp_gemini")
safeguards = Safeguards()

# Language → file extensions mapping
LANGUAGE_EXTENSIONS = {
    "python": {".py"},
    "javascript": {".js", ".jsx", ".mjs"},
    "typescript": {".ts", ".tsx"},
    "java": {".java"},
    "go": {".go"},
    "rust": {".rs"},
    "c": {".c", ".h"},
    "cpp": {".cpp", ".hpp", ".cc", ".hh"},
    "ruby": {".rb"},
    "php": {".php"},
}

# Regex patterns for symbol definitions across languages
SYMBOL_PATTERNS = [
    # Python: class, def, async def, variable assignment
    (r'^\s*class\s+{symbol}\s*[\(:]', "class"),
    (r'^\s*(?:async\s+)?def\s+{symbol}\s*\(', "function"),
    (r'^{symbol}\s*=', "variable"),
    # JS/TS: function, class, const/let/var, arrow, export
    (r'^\s*(?:export\s+)?(?:default\s+)?class\s+{symbol}\s*', "class"),
    (r'^\s*(?:export\s+)?(?:async\s+)?function\s+{symbol}\s*\(', "function"),
    (r'^\s*(?:export\s+)?(?:const|let|var)\s+{symbol}\s*[=:]', "variable"),
    (r'^\s*(?:export\s+)?(?:const|let|var)\s+{symbol}\s*=\s*(?:async\s+)?\(?\s*(?:\w|\))\s*=>', "function"),
    # Go: func, type, var
    (r'^\s*func\s+(?:\(\w+\s+\*?\w+\)\s+)?{symbol}\s*\(', "function"),
    (r'^\s*type\s+{symbol}\s+', "type"),
    # Rust: fn, struct, enum, trait, impl
    (r'^\s*(?:pub\s+)?fn\s+{symbol}\s*[<(]', "function"),
    (r'^\s*(?:pub\s+)?struct\s+{symbol}\s*', "struct"),
    (r'^\s*(?:pub\s+)?enum\s+{symbol}\s*', "enum"),
    (r'^\s*(?:pub\s+)?trait\s+{symbol}\s*', "trait"),
    # Java: class, interface, method patterns
    (r'^\s*(?:public|private|protected)?\s*(?:static\s+)?class\s+{symbol}\s*', "class"),
    (r'^\s*(?:public|private|protected)?\s*(?:static\s+)?interface\s+{symbol}\s*', "interface"),
]


async def find_symbol(
    symbol: str,
    file_pattern: Optional[str] = None,
    symbol_type: Optional[str] = None
) -> str:
    """
    Find where a symbol (function, class, variable, type) is defined in the repo.
    Returns file path, line number, and symbol type for each match.
    """
    base_path = safeguards.get_safe_base_path()
    results = []

    # Build compiled regex patterns for this symbol
    compiled_patterns = []
    escaped = re.escape(symbol)
    for pattern_template, sym_type in SYMBOL_PATTERNS:
        if symbol_type and sym_type != symbol_type:
            continue
        pattern = pattern_template.replace("{symbol}", escaped)
        try:
            compiled_patterns.append((re.compile(pattern), sym_type))
        except re.error:
            continue

    for root, dirs, files in os.walk(base_path):
        dirs[:] = [d for d in dirs if safeguards.is_safe_path(os.path.join(root, d))]

        for fname in files:
            file_path = os.path.join(root, fname)
            if not safeguards.is_safe_path(file_path):
                continue

            rel_path = os.path.relpath(file_path, base_path)

            if file_pattern and not re.search(file_pattern, rel_path):
                continue

            # Only scan files with known code extensions
            ext = Path(fname).suffix.lower()
            known_exts = set()
            for exts in LANGUAGE_EXTENSIONS.values():
                known_exts.update(exts)
            if ext not in known_exts:
                continue

            try:
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    all_lines = f.readlines()

                for line_num, line in enumerate(all_lines, 1):
                    for regex, sym_type in compiled_patterns:
                        if regex.search(line):
                            # Get up to 3 lines of context after the definition
                            idx = line_num - 1
                            end = min(idx + 4, len(all_lines))
                            context = "".join(all_lines[idx:end]).rstrip()

                            results.append({
                                "file": rel_path,
                                "line": line_num,
                                "type": sym_type,
                                "text": line.strip()[:120],
                                "context": context,
                            })
                            break  # One match per line is enough
            except Exception:
                continue

            if len(results) >= 50:
                break

    if not results:
        return f"No definitions found for symbol `{symbol}`."

    # Format output
    output_lines = [f"**Found {len(results)} definition(s) for `{symbol}`:**\n"]
    for r in results:
        output_lines.append(f"**{r['file']}** line {r['line']} ({r['type']}):\n```\n{r['context']}\n```\n")

    return "\n".join(output_lines)
