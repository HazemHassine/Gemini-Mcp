import json
import logging
from typing import Optional
from services.gemini_runner import GeminiRunner
from services.logger import log_tool_call

logger = logging.getLogger("mcp_gemini")

@log_tool_call("gemini_review_patch")
async def gemini_review_patch(
    diff: str,
    goal: str,
    coding_standards: Optional[str] = None
) -> str:
    """
    Asks Gemini to review a git diff or patch.
    """
    runner = GeminiRunner()
    
    prompt = f"""
    Goal of this change:
    {goal}
    
    Diff:
    ```patch
    {diff}
    ```
    
    Coding Standards:
    {coding_standards or 'Standard best practices.'}
    
    Review this change for:
    1. Logic errors or bugs
    2. Regression risks
    3. Missing tests
    4. Code quality and maintainability
    5. Security concerns
    
    Return a structured Markdown report with clear 'Findings' and 'Suggested Actions'.
    """
    
    system_instruction = "You are an expert code reviewer prioritizing security and robustness."
    
    result = await runner.ask(
        prompt,
        system_instruction=system_instruction,
        thinking_budget=8192,
        include_thoughts=True
    )
    
    if not result["success"]:
        return f"Error from Gemini: {result['error']}"
    
    output_parts = []
    
    # Include thinking in a collapsible section
    if result.get("thinking"):
        output_parts.append(
            "<details>\n<summary>🧠 Review Reasoning (click to expand)</summary>\n\n"
            f"{result['thinking']}\n\n"
            "</details>\n"
        )
    
    output_parts.append(result["output"])
    return "\n".join(output_parts)
