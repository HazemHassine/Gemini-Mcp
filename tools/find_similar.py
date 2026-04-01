import os
import re
import logging
from pathlib import Path
from typing import Optional, List, Dict
from collections import defaultdict
from services.safeguards import Safeguards
from services.gemini_runner import GeminiRunner

logger = logging.getLogger("mcp_gemini")
safeguards = Safeguards()

# Extensions to consider for similarity analysis
CODE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs",
    ".java", ".go", ".rs", ".c", ".cpp", ".h", ".hpp",
    ".rb", ".php", ".swift", ".kt", ".scala",
    ".vue", ".svelte",
}


async def find_similar_implementation(
    description: Optional[str] = None,
    symbol: Optional[str] = None,
    max_results: int = 10
) -> str:
    """
    Find files/code in the repo that are similar to a description or to an existing symbol.
    
    Two modes:
      1. description: Uses keyword extraction + structural matching to find relevant files.
      2. symbol: Finds the symbol's definition, then searches for structurally similar code.
    
    At least one of description or symbol must be provided.
    """
    if not description and not symbol:
        return "Error: Provide either a `description` or a `symbol` to search for."

    base_path = safeguards.get_safe_base_path()

    if symbol:
        return await _find_similar_to_symbol(symbol, base_path, max_results)
    else:
        return await _find_similar_to_description(description, base_path, max_results)


async def _find_similar_to_description(description: str, base_path: Path, max_results: int) -> str:
    """
    Find files relevant to a natural language description.
    Uses keyword extraction and multi-signal scoring.
    """
    # Extract keywords from description
    keywords = _extract_keywords(description)
    if not keywords:
        return "Could not extract meaningful keywords from the description."

    # Score each file by keyword relevance
    file_scores: Dict[str, Dict] = {}

    for root, dirs, files in os.walk(base_path):
        dirs[:] = [d for d in dirs if safeguards.is_safe_path(os.path.join(root, d))]

        for fname in files:
            file_path = os.path.join(root, fname)
            ext = Path(fname).suffix.lower()

            if ext not in CODE_EXTENSIONS:
                continue
            if not safeguards.is_safe_path(file_path):
                continue

            rel_path = os.path.relpath(file_path, base_path)
            score = 0.0
            matched_keywords = set()

            # Signal 1: Filename/path matching
            path_lower = rel_path.lower()
            for kw in keywords:
                if kw in path_lower:
                    score += 3.0
                    matched_keywords.add(kw)

            # Signal 2: Content keyword matching (sample first 200 lines)
            try:
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    content = ""
                    for i, line in enumerate(f):
                        if i >= 200:
                            break
                        content += line
                    content_lower = content.lower()

                    for kw in keywords:
                        count = content_lower.count(kw)
                        if count > 0:
                            score += min(count * 0.5, 5.0)  # Cap per keyword
                            matched_keywords.add(kw)

                    # Signal 3: Structural hints (class/component definitions)
                    if any(p in content_lower for p in ['class ', 'component', 'def ', 'function ']):
                        for kw in keywords:
                            # Check if keyword is in a definition line
                            if re.search(rf'(?:class|def|function|const|export)\s+\w*{re.escape(kw)}\w*', content_lower):
                                score += 4.0
                                matched_keywords.add(kw)

            except Exception:
                continue

            if score > 0:
                file_scores[rel_path] = {
                    "score": score,
                    "keywords": matched_keywords,
                }

    if not file_scores:
        return f"No files found matching description: \"{description}\"\nKeywords searched: {', '.join(keywords)}"

    # Sort by score, descending
    ranked = sorted(file_scores.items(), key=lambda x: x[1]["score"], reverse=True)[:max_results]

    output = [f"**Files matching \"{description}\"** (keywords: {', '.join(keywords)}):\n"]
    for rel_path, info in ranked:
        kws = ", ".join(sorted(info["keywords"]))
        output.append(f"- `{rel_path}` (score: {info['score']:.1f}, matched: {kws})")

    return "\n".join(output)


async def _find_similar_to_symbol(symbol: str, base_path: Path, max_results: int) -> str:
    """
    Find the definition of a symbol, extract its structural signature,
    then search for other code with similar structure.
    """
    # First, find the symbol definition
    definition = _find_definition(symbol, base_path)

    if not definition:
        return f"Could not find definition for `{symbol}`. Falling back to keyword search."

    # Extract structural features from the definition context
    features = _extract_features(definition["context"])

    # Now search all files for similar structural features
    similar_files: Dict[str, Dict] = {}

    for root, dirs, files in os.walk(base_path):
        dirs[:] = [d for d in dirs if safeguards.is_safe_path(os.path.join(root, d))]

        for fname in files:
            file_path = os.path.join(root, fname)
            ext = Path(fname).suffix.lower()

            if ext not in CODE_EXTENSIONS:
                continue
            if not safeguards.is_safe_path(file_path):
                continue

            rel_path = os.path.relpath(file_path, base_path)

            # Skip the file where the original symbol was found
            if rel_path == definition["file"]:
                continue

            try:
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    content = f.read(10000)  # First 10KB
            except Exception:
                continue

            score = 0.0
            reasons = []

            # Match by imports used
            for imp in features.get("imports", []):
                if imp in content:
                    score += 2.0
                    reasons.append(f"imports `{imp}`")

            # Match by similar function/method names
            for name in features.get("calls", []):
                if re.search(rf'(?<![a-zA-Z0-9_]){re.escape(name)}(?![a-zA-Z0-9_])', content):
                    score += 1.5
                    reasons.append(f"uses `{name}`")

            # Match by similar class/pattern
            for pattern in features.get("patterns", []):
                if pattern.lower() in content.lower():
                    score += 3.0
                    reasons.append(f"has pattern `{pattern}`")

            # Match by decorators
            for dec in features.get("decorators", []):
                if dec in content:
                    score += 2.5
                    reasons.append(f"uses `{dec}`")

            if score > 0:
                similar_files[rel_path] = {
                    "score": score,
                    "reasons": reasons[:5],
                }

    if not similar_files:
        return f"No similar implementations found for `{symbol}` (defined in `{definition['file']}`)."

    ranked = sorted(similar_files.items(), key=lambda x: x[1]["score"], reverse=True)[:max_results]

    output = [
        f"**Similar to `{symbol}`** (defined in `{definition['file']}` L{definition['line']}):\n"
    ]
    for rel_path, info in ranked:
        reasons = "; ".join(info["reasons"])
        output.append(f"- `{rel_path}` (score: {info['score']:.1f}) — {reasons}")

    return "\n".join(output)


def _find_definition(symbol: str, base_path: Path) -> Optional[Dict]:
    """Find the definition of a symbol and return it with surrounding context."""
    escaped = re.escape(symbol)
    def_patterns = [
        re.compile(rf'^\s*(?:async\s+)?def\s+{escaped}\s*\('),
        re.compile(rf'^\s*class\s+{escaped}\s*[\(:]'),
        re.compile(rf'^\s*(?:export\s+)?(?:const|let|var|function)\s+{escaped}\s*'),
        re.compile(rf'^\s*(?:pub\s+)?(?:fn|struct|enum|trait)\s+{escaped}\s*'),
    ]

    for root, dirs, files in os.walk(base_path):
        dirs[:] = [d for d in dirs if safeguards.is_safe_path(os.path.join(root, d))]

        for fname in files:
            file_path = os.path.join(root, fname)
            ext = Path(fname).suffix.lower()
            if ext not in CODE_EXTENSIONS:
                continue
            if not safeguards.is_safe_path(file_path):
                continue

            try:
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    lines = f.readlines()

                for line_num, line in enumerate(lines):
                    for pattern in def_patterns:
                        if pattern.search(line):
                            # Grab context: 50 lines after definition
                            start = max(0, line_num)
                            end = min(len(lines), line_num + 50)
                            context = "".join(lines[start:end])

                            return {
                                "file": os.path.relpath(file_path, base_path),
                                "line": line_num + 1,
                                "context": context,
                            }
            except Exception:
                continue

    return None


def _extract_features(context: str) -> Dict:
    """Extract structural features from a code block for similarity matching."""
    features = {
        "imports": [],
        "calls": [],
        "patterns": [],
        "decorators": [],
    }

    for line in context.splitlines():
        stripped = line.strip()

        # Imports
        if stripped.startswith(("import ", "from ")):
            # Extract module name
            match = re.match(r'(?:from\s+(\S+)|import\s+(\S+))', stripped)
            if match:
                module = match.group(1) or match.group(2)
                features["imports"].append(module.split('.')[0])

        # require/import (JS)
        match = re.search(r"require\(['\"]([^'\"]+)['\"]\)", stripped)
        if match:
            features["imports"].append(match.group(1).split('/')[0])
        match = re.search(r"from\s+['\"]([^'\"]+)['\"]", stripped)
        if match:
            features["imports"].append(match.group(1).split('/')[0])

        # Decorators
        if stripped.startswith("@"):
            features["decorators"].append(stripped.split("(")[0])

        # Function/method calls
        for match in re.finditer(r'(?<![a-zA-Z0-9_])([a-zA-Z_]\w*)\s*\(', stripped):
            name = match.group(1)
            if name not in ('if', 'for', 'while', 'return', 'print', 'def', 'class', 'import'):
                features["calls"].append(name)

    # Deduplicate
    features["imports"] = list(set(features["imports"]))
    features["calls"] = list(set(features["calls"]))[:15]  # Cap
    features["decorators"] = list(set(features["decorators"]))

    return features


def _extract_keywords(description: str) -> List[str]:
    """Extract meaningful keywords from a natural language description."""
    # Common stop words to filter out
    stop_words = {
        'a', 'an', 'the', 'is', 'are', 'was', 'were', 'be', 'been', 'being',
        'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could',
        'should', 'may', 'might', 'can', 'shall', 'to', 'of', 'in', 'for',
        'on', 'with', 'at', 'by', 'from', 'as', 'into', 'through', 'during',
        'before', 'after', 'above', 'below', 'between', 'out', 'off', 'over',
        'under', 'again', 'further', 'then', 'once', 'and', 'but', 'or',
        'nor', 'not', 'so', 'yet', 'both', 'either', 'neither', 'each',
        'every', 'all', 'any', 'few', 'more', 'most', 'other', 'some',
        'such', 'no', 'only', 'same', 'than', 'too', 'very', 'just',
        'like', 'that', 'this', 'these', 'those', 'it', 'its', 'what',
        'which', 'who', 'whom', 'how', 'when', 'where', 'why', 'i', 'me',
        'my', 'we', 'our', 'you', 'your', 'he', 'she', 'they', 'them',
        'find', 'get', 'make', 'show', 'create', 'use', 'implement',
    }

    # Tokenize: split on non-alphanumeric, convert to lowercase
    words = re.findall(r'[a-zA-Z][a-zA-Z0-9]*', description.lower())

    # Also extract compound terms (e.g., "modal component" → "modal", "component")
    keywords = [w for w in words if w not in stop_words and len(w) > 2]

    # Also try camelCase/PascalCase splitting from the original description
    camel_parts = re.findall(r'[A-Z][a-z]+', description)
    for part in camel_parts:
        if part.lower() not in stop_words and len(part) > 2:
            keywords.append(part.lower())

    return list(dict.fromkeys(keywords))  # Deduplicate preserving order
