import os
import re
import shutil
import tempfile
import logging
from pathlib import Path
from typing import Optional
from services.safeguards import Safeguards

logger = logging.getLogger("mcp_gemini")
safeguards = Safeguards()


async def apply_patch(
    file_path: str,
    patch: str,
    dry_run: bool = False
) -> str:
    """
    Applies a unified diff patch to a file safely.
    Supports both unified diff format and simple old/new replacement blocks.
    Creates a backup before modifying and validates the result.
    
    If dry_run=True, returns what *would* change without writing.
    """
    base_path = safeguards.get_safe_base_path()
    target_file = (base_path / file_path).resolve()

    if not safeguards.is_safe_path(str(target_file)):
        return f"Error: Access denied to {file_path}"

    if not target_file.is_file():
        return f"Error: File {file_path} not found"

    try:
        with open(target_file, 'r', encoding='utf-8') as f:
            original_lines = f.readlines()
    except Exception as e:
        return f"Error reading file: {e}"

    # Detect patch format and apply
    if _is_unified_diff(patch):
        result_lines, report = _apply_unified_diff(original_lines, patch)
    else:
        result_lines, report = _apply_search_replace(original_lines, patch)

    if result_lines is None:
        return f"Patch failed:\n{report}"

    # Build a readable diff summary
    changes = _summarize_changes(original_lines, result_lines)

    if dry_run:
        return f"**Dry run** — no changes written.\n\n{changes}"

    # Create backup
    backup_path = str(target_file) + ".bak"
    try:
        shutil.copy2(target_file, backup_path)
    except Exception as e:
        return f"Error creating backup: {e}"

    # Write the patched file
    try:
        with open(target_file, 'w', encoding='utf-8') as f:
            f.writelines(result_lines)
    except Exception as e:
        # Restore from backup on failure
        shutil.copy2(backup_path, target_file)
        return f"Error writing file (restored backup): {e}"

    # Remove backup on success
    try:
        os.remove(backup_path)
    except:
        pass

    return f"Patch applied successfully to `{file_path}`.\n\n{changes}"


def _is_unified_diff(patch: str) -> bool:
    """Check if the patch looks like a unified diff."""
    return bool(re.search(r'^@@\s+[+-]\d+', patch, re.MULTILINE))


def _apply_unified_diff(original_lines: list, patch: str) -> tuple:
    """
    Apply a unified diff (@@-style hunks) to the original lines.
    Returns (result_lines, report) or (None, error_message).
    """
    result = list(original_lines)
    offset = 0  # Track line shifts from previous hunks
    hunks_applied = 0

    hunk_pattern = re.compile(r'^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@(.*)$')

    # Split patch into hunks
    hunks = []
    current_hunk = None
    for line in patch.splitlines(keepends=True):
        line_stripped = line.rstrip('\n\r')
        match = hunk_pattern.match(line_stripped)
        if match:
            if current_hunk:
                hunks.append(current_hunk)
            current_hunk = {
                'old_start': int(match.group(1)),
                'old_count': int(match.group(2)) if match.group(2) else 1,
                'new_start': int(match.group(3)),
                'new_count': int(match.group(4)) if match.group(4) else 1,
                'lines': []
            }
        elif current_hunk is not None:
            current_hunk['lines'].append(line_stripped)

    if current_hunk:
        hunks.append(current_hunk)

    if not hunks:
        return None, "No valid hunks found in the patch."

    for hunk in hunks:
        old_start = hunk['old_start'] - 1 + offset  # Convert to 0-indexed
        lines_to_remove = []
        lines_to_add = []

        for line in hunk['lines']:
            if line.startswith('-'):
                lines_to_remove.append(line[1:])
            elif line.startswith('+'):
                lines_to_add.append(line[1:] + '\n')
            elif line.startswith(' ') or line == '':
                # Context line — skip
                pass

        # Find the best match position (fuzzy: allow up to 5 lines drift)
        match_pos = _find_context_match(result, lines_to_remove, old_start, fuzz=5)

        if match_pos is None and lines_to_remove:
            return None, (
                f"Hunk at line {hunk['old_start']} failed: "
                f"could not find matching lines to remove.\n"
                f"Expected: {lines_to_remove[:3]}"
            )

        if match_pos is not None and lines_to_remove:
            # Remove old lines, insert new ones
            del result[match_pos:match_pos + len(lines_to_remove)]
            for i, new_line in enumerate(lines_to_add):
                result.insert(match_pos + i, new_line)
            offset += len(lines_to_add) - len(lines_to_remove)
        elif lines_to_add:
            # Pure addition (no lines to remove)
            insert_at = min(old_start, len(result))
            for i, new_line in enumerate(lines_to_add):
                result.insert(insert_at + i, new_line)
            offset += len(lines_to_add)

        hunks_applied += 1

    return result, f"{hunks_applied} hunk(s) applied."


def _apply_search_replace(original_lines: list, patch: str) -> tuple:
    """
    Fallback: treat the patch as a search/replace block.
    Supports format:
        <<<<<<< SEARCH
        old code
        =======
        new code
        >>>>>>> REPLACE
    Or simple old→new with --- separator.
    """
    content = ''.join(original_lines)

    # Try <<<<<<< SEARCH / ======= / >>>>>>> REPLACE format
    sr_pattern = re.compile(
        r'<<<<<<<?[ \t]*SEARCH\s*\n(.*?)\n=======\s*\n(.*?)\n>>>>>>>?[ \t]*REPLACE',
        re.DOTALL
    )
    matches = list(sr_pattern.finditer(patch))

    if matches:
        replacements = 0
        for match in matches:
            search_text = match.group(1)
            replace_text = match.group(2)
            if search_text in content:
                content = content.replace(search_text, replace_text, 1)
                replacements += 1
            else:
                return None, f"Search block not found in file:\n```\n{search_text[:200]}\n```"

        result_lines = content.splitlines(keepends=True)
        if result_lines and not result_lines[-1].endswith('\n'):
            result_lines[-1] += '\n'
        return result_lines, f"{replacements} replacement(s) applied."

    # Try simple --- separator: everything before is search, after is replace
    if '\n---\n' in patch:
        parts = patch.split('\n---\n', 1)
        search_text = parts[0].strip()
        replace_text = parts[1].strip()
        if search_text in content:
            content = content.replace(search_text, replace_text, 1)
            result_lines = content.splitlines(keepends=True)
            if result_lines and not result_lines[-1].endswith('\n'):
                result_lines[-1] += '\n'
            return result_lines, "1 replacement applied."
        else:
            return None, f"Search text not found in file."

    return None, "Unrecognized patch format. Use unified diff (@@), SEARCH/REPLACE blocks, or ---separator."


def _find_context_match(lines: list, target_lines: list, expected_pos: int, fuzz: int = 5) -> int:
    """Find the position in lines where target_lines match, with fuzzy positioning."""
    if not target_lines:
        return expected_pos

    target_stripped = [t.strip() for t in target_lines]

    # Search around the expected position first, then expand
    for offset in range(fuzz + 1):
        for pos in [expected_pos + offset, expected_pos - offset]:
            if pos < 0 or pos + len(target_lines) > len(lines):
                continue
            candidate = [lines[pos + i].rstrip('\n').strip() for i in range(len(target_lines))]
            if candidate == target_stripped:
                return pos

    return None


def _summarize_changes(old_lines: list, new_lines: list) -> str:
    """Create a readable summary of what changed."""
    old_count = len(old_lines)
    new_count = len(new_lines)
    diff = new_count - old_count

    summary = f"**Changes:** {old_count} → {new_count} lines"
    if diff > 0:
        summary += f" (+{diff})"
    elif diff < 0:
        summary += f" ({diff})"

    # Show changed, added, and removed lines
    changes = []
    max_show = 15
    max_len = min(old_count, new_count)

    for i in range(max_len):
        if old_lines[i] != new_lines[i] and len(changes) < max_show:
            changes.append(f"  L{i+1}: `{old_lines[i].strip()[:60]}` → `{new_lines[i].strip()[:60]}`")

    # Show added lines (new file is longer)
    for i in range(max_len, new_count):
        if len(changes) < max_show:
            changes.append(f"  L{i+1}+ `{new_lines[i].strip()[:60]}`")

    # Show removed lines (old file was longer)
    for i in range(max_len, old_count):
        if len(changes) < max_show:
            changes.append(f"  L{i+1}- `{old_lines[i].strip()[:60]}`")

    if changes:
        summary += "\n" + "\n".join(changes)

    total_changes = sum(1 for i in range(max_len) if old_lines[i] != new_lines[i]) + abs(diff)
    if total_changes > len(changes):
        summary += f"\n  ... and {total_changes - len(changes)} more change(s)"

    return summary
