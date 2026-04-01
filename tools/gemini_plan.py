import json
import logging
from typing import List, Optional, Dict
from services.gemini_runner import GeminiRunner
from services.logger import log_tool_call, mcp_logger
from tools.repo_explorer import list_files, read_file_content, search_code
from tools.find_symbol import find_symbol
from tools.find_references import find_references

logger = logging.getLogger("mcp_gemini")

# Maximum context budget to avoid overwhelming Gemini
MAX_FILE_CONTEXT_CHARS = 8000
MAX_SEARCH_RESULTS_CHARS = 3000
MAX_EXPLORATION_STEPS = 6

# Thinking budget for each phase (tokens)
ANALYSIS_THINKING_BUDGET = 4096
PLANNING_THINKING_BUDGET = 10240


async def _gather_repo_structure() -> str:
    """Get the repo file tree for orientation."""
    try:
        files = await list_files(".", recursive=True, max_depth=4)
        return "\n".join(files[:200])
    except Exception as e:
        return f"(Could not list files: {e})"


async def _execute_exploration_action(action: Dict) -> str:
    """
    Execute a single exploration action requested by Gemini.
    Returns the result as a string.
    """
    action_type = action.get("action", "")
    
    try:
        if action_type == "read_file":
            file_path = action.get("file_path", "")
            max_lines = action.get("max_lines", 100)
            result = await read_file_content(file_path, min(max_lines, 200))
            return _truncate(result, MAX_FILE_CONTEXT_CHARS)

        elif action_type == "search_code":
            query = action.get("query", "")
            result = await search_code(query, action.get("include_pattern"), action.get("exclude_pattern"))
            return _truncate(result, MAX_SEARCH_RESULTS_CHARS)

        elif action_type == "find_symbol":
            symbol = action.get("symbol", "")
            result = await find_symbol(symbol, action.get("file_pattern"), action.get("symbol_type"))
            return _truncate(result, MAX_SEARCH_RESULTS_CHARS)

        elif action_type == "find_references":
            symbol = action.get("symbol", "")
            result = await find_references(symbol, action.get("file_pattern"))
            return _truncate(result, MAX_SEARCH_RESULTS_CHARS)

        else:
            return f"Unknown action: {action_type}"

    except Exception as e:
        return f"Error executing {action_type}: {e}"


def _truncate(text: str, max_chars: int) -> str:
    if len(text) > max_chars:
        return text[:max_chars] + f"\n... (truncated to {max_chars} chars)"
    return text


async def _ask_gemini_for_exploration_plan(
    runner: GeminiRunner,
    task: str,
    user_context: str,
    repo_structure: str
) -> List[Dict]:
    """
    Phase 1: Ask Gemini (with thinking) what it needs to explore
    before it can create a good plan.
    """
    prompt = f"""You are analyzing a codebase to prepare for creating an implementation plan.

**Task:** {task}

**User-provided context:**
{user_context or 'None provided.'}

**Repository file tree:**
```
{repo_structure}
```

Based on the task and the file tree, decide what you need to explore to create a thorough plan.
You have these exploration actions available:

1. `read_file` — Read a specific file. Params: `file_path` (required), `max_lines` (optional, default 100)
2. `search_code` — Search for a string/pattern across the repo. Params: `query` (required), `include_pattern` (optional), `exclude_pattern` (optional)
3. `find_symbol` — Find where a function/class/variable is defined. Params: `symbol` (required), `file_pattern` (optional), `symbol_type` (optional: class/function/variable)
4. `find_references` — Find all usages of a symbol. Params: `symbol` (required), `file_pattern` (optional)

Return a JSON array of up to {MAX_EXPLORATION_STEPS} actions you want to perform. Choose the most impactful ones.
Return ONLY the JSON array, no other text.

Example:
```json
[
  {{"action": "read_file", "file_path": "src/auth/login.ts", "max_lines": 100}},
  {{"action": "find_symbol", "symbol": "AuthProvider"}},
  {{"action": "search_code", "query": "TODO|FIXME|HACK"}}
]
```"""

    system_instruction = (
        "You are a senior software architect preparing to plan a code change. "
        "Analyze the file tree and decide what code you need to read to make a thorough plan. "
        "Be surgical — don't ask to read everything, pick the most relevant files and symbols."
    )

    result = await runner.ask(
        prompt,
        system_instruction=system_instruction,
        thinking_budget=ANALYSIS_THINKING_BUDGET,
        include_thoughts=False  # Don't need thinking output for this phase
    )

    if not result["success"]:
        logger.warning(f"Exploration planning failed: {result.get('error')}")
        return []

    # Parse the JSON response
    try:
        output = result["output"].strip()
        # Strip markdown code fences if present
        if output.startswith("```"):
            output = output.split("\n", 1)[1]  # Remove first line
            if output.endswith("```"):
                output = output[:-3]
            elif "```" in output:
                output = output[:output.rfind("```")]
        
        actions = json.loads(output.strip())
        if isinstance(actions, list):
            return actions[:MAX_EXPLORATION_STEPS]
    except (json.JSONDecodeError, Exception) as e:
        logger.warning(f"Could not parse exploration plan: {e}")

    return []


@log_tool_call("gemini_plan")
async def gemini_plan(
    task: str,
    context: Optional[str] = None,
    repo_structure: Optional[str] = None
) -> str:
    """
    Agentic implementation planner powered by Gemini with thinking.
    
    Phase 1: Gather repo structure if not provided
    Phase 2: Ask Gemini what it needs to explore (with thinking)
    Phase 3: Execute explorations in parallel
    Phase 4: Generate the final plan with full context and deep thinking
    
    Returns a structured Markdown plan, optionally with the thinking process visible.
    """
    runner = GeminiRunner()

    # ── Phase 1: Gather repo structure ──────────────────────────────────
    mcp_logger.info("Plan Phase 1: Gathering repo structure")

    if not repo_structure:
        repo_structure = await _gather_repo_structure()

    # ── Phase 2: Ask Gemini what to explore ─────────────────────────────
    mcp_logger.info("Plan Phase 2: Asking Gemini what context to gather")

    exploration_actions = await _ask_gemini_for_exploration_plan(
        runner, task, context or "", repo_structure
    )

    # ── Phase 3: Execute explorations ───────────────────────────────────
    gathered_context = {}
    if exploration_actions:
        mcp_logger.info(f"Plan Phase 3: Executing {len(exploration_actions)} exploration(s)")
        for i, action in enumerate(exploration_actions):
            action_desc = f"{action.get('action', '?')}({', '.join(f'{k}={v}' for k, v in action.items() if k != 'action')})"
            mcp_logger.info(f"  Exploration {i+1}/{len(exploration_actions)}: {action_desc}")
            result = await _execute_exploration_action(action)
            gathered_context[action_desc] = result
    else:
        mcp_logger.info("Plan Phase 3: No explorations needed, proceeding directly")

    # ── Phase 4: Generate the plan with deep thinking ───────────────────
    mcp_logger.info("Plan Phase 4: Generating plan with deep thinking")

    # Build the context block from gathered explorations
    context_block = ""
    if gathered_context:
        context_sections = []
        for desc, content in gathered_context.items():
            context_sections.append(f"### {desc}\n```\n{content}\n```")
        context_block = "\n\n".join(context_sections)

    final_prompt = f"""You are creating a detailed implementation plan for a coding task.
You have explored the codebase and gathered context. Now produce a thorough plan.

---

## Task
{task}

## User-Provided Context
{context or 'None.'}

## Repository Structure
```
{repo_structure}
```

## Explored Code Context
{context_block or 'No additional code was explored.'}

---

## Instructions

Create a comprehensive, actionable implementation plan in Markdown format. Include:

1. **Overview** — What this change accomplishes and the approach.
2. **Files to Create/Modify** — Specific files with what changes are needed in each.
3. **Implementation Steps** — Ordered, detailed steps. Reference specific functions, classes, and line ranges from the explored code.
4. **Dependencies & Imports** — Any new packages or imports needed.
5. **Edge Cases & Risks** — What could go wrong, and how to handle it.
6. **Testing Strategy** — What tests to write or update.
7. **Verification Checklist** — How to confirm the implementation is correct.

Be specific. Reference actual code you saw in the exploration. Don't be generic."""

    system_instruction = (
        "You are an expert software architect. You have access to the actual codebase context. "
        "Produce a plan that a developer can follow step-by-step with minimal ambiguity. "
        "Reference real file paths, function names, and code patterns from the explored context."
    )

    result = await runner.ask(
        final_prompt,
        system_instruction=system_instruction,
        thinking_budget=PLANNING_THINKING_BUDGET,
        include_thoughts=True
    )

    if not result["success"]:
        return f"Error from Gemini: {result.get('error')}"

    # Build the final output
    output_parts = []

    # Include thinking process in a collapsible section if available
    if result.get("thinking"):
        output_parts.append(
            "<details>\n<summary>🧠 Gemini's Thinking Process (click to expand)</summary>\n\n"
            f"{result['thinking']}\n\n"
            "</details>\n"
        )

    # The actual plan
    output_parts.append(result["output"])

    # Append exploration summary at the end
    if exploration_actions:
        output_parts.append("\n---\n")
        output_parts.append(
            f"*📡 This plan was generated after exploring {len(exploration_actions)} "
            f"code location(s) in the repository.*"
        )

    return "\n".join(output_parts)
