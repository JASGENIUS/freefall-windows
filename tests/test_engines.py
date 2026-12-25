import json
from pathlib import Path

import pytest

from freefall_win import brainproc, claude_engine, events

SECRETS = {"OPENAI_API_KEY": "a", "ANTHROPIC_API_KEY": "b", "openrouter_api_key": "c", "GITHUB_ACCESS_TOKEN": "d"}


def test_the_brain_gets_no_api_keys_but_gets_its_owner_token_and_port():
    env = brainproc.child_environment(SECRETS | {"PATH": "p"}, "tok", 8123)

    assert not set(SECRETS) & set(env)
    assert env["PATH"] == "p" and env[brainproc.OWNER_TOKEN_ENV] == "tok" and env["FREEFALL_PORT"] == "8123"


def test_the_brain_is_started_on_loopback_with_only_named_hosted_services():
    argv = brainproc.serve_command("py", 8123, brainproc.BrainSpec("chatgpt:"))

    assert argv[argv.index("--host") + 1] == "127.0.0.1"
    assert argv[argv.index("--provider") + 1] == "chatgpt:" and argv[argv.index("--decider") + 1] == "local"
    assert "--only-named-hosted" in argv and "--stt" not in argv


def test_free_port_returns_a_usable_port():
    assert 1024 < brainproc.free_port() < 65536


def test_claude_code_gets_no_api_keys_so_it_uses_its_own_sign_in():
    env = claude_engine.child_environment(SECRETS | {"ANTHROPIC_AUTH_TOKEN": "x", "USERPROFILE": "u"})

    assert set(env) - {"PATH"} == {"USERPROFILE"}  # a Mac adds where npm and Homebrew are


def test_the_request_text_is_never_on_claude_codes_command_line():
    argv = claude_engine.command("claude.cmd", Path("mcp.json"), Path("prompt.txt"))

    assert "-p" in argv and "--strict-mcp-config" in argv
    assert argv[argv.index("--tools") + 1] == ""
    assert not any(c in "".join(argv) for c in '&|<>^"%')


def test_claude_code_may_call_freefall_tools_but_not_run_task():
    argv = claude_engine.command("claude", Path("mcp.json"), Path("prompt.txt"))
    allowed = argv[argv.index("--allowedTools") + 1].split(",")

    assert "mcp__freefall__freefall_act" in allowed and "mcp__freefall__freefall_observe" in allowed
    assert all("run_task" not in tool for tool in allowed)


def test_mcp_config_points_the_server_at_this_apps_brain():
    server = claude_engine.mcp_config("py", 8123)["mcpServers"]["freefall"]

    assert server["command"] == "py" and server["args"][-1] == "mcp" and server["env"] == {"FREEFALL_PORT": "8123"}


def stream(**message):
    return claude_engine.parse_line(json.dumps(message))


def tool_use(name, tool_input):
    block = {"type": "tool_use", "name": f"mcp__freefall__{name}", "input": tool_input}
    return stream(type="assistant", message={"content": [block]})


def test_an_observe_call_is_shown_as_looking_at_the_screen():
    assert [e.text for e in tool_use("freefall_observe", {})] == ["Looking at the screen"]


def test_an_act_call_shows_its_lines():
    (event,) = tool_use("freefall_act", {"lines": ["press win", 'type "notepad"']})

    assert event.kind == events.ENGINE and event.text == 'press win; type "notepad"'
    assert event.data == {"lines": ("press win", 'type "notepad"')}


def test_a_successful_result_becomes_the_answer():
    (event,) = stream(type="result", subtype="success", is_error=False, result="All done.")

    assert (event.kind, event.text) == (events.SAY, "All done.")


def test_a_failed_result_becomes_an_error():
    (event,) = stream(type="result", subtype="error_max_turns", is_error=True, result="")

    assert event.kind == events.ERROR and event.text


@pytest.mark.parametrize("line", ["", "not json", "[1]", '{"type": "system", "subtype": "init"}'])
def test_lines_that_are_not_for_the_user_give_no_events(line):
    assert claude_engine.parse_line(line) == []


def test_the_brain_gets_none_of_the_users_other_credentials_either():
    environ = {"GITHUB_TOKEN": "x", "HF_TOKEN": "x", "AWS_SECRET_ACCESS_KEY": "x", "DATABASE_URL": "x", "TEMP": "t"}
    environ |= dict.fromkeys(("AWS_ACCESS_KEY_ID", "PGPASSWORD", "MYSQL_PWD", "GH_PAT", "SMTP_PASS"), "x")

    env = brainproc.child_environment(environ, "tok", 1)

    assert set(env) == {"TEMP", brainproc.OWNER_TOKEN_ENV, "FREEFALL_PORT", "FREEFALL_EXIT_WITH_APP"}


def test_claude_code_is_refused_the_tools_that_would_bypass_claude():
    argv = claude_engine.command("claude", Path("mcp.json"), Path("prompt.txt"))
    refused = argv[argv.index("--disallowedTools") + 1].split(",")

    assert "mcp__freefall__freefall_run_task" in refused and "mcp__freefall__freefall_set_mode" in refused
