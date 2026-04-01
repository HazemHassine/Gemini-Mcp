import sys
import os
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from pathlib import Path
import sqlite3

# Resolve paths relative to this file, not CWD
UI_DIR = Path(__file__).resolve().parent
PROJECT_DIR = UI_DIR.parent

# Add parent directory to path to find services
sys.path.append(str(PROJECT_DIR))

app = FastAPI(title="Gemini-MCP Graph UI")

# Default to the current project's .mcp_data
current_db_path = (PROJECT_DIR / ".mcp_data" / "history.db").resolve()

class ConfigUpdate(BaseModel):
    project_path: str

@app.get("/", response_class=HTMLResponse)
async def get_index():
    with open(UI_DIR / "index.html", "r") as f:
        return f.read()

@app.post("/api/config")
async def update_config(config: ConfigUpdate):
    global current_db_path
    
    # Try to find history.db in the provided path
    p = Path(config.project_path)
    
    # Check if they provided the root or the .mcp_data folder
    possible_paths = [
        p / ".mcp_data" / "history.db",
        p / "history.db",
        p
    ]
    
    for path in possible_paths:
        if path.is_file() and path.name == "history.db":
            current_db_path = path.resolve()
            return {"status": "success", "db_path": str(current_db_path)}
            
    raise HTTPException(
        status_code=404, 
        detail=f"Could not find history.db in the provided path. Tried: {', '.join(str(p) for p in possible_paths)}"
    )

@app.get("/api/graph")
async def get_graph():
    if not current_db_path.exists():
        return JSONResponse(
            {"nodes": [], "edges": [], "error": f"DB not found at {current_db_path}"}, 
            status_code=200
        )
    
    try:
        conn = sqlite3.connect(current_db_path)
        conn.row_factory = sqlite3.Row
        
        nodes = [dict(row) for row in conn.execute("SELECT * FROM nodes").fetchall()]
        edges = [dict(row) for row in conn.execute("SELECT * FROM edges").fetchall()]
        
        return {
            "nodes": nodes, 
            "edges": edges, 
            "db_path": str(current_db_path)
        }
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/api/status")
async def get_status():
    """Quick check: does the DB exist and have graph data?"""
    if not current_db_path.exists():
        return {"status": "no_db", "db_path": str(current_db_path), "hint": "Run map_architecture via the MCP server first."}
    try:
        conn = sqlite3.connect(current_db_path)
        nodes = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        edges = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
        conn.close()
        if nodes == 0:
            return {
                "status": "empty", "nodes": 0, "edges": 0,
                "db_path": str(current_db_path),
                "hint": "DB exists but graph is empty. Run map_architecture via the MCP server to populate it."
            }
        return {"status": "ok", "nodes": nodes, "edges": edges, "db_path": str(current_db_path)}
    except Exception as e:
        return {"status": "error", "error": str(e)}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
