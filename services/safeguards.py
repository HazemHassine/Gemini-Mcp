import os
import logging
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger("mcp_gemini")

# Sensitive files and directories to exclude from any file-based tools
SENSITIVE_PATTERNS = {
    ".env",
    ".git",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "venv",
    ".DS_Store",
    "*.pem",
    "*.key",
    "secrets.*",
}

class Safeguards:
    def __init__(self, base_path: Optional[str] = None):
        # Default to the current working directory if no base path is provided
        self.base_path = Path(base_path or os.getcwd()).resolve()

    def is_safe_path(self, requested_path: str) -> bool:
        """
        Check if the path is within the base directory and does not contain sensitive files.
        """
        try:
            target_path = Path(requested_path).resolve()
            
            # 1. Path Traversal Check: Ensure it's inside base_path
            if not str(target_path).startswith(str(self.base_path)):
                logger.warning(f"Access denied: Path {requested_path} is outside base directory {self.base_path}")
                return False

            # 2. Sensitive File/Dir Check
            for part in target_path.parts:
                if any(self._matches_pattern(part, pattern) for pattern in SENSITIVE_PATTERNS):
                    logger.warning(f"Access denied: Path {requested_path} contains sensitive component {part}")
                    return False
            
            return True
        except Exception as e:
            logger.error(f"Error validating path {requested_path}: {e}")
            return False

    def _matches_pattern(self, name: str, pattern: str) -> bool:
        if pattern.startswith("*."):
            return name.endswith(pattern[1:])
        return name == pattern

    def filter_safe_files(self, files: List[str]) -> List[str]:
        """
        Filter a list of file paths, returning only those that are safe.
        """
        return [f for f in files if self.is_safe_path(f)]

    def get_safe_base_path(self) -> Path:
        return self.base_path
