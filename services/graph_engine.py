import re
import os
import asyncio
from typing import List, Dict, Any, Optional
from pathlib import Path
from services.gemini_runner import GeminiRunner
from services.db_manager import db_manager
from services.logger import mcp_logger

class GraphEngine:
    def __init__(self):
        self.runner = GeminiRunner()

    async def get_functional_signature(self, file_path: str, content: str) -> str:
        """
        Ask Gemini to provide a high-level summary/signature of the file's purpose.
        """
        prompt = f"""
        Analyze this file and provide a single concise sentence describing its primary responsibility.
        List its 3 most important exported functions/classes.
        
        File Path: {file_path}
        
        File Content:
        ```
        {content[:2000]}
        ```
        """
        system_instruction = "You are an expert architect. Summarize code succinctly."
        
        result = await self.runner.ask(prompt, system_instruction=system_instruction)
        if result["success"]:
            return result["output"].strip()
        return "Purpose unknown."

    def extract_imports(self, content: str) -> List[str]:
        """
        Regex-based import extraction for practical multi-language support.
        """
        imports = []
        # Python: from x import y, import x
        python_imports = re.findall(r"^(?:from|import)\s+([\w\.]+)", content, re.MULTILINE)
        imports.extend(python_imports)
        
        # JS/TS: import x from 'y', require('y')
        js_imports = re.findall(r"(?:import|from|require)\s*['\"]([\w\./-]+)['\"]", content)
        imports.extend(js_imports)
        
        return list(set(imports))

    async def index_file_in_graph(self, file_path: str, content: str):
        """
        Create a node for the file, and create both structural (imports) 
        and semantic (embedding-based) edges.
        """
        file_id = file_path
        name = Path(file_path).name
        
        # 1. Get Signature via AI
        signature = await self.get_functional_signature(file_path, content)
        
        # 2. Add to Vector Store (Embedding)
        await db_manager.index_files([{"path": file_path, "content": signature}])
        
        # 3. Upsert Node in SQLite
        db_manager.upsert_node(file_id, name, "file", file_path, signature)
        
        # 4. Handle Structural Edges (Imports) - Weight 1.0
        imports = self.extract_imports(content)
        for imp in imports:
            target_id = self._resolve_import_to_id(imp, file_path)
            if target_id and target_id != file_id:
                db_manager.add_edge(file_id, target_id, "imports", weight=1.0)
        
        # 5. Handle Semantic Edges (Embeddings) - Weight by Similarity
        similar_nodes = await db_manager.find_similar_nodes(signature, limit=3)
        for sim in similar_nodes:
            target_id = sim["path"]
            similarity = sim["similarity"]
            # Only add significant semantic links between different files
            if target_id != file_id and similarity > 0.3:
                db_manager.add_edge(file_id, target_id, "semantic", weight=similarity)

    def _resolve_import_to_id(self, import_name: str, source_path: str) -> Optional[str]:
        # Very simple resolver: checks if the import name exists as a file in our context
        # This is a 'Light' version of path resolution
        base_dir = Path(os.getcwd())
        
        # Check direct matches
        candidates = [
            import_name.replace(".", "/") + ".py",
            import_name + ".js",
            import_name + ".ts"
        ]
        
        for cand in candidates:
            if (base_dir / cand).exists():
                return str(cand)
        
        return None

# Singleton instance
graph_engine = GraphEngine()
