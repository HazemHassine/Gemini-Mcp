import os
import logging
from typing import Optional, Dict, Any
from google import genai
from google.genai import types
from dotenv import load_dotenv

logger = logging.getLogger("mcp_gemini")

class GeminiRunner:
    def __init__(self, model_id: str = "gemini-2.5-flash"):
        load_dotenv()
        self.api_key = os.getenv("GEMINI_API_KEY")
        self.client = None
        self.model_id = model_id

    def _get_client(self):
        if not self.client:
            if not self.api_key:
                raise ValueError("GEMINI_API_KEY not found in environment")
            self.client = genai.Client(api_key=self.api_key)
        return self.client

    async def ask(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        thinking_budget: Optional[int] = None,
        include_thoughts: bool = False
    ) -> Dict[str, Any]:
        """
        Call Gemini with optional thinking mode.
        
        Args:
            prompt: The main prompt text.
            system_instruction: Optional system-level instruction.
            thinking_budget: If set, enables thinking mode with this token budget (1-24576).
            include_thoughts: If True and thinking is enabled, includes the thinking
                              process in the output (under a collapsible section).
        
        Returns:
            Dict with 'success', 'output', 'thinking' (if available), and 'exit_code'.
        """
        try:
            client = self._get_client()

            # Build config
            config_kwargs = {}
            if system_instruction:
                config_kwargs['system_instruction'] = system_instruction
            if thinking_budget is not None:
                config_kwargs['thinking_config'] = types.ThinkingConfig(
                    thinking_budget=thinking_budget,
                    include_thoughts=include_thoughts
                )

            config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None

            response = client.models.generate_content(
                model=self.model_id,
                contents=prompt,
                config=config
            )

            # Extract output text and thinking from response parts
            output_text = ""
            thinking_text = ""

            if response.candidates and response.candidates[0].content:
                for part in response.candidates[0].content.parts:
                    if getattr(part, 'thought', False) and part.text:
                        thinking_text += part.text
                    elif part.text:
                        output_text += part.text

            # Fallback to response.text if parts parsing didn't yield output
            if not output_text:
                output_text = response.text or ""

            result = {
                "success": True,
                "output": output_text,
                "exit_code": 0
            }

            if thinking_text:
                result["thinking"] = thinking_text

            return result

        except Exception as e:
            logger.exception("Failed to call Gemini SDK")
            return {
                "success": False,
                "error": str(e),
                "exit_code": -1
            }
