from typing import List, Optional
from pathlib import Path
from services.graph_engine import graph_engine
from tools.repo_explorer import list_files, read_file_content
from services.db_manager import db_manager

async def index_architecture(
    directory: str = ".",
    max_files: int = 50
) -> str:
    """
    Builds a high-level architectural graph of the repository.
    Extracts functional signatures with AI and identifies imports/dependencies.
    """
    files = await list_files(directory, recursive=True)
    # Target source files
    source_extensions = {'.py', '.js', '.ts', '.go', '.rs', '.java'}
    files_to_index = [f for f in files if Path(f).suffix in source_extensions][:max_files]
    
    if not files_to_index:
        return "No source files found to map."
    
    count = 0
    for f_path in files_to_index:
        content = await read_file_content(f_path)
        if not content.startswith("Error:"):
            await graph_engine.index_file_in_graph(f_path, content)
            count += 1
            
    return f"Mapped {count} files into the architectural graph. View the graph in the UI."

async def get_graph_json() -> str:
    """
    Export the graph data as JSON for visualization.
    """
    import json
    return json.dumps(db_manager.get_graph_data())
