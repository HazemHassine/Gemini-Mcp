import os
import re
import fnmatch
from pathlib import Path
from typing import List, Optional
from services.safeguards import Safeguards

safeguards = Safeguards()


def _format_file_size(size_bytes: int) -> str:
    """Format file size in human-readable form."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


async def list_files(
    directory: str = ".",
    recursive: bool = True,
    max_depth: int = 5
) -> List[str]:
    """
    Lists files in a directory, respecting safeguards.
    """
    base_path = safeguards.get_safe_base_path()
    target_dir = (base_path / directory).resolve()
    
    if not safeguards.is_safe_path(str(target_dir)):
        return [f"Error: Access denied to {directory}"]

    all_files = []
    
    def _list_recursive(current_path: Path, depth: int):
        if depth > max_depth:
            return
        
        try:
            for item in current_path.iterdir():
                # Check safeguards for each item
                if not safeguards.is_safe_path(str(item)):
                    continue
                
                if item.is_file():
                    all_files.append(str(item.relative_to(base_path)))
                elif item.is_dir() and recursive:
                    _list_recursive(item, depth + 1)
        except Exception as e:
            all_files.append(f"Error reading {current_path}: {e}")

    _list_recursive(target_dir, 0)
    return sorted(all_files)

async def read_file_content(
    file_path: str,
    max_lines: int = 500
) -> str:
    """
    Reads the content of a file, with safety checks and line limits.
    """
    base_path = safeguards.get_safe_base_path()
    target_file = (base_path / file_path).resolve()
    
    if not safeguards.is_safe_path(str(target_file)):
        return f"Error: Access denied to {file_path}"

    if not target_file.is_file():
        return f"Error: File {file_path} not found"

    try:
        lines = []
        total_lines = 0
        with open(target_file, 'r', encoding='utf-8', errors='replace') as f:
            for i, line in enumerate(f):
                total_lines += 1
                if i < max_lines:
                    lines.append(line)

        file_size = target_file.stat().st_size
        header = f"[{file_path} | {total_lines} lines | {_format_file_size(file_size)}]\n"
        content = "".join(lines)
        if total_lines > max_lines:
            content += f"\n... (showing {max_lines}/{total_lines} lines)"
        return header + content
    except Exception as e:
        return f"Error reading file {file_path}: {str(e)}"

async def index_repository(
    directory: str = ".",
    max_files: int = 100
) -> str:
    """
    Indexes the repository for semantic search. 
    Reads file contents and stores their embeddings in the vector database.
    """
    from services.db_manager import db_manager
    
    files = await list_files(directory, recursive=True)
    # Filter out non-code files or very large lists
    code_extensions = {'.py', '.js', '.ts', '.html', '.css', '.md', '.txt', '.go', '.rs', '.java', '.c', '.cpp'}
    files_to_index = [f for f in files if Path(f).suffix in code_extensions][:max_files]
    
    if not files_to_index:
        return "No files found to index."
    
    files_data = []
    for f_path in files_to_index:
        content = await read_file_content(f_path)
        if not content.startswith("Error:"):
            files_data.append({"path": f_path, "content": content})
    
    if not files_data:
        return "No valid files with content found to index."

    try:
        await db_manager.index_files(files_data)
    except Exception as e:
        return f"Error indexing repository: {e}"

    file_list = "\n".join(f"  - {d['path']}" for d in files_data)
    return f"Successfully indexed {len(files_data)} files:\n{file_list}"

async def semantic_search_code(
    query: str,
    limit: int = 5
) -> str:
    """
    Performs a semantic search using the vector database.
    Finds code snippets that are conceptually related to the query.
    """
    from services.db_manager import db_manager
    results = await db_manager.semantic_search(query, limit)
    
    if not results:
        return "No semantic matches found. Try indexing the repository first."
    
    formatted = [f"**Found {len(results)} semantic match(es):**\n"]
    for i, res in enumerate(results, 1):
        score = f" (distance: {res['_distance']:.4f})" if '_distance' in res else ""
        preview = res['text'][:800]
        if len(res['text']) > 800:
            preview += "\n..."
        formatted.append(f"### {i}. {res['path']}{score}\n```\n{preview}\n```\n")

    return "\n".join(formatted)

async def search_code(
    query: str,
    include_pattern: Optional[str] = None,
    exclude_pattern: Optional[str] = None
) -> str:
    """
    Searches for a string or regex pattern in the repository files.
    include_pattern/exclude_pattern use glob syntax (e.g. '*.py', 'src/*.ts').
    The query is tried as regex first, falling back to plain text search.
    """
    base_path = safeguards.get_safe_base_path()
    results = []
    files_searched = 0
    max_results = 100

    # Try to compile query as regex; fall back to plain text
    try:
        query_re = re.compile(query)
        is_regex = True
    except re.error:
        query_re = None
        is_regex = False

    for root, dirs, files in os.walk(base_path):
        dirs[:] = [d for d in dirs if safeguards.is_safe_path(os.path.join(root, d))]

        for file in files:
            file_path = os.path.join(root, file)
            if not safeguards.is_safe_path(file_path):
                continue

            rel_path = os.path.relpath(file_path, base_path)

            # Use fnmatch for include/exclude patterns (supports globs like *.py)
            if include_pattern and not fnmatch.fnmatch(rel_path, include_pattern):
                continue
            if exclude_pattern and fnmatch.fnmatch(rel_path, exclude_pattern):
                continue

            files_searched += 1
            try:
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    all_lines = f.readlines()

                for i, line in enumerate(all_lines):
                    if is_regex and query_re:
                        match = bool(query_re.search(line))
                    else:
                        match = query in line

                    if match:
                        results.append({
                            "file": rel_path,
                            "line_num": i + 1,
                            "text": line.rstrip(),
                            "context_before": all_lines[i - 1].rstrip() if i > 0 else None,
                            "context_after": all_lines[i + 1].rstrip() if i + 1 < len(all_lines) else None,
                        })
                        if len(results) >= max_results:
                            break
            except Exception:
                pass

            if len(results) >= max_results:
                break
        if len(results) >= max_results:
            break

    if not results:
        return f"No matches found for `{query}` (searched {files_searched} files)."

    # Group results by file
    grouped = {}
    for r in results:
        grouped.setdefault(r["file"], []).append(r)

    output = [f"**Found {len(results)} match(es) across {len(grouped)} file(s)** (searched {files_searched} files):\n"]

    for file_path, matches in sorted(grouped.items()):
        output.append(f"**{file_path}**")
        for m in matches:
            if m["context_before"] is not None:
                output.append(f"  {m['line_num']-1}  {m['context_before']}")
            output.append(f"  {m['line_num']}> {m['text']}")
            if m["context_after"] is not None:
                output.append(f"  {m['line_num']+1}  {m['context_after']}")
            output.append("")

    if len(results) >= max_results:
        output.append(f"... (results capped at {max_results} matches)")

    return "\n".join(output)
