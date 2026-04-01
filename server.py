import os
import logging
from typing import Optional, List
from mcp.server.fastmcp import FastMCP
from tools.gemini_plan import gemini_plan
from tools.gemini_review_patch import gemini_review_patch
from tools.repo_explorer import list_files, read_file_content, search_code, index_repository, semantic_search_code
from tools.arch_mapper import index_architecture, get_graph_json
from tools.apply_patch import apply_patch as apply_patch_impl
from tools.find_symbol import find_symbol as find_symbol_impl
from tools.find_references import find_references as find_references_impl
from tools.run_tests import run_tests as run_tests_impl
from tools.find_similar import find_similar_implementation as find_similar_impl
from services.gemini_runner import GeminiRunner
from services.logger import log_tool_call, mcp_logger

# Create the MCP server
# We specify dependencies for clarity, although FastMCP handles most.
mcp = FastMCP(
    "Gemini Bridge", 
    dependencies=["mcp", "pydantic", "google-genai", "python-dotenv"]
)

@mcp.tool()
@log_tool_call("plan_task")
async def plan_task(
    task: str,
    context: Optional[str] = None,
    repo_structure: Optional[str] = None
) -> str:
    """
    Get a step-by-step implementation plan from Gemini for a specific coding task.
    Provide the task description and optionally current code context or repository structure.
    """
    return await gemini_plan(task, context, repo_structure)

@mcp.tool()
@log_tool_call("review_patch")
async def review_patch(
    diff: str,
    goal: str,
    coding_standards: Optional[str] = None
) -> str:
    """
    Ask Gemini to review a code patch (diff) for bugs, quality, and security issues.
    'goal' should describe what the change is trying to achieve.
    """
    return await gemini_review_patch(diff, goal, coding_standards)

@mcp.tool()
@log_tool_call("list_repo_files")
async def list_repo_files(
    directory: str = ".",
    recursive: bool = True,
    max_depth: int = 5
) -> str:
    """
    Lists files in the repository to help understand the project structure.
    Respects security safeguards and excludes sensitive directories like .git or node_modules.
    Returns a newline-separated list of file paths.
    """
    files = await list_files(directory, recursive, max_depth)
    return f"**{len(files)} file(s):**\n\n" + "\n".join(files)

@mcp.tool()
@log_tool_call("read_repo_file")
async def read_repo_file(
    file_path: str,
    max_lines: int = 500
) -> str:
    """
    Reads the content of a file from the repository.
    Includes safeguards to prevent reading sensitive files and limits output size.
    """
    return await read_file_content(file_path, max_lines)

@mcp.tool()
@log_tool_call("index_architecture")
async def map_architecture(
    directory: str = ".",
    max_files: int = 50
) -> str:
    """
    Builds a high-level architectural graph of the repository.
    Extracts functional signatures using AI and identifies code dependencies (imports).
    This enables architectural reasoning and visualization in the UI.
    """
    return await index_architecture(directory, max_files)

@mcp.tool()
@log_tool_call("get_graph_data")
async def get_graph_data_json() -> str:
    """
    Exports the architectural graph nodes and edges as JSON.
    Used by the web UI for visualization.
    """
    return await get_graph_json()

@mcp.tool()
@log_tool_call("index_repository")
async def index_repo(
    directory: str = ".",
    max_files: int = 100
) -> str:
    """
    Indexes the repository for semantic search. 
    Reads file contents and stores their embeddings in the vector database.
    """
    return await index_repository(directory, max_files)

@mcp.tool()
@log_tool_call("semantic_search_code")
async def semantic_search(
    query: str,
    limit: int = 5
) -> str:
    """
    Performs a semantic search using the vector database.
    Finds code snippets that are conceptually related to the query.
    """
    return await semantic_search_code(query, limit)

@mcp.tool()
@log_tool_call("search_repo_code")
async def search_repo_code(
    query: str,
    include_pattern: Optional[str] = None,
    exclude_pattern: Optional[str] = None
) -> str:
    """
    Searches for a specific string or pattern across the repository files.
    Useful for finding where certain functions or variables are defined or used.
    The query is tried as regex first, falling back to plain text search.
    include_pattern/exclude_pattern use glob syntax (e.g. '*.py', 'src/*.ts').
    """
    return await search_code(query, include_pattern, exclude_pattern)

@mcp.tool()
@log_tool_call("ask_gemini")
async def ask_gemini(
    prompt: str,
    system_instruction: Optional[str] = None
) -> str:
    """
    Ask Gemini any technical question or for help with code. 
    You can optionally provide a system instruction to set the persona or constraints.
    """
    runner = GeminiRunner()
    result = await runner.ask(prompt, system_instruction=system_instruction)
    if result["success"]:
        return result["output"]
    else:
        return f"Error from Gemini: {result['error']}"

# ─── New Tools: Read → Edit → Verify Loop ────────────────────────────────────

@mcp.tool()
@log_tool_call("apply_patch")
async def apply_patch(
    file_path: str,
    patch: str,
    dry_run: bool = False
) -> str:
    """
    Apply a code patch to a file safely. Supports unified diffs (@@ hunks),
    SEARCH/REPLACE blocks, and simple old/new with --- separator.
    Creates a backup before modifying. Set dry_run=True to preview without writing.
    """
    return await apply_patch_impl(file_path, patch, dry_run)

@mcp.tool()
@log_tool_call("find_symbol")
async def find_symbol(
    symbol: str,
    file_pattern: Optional[str] = None,
    symbol_type: Optional[str] = None
) -> str:
    """
    Find where a symbol (function, class, variable, type) is defined in the repository.
    Returns file path, line number, and symbol type. Supports Python, JS/TS, Go, Rust, Java, C/C++.
    Optionally filter by file_pattern (regex) or symbol_type (class, function, variable, etc.).
    """
    return await find_symbol_impl(symbol, file_pattern, symbol_type)

@mcp.tool()
@log_tool_call("find_references")
async def find_references(
    symbol: str,
    file_pattern: Optional[str] = None,
    include_definitions: bool = False
) -> str:
    """
    Find all usages/references of a symbol across the repository.
    By default shows only usage sites (not definitions). Set include_definitions=True to include them.
    Results are grouped by file with line numbers.
    """
    return await find_references_impl(symbol, file_pattern, include_definitions)

@mcp.tool()
@log_tool_call("run_tests")
async def run_tests(
    scope: str = "auto",
    test_path: Optional[str] = None,
    framework: Optional[str] = None,
    timeout: int = 120
) -> str:
    """
    Detect and run tests in the repository. Auto-detects pytest, jest, mocha, go test, cargo test.
    scope: 'auto' (all tests), 'file' (specific file via test_path), 'pattern' (match by name via test_path).
    Optionally force a framework. Returns pass/fail summary and full output.
    """
    return await run_tests_impl(scope, test_path, framework, timeout)

@mcp.tool()
@log_tool_call("find_similar_implementation")
async def find_similar_implementation(
    description: Optional[str] = None,
    symbol: Optional[str] = None,
    max_results: int = 10
) -> str:
    """
    Find files with similar implementations. Two modes:
    1. description: Natural language search (e.g., 'modal component', 'auth middleware').
    2. symbol: Find code structurally similar to an existing symbol's implementation.
    Scores by filename match, keyword frequency, import overlap, and structural patterns.
    """
    return await find_similar_impl(description, symbol, max_results)

if __name__ == "__main__":
    # Ensure logs go to stderr so they don't break the MCP stdio protocol
    mcp_logger.info("Starting Gemini Bridge MCP Server...")
    mcp.run()
