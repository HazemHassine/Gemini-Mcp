import logging
import sys
import json
import time
from datetime import datetime
from functools import wraps
from typing import Any, Callable, Dict, Optional

class MCPLogger:
    def __init__(self, name: str = "mcp_gemini", log_file: str = "mcp_server.log"):
        self.logger = logging.getLogger(name)
        self.logger.setLevel(logging.INFO)
        
        # Ensure it logs to stderr
        stderr_handler = logging.StreamHandler(sys.stderr)
        stderr_formatter = logging.Formatter(
            '%(asctime)s - %(levelname)s - %(message)s'
        )
        stderr_handler.setFormatter(stderr_formatter)
        
        # Also log to a file for persistent tracking
        file_handler = logging.FileHandler(log_file)
        file_formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
        file_handler.setFormatter(file_formatter)
        
        # Remove any existing handlers to avoid duplicates
        if self.logger.hasHandlers():
            self.logger.handlers.clear()
        
        self.logger.addHandler(stderr_handler)
        self.logger.addHandler(file_handler)

    def info(self, msg: str, **kwargs):
        if kwargs:
            msg = f"{msg} | {json.dumps(kwargs)}"
        self.logger.info(msg)

    def error(self, msg: str, **kwargs):
        if kwargs:
            msg = f"{msg} | {json.dumps(kwargs)}"
        self.logger.error(msg)

    def warning(self, msg: str, **kwargs):
        if kwargs:
            msg = f"{msg} | {json.dumps(kwargs)}"
        self.logger.warning(msg)

# Global logger instance
mcp_logger = MCPLogger()

def log_tool_call(tool_name: str):
    """
    Decorator to log tool requests and responses, including to the DB.
    """
    def decorator(func: Callable):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            from services.db_manager import db_manager # Lazy import to avoid circular dep
            start_time = time.time()
            mcp_logger.info(f"Tool Request: {tool_name}", arguments=kwargs)
            try:
                result = await func(*args, **kwargs)
                duration = time.time() - start_time
                # Limit result logging to avoid massive logs
                log_result = str(result)[:500] + "..." if len(str(result)) > 500 else str(result)
                mcp_logger.info(
                    f"Tool Response: {tool_name}", 
                    duration=f"{duration:.4f}s", 
                    result_preview=log_result
                )
                
                # Log to DB for history/audit
                db_manager.log_tool_call(tool_name, kwargs, str(result))
                
                return result
            except Exception as e:
                duration = time.time() - start_time
                mcp_logger.error(
                    f"Tool Error: {tool_name}", 
                    duration=f"{duration:.4f}s", 
                    error=str(e)
                )
                db_manager.log_tool_call(tool_name, kwargs, f"ERROR: {str(e)}")
                raise e
        return wrapper
    return decorator
