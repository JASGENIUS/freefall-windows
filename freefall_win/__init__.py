"""Freefall for Windows and Mac: a desktop client for the Freefall brain.

The app is a v1 protocol client: it captures the screen, shows what the brain
plans, and posts the mouse and keyboard input itself. The planner is either
the brain's own model (the ChatGPT plan through Codex) or Claude Code, which
drives this same client through Freefall's MCP server.
"""

# The version, in this one place. A push to main with a higher one becomes a release, and every installed Freefall
# updates itself to that (updates.py).
__version__ = "0.8.0"
CLIENT_NAME = f"freefall-windows-app/{__version__}"
