# Gemini-MCP Bridge

A Python Model Context Protocol server that gives MCP clients repository exploration, deterministic code-navigation utilities, Gemini-assisted planning and review, semantic search, architecture mapping, patch application, and test execution.

## Problem

Coding agents need structured tools for inspecting and changing a repository instead of relying only on long prompts. This server exposes those operations over MCP and keeps local call history for inspection.

## Verified capabilities

- List, read, and text-search repository files
- Find symbol definitions, references, and similar implementations
- Index source files with Gemini embeddings and query them through LanceDB
- Build an import graph with AI-generated file signatures and serve graph JSON
- Ask Gemini to plan work, answer questions, or review a supplied diff
- Apply supported patch formats with a backup and dry-run option
- Detect and run supported test frameworks with a configurable timeout
- Record tool calls in a local SQLite database

## Architecture

```mermaid
flowchart LR
    Client[MCP client] --> Server[FastMCP server.py]
    Server --> Tools[tools/]
    Tools --> Guard[PathSafeguard]
    Tools --> Gemini[GeminiRunner]
    Tools --> Vector[LanceDB index]
    Tools --> Graph[Architecture graph]
    Server --> Log[Tool-call logger]
    Log --> SQLite[(SQLite history)]
    Graph --> UI[FastAPI graph UI]
```

`server.py` registers the public tools. `tools/` implements repository and editing operations. `services/` contains Gemini access, path checks, graph state, logging, and SQLite persistence. `ui/main.py` serves the architecture viewer.

## Requirements and installation

- Python 3.10 or newer
- A Gemini API key for AI and embedding operations

```bash
git clone https://github.com/HazemHassine/Gemini-Mcp.git
cd Gemini-Mcp
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `GEMINI_API_KEY` in `.env`. Do not commit that file.

## MCP client configuration

Use paths that match your clone:

```json
{
  "servers": {
    "gemini-bridge": {
      "type": "stdio",
      "command": "/absolute/path/to/Gemini-Mcp/.venv/bin/python",
      "args": ["/absolute/path/to/Gemini-Mcp/server.py"],
      "env": {
        "PYTHONPATH": "/absolute/path/to/Gemini-Mcp",
        "GEMINI_API_KEY": "${input:gemini-api-key}"
      }
    }
  }
}
```

Run the server directly with `PYTHONPATH=. .venv/bin/python server.py`.

## Tool inventory

| Tool | Purpose |
| --- | --- |
| `plan_task`, `review_patch`, `ask_gemini` | Gemini-assisted planning, review, and questions |
| `list_repo_files`, `read_repo_file`, `search_repo_code` | Repository exploration |
| `find_symbol`, `find_references`, `find_similar_implementation` | Static code navigation |
| `index_repo`, `semantic_search` | Embedding-based code retrieval |
| `map_architecture`, `get_graph_data_json` | Architecture indexing and visualization data |
| `apply_patch` | Dry-run or apply supported patch formats |
| `run_tests` | Detect and invoke a supported test runner |

## Architecture UI

```bash
cd ui
python main.py
```

Open `http://localhost:8000`.

## Security and sandboxing limitations

This project is not a security sandbox. Path checks are based on the process working directory and deny lists; they have not been independently audited as a containment boundary. The patch and test tools can modify files or execute repository-defined test commands with the server process permissions. Run the server only against repositories you trust, review tool requests, keep the working directory narrowly scoped, and never expose the stdio server or UI directly to an untrusted network.

Logs and `.mcp_data` may contain source snippets, prompts, diffs, or model responses. Treat them as sensitive local data.

## Current limitations

- No automated test suite or CI workflow is currently included.
- Semantic indexing and architecture signatures require external Gemini access.
- Static symbol and reference search is heuristic rather than language-server based.
- Repository limits such as maximum files and lines can omit relevant context.
- Security properties are not formally verified.

## Testing

There is currently no committed automated test suite. For a smoke check:

```bash
python -m compileall server.py services tools ui
PYTHONPATH=. python server.py
```

Then connect an MCP client and exercise read-only tools against a disposable repository before enabling patch or test execution.

## Roadmap

- Add deterministic unit tests for safeguards, patch parsing, and framework detection
- Add linting and test CI after a formatter and test runner are selected
- Make repository roots explicit per client session
- Add structured error responses and stronger audit-log controls

## Contributing

Open an issue describing the behavior and a minimal reproduction. Keep changes focused, add tests for deterministic behavior, run the smoke checks above, and document any new tool and its side effects. No license has been selected yet, so redistribution terms remain unspecified.
