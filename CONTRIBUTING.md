# Contributing

Before opening a pull request:

1. Create a focused branch and explain the user-facing behavior being changed.
2. Add tests for deterministic code where practical.
3. Run `python -m compileall server.py services tools ui`.
4. Never commit `.env`, `.mcp_data`, logs, credentials, or source from repositories used during local testing.
5. Document new MCP tools, their inputs, side effects, and security limitations.

Please keep pull requests small enough to review and include manual verification steps when automated coverage is unavailable.
