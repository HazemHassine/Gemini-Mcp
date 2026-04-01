import os
import sqlite3
import json
import lancedb
import pandas as pd
from datetime import datetime
from typing import List, Optional, Dict, Any
from pathlib import Path
from services.logger import mcp_logger
from services.gemini_runner import GeminiRunner

class DBManager:
    def __init__(self, db_dir: str = ".mcp_data"):
        self.db_dir = Path(db_dir)
        self.db_dir.mkdir(exist_ok=True)
        
        # SQLite for history and simple caching
        self.sqlite_path = self.db_dir / "history.db"
        self._init_sqlite()
        
        # LanceDB for vector storage
        self.lancedb_uri = str(self.db_dir / "vector_store.lance")
        self.lancedb = lancedb.connect(self.lancedb_uri)
        self._init_lancedb()

    def _init_sqlite(self):
        with sqlite3.connect(self.sqlite_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tool_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tool_name TEXT,
                    arguments TEXT,
                    response TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS nodes (
                    id TEXT PRIMARY KEY,
                    name TEXT,
                    type TEXT,
                    path TEXT,
                    signature TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS edges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT,
                    target_id TEXT,
                    rel_type TEXT,
                    weight REAL DEFAULT 1.0,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(source_id, target_id, rel_type)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cache (
                    key TEXT PRIMARY KEY,
                    value TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

    def upsert_node(self, node_id: str, name: str, node_type: str, path: str, signature: str):
        with sqlite3.connect(self.sqlite_path) as conn:
            conn.execute("""
                INSERT INTO nodes (id, name, type, path, signature)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    type=excluded.type,
                    path=excluded.path,
                    signature=excluded.signature,
                    timestamp=CURRENT_TIMESTAMP
            """, (node_id, name, node_type, path, signature))

    def add_edge(self, source_id: str, target_id: str, rel_type: str, weight: float = 1.0):
        try:
            with sqlite3.connect(self.sqlite_path) as conn:
                conn.execute("""
                    INSERT INTO edges (source_id, target_id, rel_type, weight)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(source_id, target_id, rel_type) DO UPDATE SET
                        weight=excluded.weight,
                        timestamp=CURRENT_TIMESTAMP
                """, (source_id, target_id, rel_type, weight))
        except Exception as e:
            mcp_logger.error(f"Failed to add edge: {e}")

    def get_graph_data(self) -> Dict[str, List[Dict[str, Any]]]:
        with sqlite3.connect(self.sqlite_path) as conn:
            conn.row_factory = sqlite3.Row
            nodes = [dict(row) for row in conn.execute("SELECT * FROM nodes").fetchall()]
            edges = [dict(row) for row in conn.execute("SELECT * FROM edges").fetchall()]
            return {"nodes": nodes, "edges": edges}

    def _init_lancedb(self):
        # We'll create the 'code_index' table when we first index files
        pass

    def log_tool_call(self, tool_name: str, arguments: Dict[str, Any], response: str):
        try:
            with sqlite3.connect(self.sqlite_path) as conn:
                conn.execute(
                    "INSERT INTO tool_calls (tool_name, arguments, response) VALUES (?, ?, ?)",
                    (tool_name, json.dumps(arguments), response)
                )
        except Exception as e:
            mcp_logger.error(f"Failed to log tool call to DB: {e}")

    def get_recent_history(self, limit: int = 10) -> List[Dict[str, Any]]:
        try:
            with sqlite3.connect(self.sqlite_path) as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.execute(
                    "SELECT tool_name, arguments, response, timestamp FROM tool_calls ORDER BY timestamp DESC LIMIT ?",
                    (limit,)
                )
                return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            mcp_logger.error(f"Failed to fetch history from DB: {e}")
            return []

    async def get_embeddings(self, texts: List[str]) -> List[List[float]]:
        """
        Get embeddings using Gemini's embedding model.
        """
        runner = GeminiRunner()
        client = runner._get_client()
        # Using gemini-embedding-001 which is the current embedding model
        response = client.models.embed_content(
            model="gemini-embedding-001",
            contents=texts
        )
        return [list(e.values) for e in response.embeddings]

    async def index_files(self, files_data: List[Dict[str, str]]):
        """
        Index a list of files (path and content) into the vector store.
        Raises on failure so callers can report errors accurately.
        """
        if not files_data:
            return

        texts = [f["content"] for f in files_data]
        paths = [f["path"] for f in files_data]
        
        embeddings = await self.get_embeddings(texts)
        
        df = pd.DataFrame({
            "vector": embeddings,
            "text": texts,
            "path": paths,
            "timestamp": [datetime.now().isoformat()] * len(files_data)
        })

        if "code_index" in self.lancedb.table_names():
            table = self.lancedb.open_table("code_index")
            table.add(df)
        else:
            self.lancedb.create_table("code_index", data=df)
            
        mcp_logger.info(f"Indexed {len(files_data)} files into vector store.")

    async def find_similar_nodes(self, text: str, limit: int = 3) -> List[Dict[str, Any]]:
        """
        Finds existing nodes that are semantically similar to the provided text.
        Returns a list of (node_id, similarity_score).
        """
        try:
            if "code_index" not in self.lancedb.table_names():
                return []

            query_embedding = (await self.get_embeddings([text]))[0]
            table = self.lancedb.open_table("code_index")
            
            # search() returns '_distance'. For cosine, similarity = 1 - distance.
            results = table.search(query_embedding).limit(limit + 1).to_list()
            
            output = []
            for res in results:
                # Similarity calculation (approximate depending on metric)
                similarity = max(0, 1 - res.get("_distance", 1))
                output.append({
                    "path": res["path"],
                    "similarity": similarity
                })
            return output
        except Exception as e:
            mcp_logger.error(f"Failed to find similar nodes: {e}")
            return []

# Singleton instance
db_manager = DBManager()
