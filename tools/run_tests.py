import os
import re
import asyncio
import logging
from pathlib import Path
from typing import Optional
from services.safeguards import Safeguards

logger = logging.getLogger("mcp_gemini")
safeguards = Safeguards()

# Auto-detect test frameworks by looking for config files or patterns
FRAMEWORK_DETECTORS = {
    "pytest": {
        "config_files": ["pytest.ini", "pyproject.toml", "setup.cfg", "conftest.py"],
        "config_patterns": [r'\[tool\.pytest', r'\[pytest\]'],
        "command": "python -m pytest",
        "args_verbose": "-v --tb=short",
        "file_pattern": r'test_.*\.py$|.*_test\.py$',
    },
    "jest": {
        "config_files": ["jest.config.js", "jest.config.ts", "jest.config.mjs"],
        "config_patterns": [r'"jest"'],  # in package.json
        "command": "npx jest",
        "args_verbose": "--verbose --no-coverage",
        "file_pattern": r'.*\.(test|spec)\.(js|ts|jsx|tsx)$',
    },
    "mocha": {
        "config_files": [".mocharc.yml", ".mocharc.json", ".mocharc.js"],
        "config_patterns": [r'"mocha"'],
        "command": "npx mocha",
        "args_verbose": "--reporter spec",
        "file_pattern": r'.*\.(test|spec)\.(js|ts)$',
    },
    "go": {
        "config_files": ["go.mod"],
        "config_patterns": [],
        "command": "go test",
        "args_verbose": "-v",
        "file_pattern": r'.*_test\.go$',
    },
    "cargo": {
        "config_files": ["Cargo.toml"],
        "config_patterns": [],
        "command": "cargo test",
        "args_verbose": "-- --nocapture",
        "file_pattern": r'.*\.rs$',
    },
}

# Maximum execution time for tests (seconds)
MAX_TEST_TIMEOUT = 120


async def run_tests(
    scope: str = "auto",
    test_path: Optional[str] = None,
    framework: Optional[str] = None,
    timeout: int = MAX_TEST_TIMEOUT
) -> str:
    """
    Detect and run tests in the repository.
    
    scope:
      - "auto": Auto-detect framework and run all tests
      - "file": Run tests in a specific file (requires test_path)
      - "pattern": Run tests matching test_path as a pattern/keyword
      
    framework: Force a specific framework (pytest, jest, mocha, go, cargo).
    timeout: Max seconds to wait for test completion.
    """
    base_path = safeguards.get_safe_base_path()

    # Detect or validate the framework
    if framework:
        if framework not in FRAMEWORK_DETECTORS:
            return f"Error: Unknown framework `{framework}`. Supported: {', '.join(FRAMEWORK_DETECTORS.keys())}"
        detected = framework
    else:
        detected = _detect_framework(str(base_path))
        if not detected:
            return (
                "Error: Could not auto-detect a test framework.\n"
                "Looked for: pytest, jest, mocha, go test, cargo test.\n"
                "Hint: pass `framework` explicitly, or ensure config files are present."
            )

    fw = FRAMEWORK_DETECTORS[detected]

    # Build the command
    cmd = fw["command"]
    cmd += f" {fw['args_verbose']}"

    if test_path:
        safe_test_path = (base_path / test_path).resolve()
        if scope == "file":
            if not safeguards.is_safe_path(str(safe_test_path)):
                return f"Error: Access denied to {test_path}"
            cmd += f" {test_path}"
        elif scope == "pattern":
            # For pytest: -k pattern, for jest: -t pattern
            if detected == "pytest":
                cmd += f" -k {test_path}"
            elif detected in ("jest", "mocha"):
                cmd += f" -t '{test_path}'"
            elif detected == "go":
                cmd += f" -run {test_path}"
            elif detected == "cargo":
                cmd += f" {test_path}"

    # Execute the tests
    try:
        process = await asyncio.create_subprocess_shell(
            cmd,
            cwd=str(base_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )

        try:
            stdout, _ = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            return f"Error: Tests timed out after {timeout}s.\nCommand: `{cmd}`"

        output = stdout.decode('utf-8', errors='replace')

        # Truncate smartly: keep beginning (test discovery) and end (summary)
        max_output = 5000
        if len(output) > max_output:
            keep_start = max_output * 2 // 3
            keep_end = max_output // 3
            omitted = len(output) - keep_start - keep_end
            output = (
                output[:keep_start]
                + f"\n\n... ({omitted} chars omitted) ...\n\n"
                + output[-keep_end:]
            )

        exit_code = process.returncode

        # Parse summary
        summary = _parse_test_summary(output, detected)

        header = f"**Framework:** {detected}\n**Command:** `{cmd}`\n**Exit code:** {exit_code}\n"
        if summary:
            header += f"\n{summary}\n"
        header += f"\n---\n\n```\n{output}\n```"

        return header

    except FileNotFoundError:
        return f"Error: Command not found. Is `{detected}` installed?\nCommand: `{cmd}`"
    except Exception as e:
        return f"Error running tests: {e}"


def _detect_framework(base_path: str) -> Optional[str]:
    """Auto-detect which test framework the project uses."""
    base = Path(base_path)

    for name, fw in FRAMEWORK_DETECTORS.items():
        for config_file in fw["config_files"]:
            if (base / config_file).exists():
                return name

    # Check package.json for JS frameworks
    pkg_json = base / "package.json"
    if pkg_json.exists():
        try:
            with open(pkg_json, 'r') as f:
                content = f.read()
            if '"jest"' in content:
                return "jest"
            if '"mocha"' in content:
                return "mocha"
        except:
            pass

    # Check pyproject.toml for pytest
    pyproject = base / "pyproject.toml"
    if pyproject.exists():
        try:
            with open(pyproject, 'r') as f:
                content = f.read()
            if '[tool.pytest' in content:
                return "pytest"
        except:
            pass

    # Fallback: look for test files
    for root, dirs, files in os.walk(base_path):
        for fname in files:
            if re.match(r'test_.*\.py$|.*_test\.py$|conftest\.py$', fname):
                return "pytest"
            if re.match(r'.*\.(test|spec)\.(js|ts|jsx|tsx)$', fname):
                return "jest"  # Default JS test runner

    return None


def _parse_test_summary(output: str, framework: str) -> Optional[str]:
    """Extract a concise summary from test output."""
    if framework == "pytest":
        # Look for "X passed, Y failed" line
        match = re.search(r'=+\s*(.*(?:passed|failed|error|warning).*?)\s*=+', output)
        if match:
            return f"**Result:** {match.group(1).strip()}"
        # Short summary
        match = re.search(r'(\d+ passed.*)', output)
        if match:
            return f"**Result:** {match.group(1).strip()}"

    elif framework in ("jest", "mocha"):
        # "Tests: X passed, Y failed, Z total"
        match = re.search(r'Tests:\s*(.*)', output)
        if match:
            return f"**Result:** {match.group(1).strip()}"
        match = re.search(r'(\d+ passing.*)', output)
        if match:
            return f"**Result:** {match.group(1).strip()}"

    elif framework == "go":
        if "PASS" in output:
            return "**Result:** PASS"
        elif "FAIL" in output:
            match = re.search(r'(FAIL.*)', output)
            return f"**Result:** {match.group(1) if match else 'FAIL'}"

    elif framework == "cargo":
        match = re.search(r'test result: (\w+)\.\s*(\d+) passed.*', output)
        if match:
            return f"**Result:** {match.group(0).strip()}"

    return None
