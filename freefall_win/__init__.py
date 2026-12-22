"""Freefall for Windows: a desktop client for the Freefall brain.

The app is a v1 protocol client: it captures the screen, shows what the brain
plans, and posts the mouse and keyboard input itself. The planner is either
the brain's own model (the ChatGPT plan through Codex) or Claude Code, which
drives this same client through Freefall's MCP server.
"""

__version__ = "0.1.0"
CLIENT_NAME = f"freefall-windows-app/{__version__}"
