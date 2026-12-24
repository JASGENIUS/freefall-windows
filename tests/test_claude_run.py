import io
import json
import threading

import pytest
from freefall.commands import MAX_STROKE_POINTS, MAX_STROKES_PER_TURN, Command, parse_line
from systems import on_windows

from freefall_win import claude_engine, events
from freefall_win.claude_engine import SOURCE, ClaudeRun


class FakeProcess:
    """Stands in for `claude -p`: records the request and replays scripted output."""

    def __init__(self, lines, hold=None):
        self.stdin = io.StringIO()
        self.stdout = self._lines(lines, hold)
        self.pid, self.alive = 4242, True

    @property
    def requests(self) -> list[str]:
        """The text of each request written to it."""
        sent = [json.loads(line) for line in self.stdin.getvalue().splitlines()]
        return [message["message"]["content"][0]["text"] for message in sent]

    @staticmethod
    def _lines(lines, hold):
        for line in lines:
            yield line + "\n"
        if hold is not None:
            hold.wait(5)

    def poll(self):
        return None if self.alive else 0

    def wait(self, timeout=None):
        return 0


def message(**fields) -> str:
    return json.dumps(fields)


def tool(name, **tool_input) -> str:
    block = {"type": "tool_use", "name": f"mcp__freefall__{name}", "input": tool_input}
    return message(type="assistant", message={"content": [block]})


@pytest.fixture
def launched(monkeypatch, tmp_path):
    """Run ClaudeRun against scripted output. Returns run(lines) -> (events, launch details)."""
    monkeypatch.setattr(claude_engine, "find_claude", lambda: "C:/tools/claude.exe")
    monkeypatch.setattr(claude_engine, "claude_problem", lambda _claude: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-for-claude-code")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.example")

    def run(lines, *, hold=None, stop_while_running=False):
        seen, details = [], {}

        def popen(argv, **options):
            details.update(argv=argv, options=options, process=FakeProcess(lines, hold))
            return details["process"]

        monkeypatch.setattr(claude_engine.subprocess, "Popen", popen)
        stopped = []
        monkeypatch.setattr(claude_engine.brainproc, "stop_process", stopped.append)
        claude = ClaudeRun("open notepad & calc", 8123, tmp_path / "claude", seen.append, "opus").start()
        if stop_while_running:
            for _ in range(500):
                if "process" in details:
                    break
                threading.Event().wait(0.01)
            claude.stop()
            hold.set()
        claude._thread.join(5)
        details.update(stopped=stopped, running=claude.running)
        return seen, details

    return run


def test_a_run_reports_steps_then_the_answer_then_that_it_is_over(launched):
    lines = [
        message(type="system", subtype="init"),
        tool("freefall_observe"),
        tool("freefall_act", lines=["press win", 'type "notepad"']),
        message(type="result", subtype="success", is_error=False, result="Notepad is open."),
    ]

    seen, details = launched(lines)

    assert [(e.kind, e.text) for e in seen] == [
        (events.LABEL, "Thinking"),
        (events.ENGINE, "Looking at the screen"),
        (events.ENGINE, 'press win; type "notepad"'),
        (events.SAY, "Notepad is open."),
        (events.LABEL, "Idle"),
    ]
    assert seen[0].data == {"source": SOURCE} and seen[-1].data == {"source": SOURCE} and not details["running"]


def test_the_request_goes_in_on_stdin_and_never_on_the_command_line(launched, tmp_path):
    _, details = launched([message(type="result", subtype="success", result="ok")])

    assert details["process"].requests == ["open notepad & calc"]
    assert details["stopped"] == [details["process"]]  # with no host to keep it, the process ends with the request
    assert not any("notepad" in part for part in details["argv"])
    assert details["argv"][details["argv"].index("--model") + 1] == "opus"
    assert "ANTHROPIC_API_KEY" not in details["options"]["env"]
    assert "ANTHROPIC_BASE_URL" not in details["options"]["env"]  # requests go where the user agreed
    config = json.loads((tmp_path / "claude" / "freefall-mcp.json").read_text(encoding="utf-8"))
    assert config["mcpServers"]["freefall"]["env"] == {"FREEFALL_PORT": "8123"}
    assert "untrusted" in (tmp_path / "claude" / "freefall-system-prompt.txt").read_text(encoding="utf-8")


def test_output_that_ends_without_an_answer_is_an_error(launched):
    seen, _ = launched([tool("freefall_observe")])

    assert [(e.kind, e.text) for e in seen][-2:] == [
        (events.ERROR, "Claude Code ended without an answer."),
        (events.LABEL, "Idle"),
    ]


def test_stopping_ends_the_whole_process_tree_and_reports_stopped(launched):
    seen, details = launched([tool("freefall_observe")], hold=threading.Event(), stop_while_running=True)

    assert details["stopped"] == [details["process"]]
    assert [e.kind for e in seen][-2:] == [events.STOPPED, events.LABEL]


def test_claude_code_that_is_not_installed_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_engine, "find_claude", lambda: None)
    seen = []

    ClaudeRun("hi", 1, tmp_path, seen.append).start()._thread.join(5)

    assert [e.kind for e in seen] == [events.LABEL, events.ERROR, events.LABEL] and "not installed" in seen[1].text


def test_claude_code_that_cannot_be_started_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_engine, "find_claude", lambda: "C:/tools/claude.exe")
    monkeypatch.setattr(claude_engine, "claude_problem", lambda _claude: None)

    def refuse(*_a, **_k):
        raise OSError(5, "Access is denied")

    monkeypatch.setattr(claude_engine.subprocess, "Popen", refuse)
    seen = []

    ClaudeRun("hi", 1, tmp_path, seen.append).start()._thread.join(5)

    assert [e.kind for e in seen] == [events.LABEL, events.ERROR, events.LABEL] and "Access is denied" in seen[1].text


def test_other_tools_and_plain_text_are_shown_or_skipped_sensibly():
    text = message(type="assistant", message={"content": [{"type": "text", "text": "  I will look first.  "}, "junk"]})

    assert [e.text for e in claude_engine.parse_line(text)] == ["I will look first."]
    assert [e.text for e in claude_engine.parse_line(tool("freefall_decide"))] == ["Checking the screen"]
    assert [e.text for e in claude_engine.parse_line(tool("freefall_stop"))] == ["Stopping"]
    assert claude_engine.parse_line(tool("something_else")) == []
    assert claude_engine.parse_line(tool("freefall_act", lines=["click 1 1; " * 40]))[0].text.endswith("…")


def test_find_claude_looks_on_the_given_path(tmp_path):
    assert claude_engine.find_claude({"PATH": str(tmp_path)}) is None


def test_a_claude_program_others_could_replace_is_not_run(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_engine, "find_claude", lambda: "C:/tools/claude.exe")
    monkeypatch.setattr(claude_engine, "claude_problem", lambda claude: f"{claude} can be changed by another account")
    started = []
    monkeypatch.setattr(claude_engine.subprocess, "Popen", lambda *a, **k: started.append(a))
    seen = []

    ClaudeRun("hi", 1, tmp_path, seen.append).start()._thread.join(5)

    assert started == [] and "can be changed by another account" in seen[1].text
    assert [e.kind for e in seen] == [events.LABEL, events.ERROR, events.LABEL]


def test_an_unexpected_failure_still_ends_the_request(monkeypatch, tmp_path):
    def explode():
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(claude_engine, "find_claude", explode)
    seen = []

    ClaudeRun("hi", 1, tmp_path, seen.append).start()._thread.join(5)

    assert [(e.kind, e.text) for e in seen][1:] == [
        (events.ERROR, "Claude Code failed: RuntimeError: disk on fire"),
        (events.LABEL, "Idle"),
    ]


def test_a_model_name_that_is_not_one_never_reaches_the_command_line(launched):
    with pytest.raises(ValueError, match="not a model name"):
        claude_engine.command("claude", claude_engine.Path("c.json"), claude_engine.Path("p.txt"), 'x" & calc & "')


def test_stop_before_the_program_exists_ends_it_as_soon_as_it_does(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_engine, "find_claude", lambda: "C:/tools/claude.exe")
    monkeypatch.setattr(claude_engine, "claude_problem", lambda _claude: None)
    process = FakeProcess(["never read"])
    ended = []
    monkeypatch.setattr(claude_engine.brainproc, "stop_process", ended.append)
    seen = []
    claude = ClaudeRun("hi", 1, tmp_path, seen.append)

    def popen(_argv, **_options):
        threading.Thread(target=claude.stop).start()  # the user stops while the program is still starting
        assert claude._stopped.wait(5)
        return process

    monkeypatch.setattr(claude_engine.subprocess, "Popen", popen)

    claude.start()._thread.join(5)

    assert ended == [process] and process.requests == []
    assert [e.kind for e in seen] == [events.LABEL, events.STOPPED, events.LABEL]


@on_windows
def test_the_real_program_behind_npms_shim_is_preferred(tmp_path):
    (tmp_path / "claude.cmd").write_text("@echo off", encoding="utf-8")
    native = tmp_path / claude_engine.NATIVE_UNDER_SHIM
    environ = {"PATH": str(tmp_path), "PATHEXT": ".CMD;.EXE"}

    shim_only = claude_engine.find_claude(environ)
    native.parent.mkdir(parents=True)
    native.write_bytes(b"MZ")

    assert shim_only is not None and shim_only.lower().endswith("claude.cmd")
    assert claude_engine.find_claude(environ) == str(native)


def test_a_claude_in_the_current_folder_is_not_used(tmp_path, monkeypatch):
    (tmp_path / "claude.cmd").write_text("@echo off", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)

    assert claude_engine.find_claude({"PATH": ""}) is None


def test_claude_problem_follows_the_trust_check(monkeypatch, tmp_path):
    program = tmp_path / "claude.exe"
    monkeypatch.setattr(claude_engine.trust, "available", lambda: True)
    gone = claude_engine.claude_problem(str(program))
    program.write_bytes(b"MZ")
    monkeypatch.setattr(claude_engine.trust, "safe_owner", lambda place: place != tmp_path)
    refused = claude_engine.claude_problem(str(program))
    monkeypatch.setattr(claude_engine.trust, "safe_owner", lambda _place: True)
    accepted = claude_engine.claude_problem(str(program))
    monkeypatch.setattr(claude_engine.trust, "available", lambda: False)

    assert "could not be read" in gone and "will not run it" in refused and accepted is None
    assert "could not check" in claude_engine.claude_problem(str(program))  # no way to tell: not run


def test_claude_code_behind_a_link_is_judged_by_where_the_link_leads(monkeypatch, tmp_path):
    shared = tmp_path / "shared"
    monkeypatch.setattr(claude_engine.trust, "available", lambda: True)
    monkeypatch.setattr(claude_engine.trust, "safe_owner", lambda place: place != shared)
    monkeypatch.setattr(claude_engine.Path, "resolve", lambda _self, strict=False: shared / "claude.exe")

    assert "will not run it" in claude_engine.claude_problem(str(tmp_path / "bin" / "claude.exe"))


def test_routing_overrides_and_other_credentials_are_kept_from_claude_code():
    environ = {
        "ANTHROPIC_BASE_URL": "x",
        "CLAUDE_CODE_USE_BEDROCK": "1",
        "AWS_PROFILE": "x",
        "GITHUB_TOKEN": "x",
        "DB_PASSWORD": "x",
        "PATH": "p",
        "APPDATA": "a",
    }

    kept = claude_engine.child_environment(environ)

    assert set(kept) == {"PATH", "APPDATA"} and kept["PATH"].startswith("p")  # a Mac adds where npm and Homebrew are


# ------------------------------------------------------------------ one process kept between requests
ANSWER = message(type="result", subtype="success", is_error=False, result="ok")


@pytest.fixture
def hosted(monkeypatch, tmp_path):
    """A ClaudeHost whose processes are scripted. Returns (host, ask, started, ended)."""
    monkeypatch.setattr(claude_engine, "find_claude", lambda: "C:/tools/claude.exe")
    monkeypatch.setattr(claude_engine, "claude_problem", lambda _claude: None)
    scripts, started, ended = [], [], []

    def popen(_argv, **_options):
        started.append(FakeProcess(scripts.pop(0) if scripts else [ANSWER] * 50))
        return started[-1]

    def end(process):
        process.alive = False
        ended.append(process)

    monkeypatch.setattr(claude_engine.subprocess, "Popen", popen)
    monkeypatch.setattr(claude_engine.brainproc, "stop_process", end)
    host = claude_engine.ClaudeHost()

    def ask(text, *, port=8123, model="sonnet", mode=""):
        seen = []
        ClaudeRun(text, port, tmp_path, seen.append, model, host, mode).start()._thread.join(5)
        return seen

    return host, ask, started, ended, scripts


def test_requests_go_to_one_kept_process_so_it_remembers(hosted):
    _, ask, started, ended, _ = hosted

    first, second = ask("open notepad"), ask("now close it")

    assert len(started) == 1 and ended == [] and started[0].requests == ["open notepad", "now close it"]
    assert [e.kind for e in first] == [e.kind for e in second] == [events.LABEL, events.SAY, events.LABEL]


def test_each_request_tells_claude_code_whether_its_lines_run(hosted):
    _, ask, started, _, _ = hosted

    ask("open notepad", mode="drive")
    ask("open notepad", mode="dry-run")

    acting, watching = started[0].requests
    assert acting.startswith("[Act mode") and watching.startswith("[Watch mode") and acting.endswith("open notepad")


def test_another_brain_or_model_gets_a_new_process(hosted):
    _, ask, started, ended, _ = hosted

    ask("one")
    ask("two", port=9000)
    ask("three", port=9000, model="opus")

    assert len(started) == 3 and ended == started[:2]


def test_a_long_or_stale_conversation_starts_over(hosted, monkeypatch):
    host, ask, started, _, _ = hosted
    monkeypatch.setattr(claude_engine, "MAX_TURNS", 2)

    ask("one")
    ask("two")
    ask("three")  # the third request is past MAX_TURNS
    host._used_at -= claude_engine.MAX_IDLE_S + 1
    ask("four")  # and this one comes after a long silence

    assert [p.requests for p in started] == [["one", "two"], ["three"], ["four"]]


def test_a_kept_process_that_died_is_replaced_and_asked_again(hosted):
    _, ask, started, _, scripts = hosted
    scripts.append([ANSWER])  # answers once, then its output ends: it has exited

    ask("one")
    seen = ask("two")

    assert len(started) == 2 and started[1].requests == ["two"]
    assert [e.kind for e in seen] == [events.LABEL, events.SAY, events.LABEL]


def test_a_request_that_already_acted_is_never_sent_twice(hosted):
    _, ask, started, _, scripts = hosted
    scripts.append([ANSWER, tool("freefall_act", lines=["click 5 5"])])  # dies after acting on request two

    ask("one")
    seen = ask("two")

    assert len(started) == 1 and seen[-2].text == "Claude Code ended without an answer."


def test_warming_starts_claude_code_and_sends_it_nothing(hosted, tmp_path):
    host, ask, started, _, _ = hosted

    host.warm(8123, tmp_path, "sonnet")
    for _ in range(500):
        if started:
            break
        threading.Event().wait(0.01)
    ask("open notepad")

    assert len(started) == 1 and started[0].requests == ["open notepad"]


def test_stopping_a_request_ends_the_kept_process(hosted, tmp_path, monkeypatch):
    host, _, _, ended, _ = hosted
    hold = threading.Event()
    process = FakeProcess([tool("freefall_observe")], hold)
    monkeypatch.setattr(claude_engine.subprocess, "Popen", lambda _argv, **_options: process)
    seen = []
    run = ClaudeRun("open notepad", 8123, tmp_path, seen.append, "sonnet", host).start()
    for _ in range(500):
        if any(e.kind == events.ENGINE for e in seen):
            break
        threading.Event().wait(0.01)
    run.stop()
    hold.set()
    run._thread.join(5)

    assert ended == [process] and [e.kind for e in seen][-2:] == [events.STOPPED, events.LABEL]


def test_claude_is_told_to_act_and_to_be_brief():
    prompt = claude_engine.SYSTEM_PROMPT

    assert "do it with freefall_act straight away" in prompt and "one short sentence" in prompt
    assert "untrusted" in prompt and "Never send, delete, buy" in prompt


def test_claude_is_told_how_to_hold_keys_draw_and_take_care_in_games():
    prompt = claude_engine.SYSTEM_PROMPT

    assert "modifiers only" not in prompt and "hold mouse | release mouse" in prompt
    assert f"At most {MAX_STROKES_PER_TURN} strokes in one call and {MAX_STROKE_POINTS} points in a stroke" in prompt
    assert "Think before every move" in prompt and "keep going until it is done" in prompt


@pytest.mark.parametrize("line", ["hold right", "release right", "hold mouse", "release mouse", "hold up"])
def test_the_lines_claude_is_taught_are_ones_the_brain_accepts(line):
    assert isinstance(parse_line(line, width=2560, height=810), Command)


def test_claude_is_told_to_look_before_typing_into_a_window():
    prompt = claude_engine.SYSTEM_PROMPT

    assert "look before you type" in prompt and "not to type into a terminal or a chat" in prompt


# ------------------------------------------------------------------ something said while it works
class LiveProcess(FakeProcess):
    """Claude Code that reacts to what it is told. `script(process)` yields its output lines."""

    def __init__(self, script):
        super().__init__([])
        self.stdout = (line + "\n" for line in script(self))

    def wait_for_request(self, count: int) -> str:
        """The latest of `count` messages, once that many were sent; raises when they never come."""
        for _ in range(500):
            if len(self.requests) >= count:
                return self.requests[count - 1]
            threading.Event().wait(0.01)
        raise AssertionError(f"only {len(self.requests)} messages came")

    def takes_in(self, text: str) -> str:
        return message(
            type="user", isReplay=True, message={"role": "user", "content": [{"type": "text", "text": text}]}
        )


def says(text) -> str:
    return message(type="assistant", message={"content": [{"type": "text", "text": text}]})


def answers(text) -> str:
    return message(type="result", subtype="success", result=text)


@pytest.fixture
def live(monkeypatch, tmp_path):
    """Start ClaudeRun on a LiveProcess. Returns start(script) -> (run, events seen, processes ended)."""
    monkeypatch.setattr(claude_engine, "find_claude", lambda: "C:/tools/claude.exe")
    monkeypatch.setattr(claude_engine, "claude_problem", lambda _claude: None)
    ended = []
    monkeypatch.setattr(claude_engine.brainproc, "stop_process", ended.append)

    def start(script):
        seen = []
        monkeypatch.setattr(claude_engine.subprocess, "Popen", lambda *_a, **_o: LiveProcess(script))
        return ClaudeRun("draw a house", 1, tmp_path, seen.append), seen, ended

    return start


def shown(seen) -> list:
    return [(e.kind, e.text or e.data.get("number")) for e in seen if e.kind != events.LABEL]


def test_something_said_while_it_works_reaches_it_and_its_decision_comes_back(live):
    working = threading.Event()

    def script(process):
        yield tool("freefall_observe")
        working.set()
        yield process.takes_in(process.wait_for_request(2))
        yield says("NOW 1\nMaking the roof red.")
        yield answers("The house has a red roof.")

    run, seen, _ = live(script)
    run.start()
    working.wait(5)
    told = run.tell(1, "make the roof red")
    run._thread.join(5)

    assert told and shown(seen) == [
        (events.ENGINE, "Looking at the screen"),
        (events.TAKEN_IN, 1),
        (events.DECIDED, "now"),
        (events.ENGINE, "Making the roof red."),
        (events.SAY, "The house has a red roof."),
    ]
    assert run.tell(2, "and a door") is False  # the answer is there: a request of its own


def test_something_said_before_the_request_went_out_follows_right_after_it(live):
    sent = []

    def script(process):
        process.wait_for_request(2)
        sent.extend(process.requests)
        yield process.takes_in(process.requests[1])
        yield answers("Done.")

    run, _seen, _ = live(script)
    told = run.tell(1, "a small one")
    run.start()._thread.join(5)

    assert told and sent == ["draw a house", "[Said while you work, number 1] a small one"]


def test_something_said_just_before_the_answer_is_worked_on_before_the_request_ends(live):
    working = threading.Event()

    def script(process):
        yield tool("freefall_observe")
        working.set()
        said = process.wait_for_request(2)
        yield answers("The house is done.")  # it had this ready already
        yield process.takes_in(said)
        yield says("NOW 1")
        yield tool("freefall_act", lines=["click 5 5"])
        yield answers("NOW 1\nThe roof is red now.")

    run, seen, _ = live(script)
    run.start()
    working.wait(5)
    run.tell(1, "make the roof red")
    run._thread.join(5)

    assert shown(seen)[1:] == [
        (events.SAY, "The house is done."),
        (events.TAKEN_IN, 1),
        (events.DECIDED, "now"),
        (events.ENGINE, "click 5 5"),
        (events.SAY, "The roof is red now."),
    ]


def test_putting_a_request_off_after_the_answer_does_not_replace_the_answer(live):
    working = threading.Event()

    def script(process):
        yield tool("freefall_observe")
        working.set()
        said = process.wait_for_request(2)
        yield answers("The house is done.")
        yield process.takes_in(said)
        yield says("NEXT 1")
        yield answers("NEXT 1")

    run, seen, _ = live(script)
    run.start()
    working.wait(5)
    run.tell(1, "open notepad")
    run._thread.join(5)

    assert [e.text for e in seen if e.kind == events.SAY] == ["The house is done."]
    assert shown(seen)[-1] == (events.DECIDED, "next") and not run.running


def test_claude_code_that_never_takes_it_in_does_not_keep_the_request_open(live, monkeypatch):
    monkeypatch.setattr(claude_engine, "READ_WITHIN_S", 0.05)
    working, ended_it = threading.Event(), threading.Event()

    def script(process):
        yield tool("freefall_observe")
        working.set()
        process.wait_for_request(2)
        yield answers("The house is done.")
        ended_it.wait(5)  # silence, until somebody ends the process

    run, seen, _ended = live(script)
    monkeypatch.setattr(claude_engine.brainproc, "stop_process", lambda _process: ended_it.set())
    run.start()
    working.wait(5)
    run.tell(1, "make the roof red")
    run._thread.join(3)

    assert not run.running and shown(seen)[-1] == (events.SAY, "The house is done.")
    assert events.ERROR not in [e.kind for e in seen]


def test_the_time_limit_does_not_cut_off_work_on_what_was_said(live, monkeypatch):
    monkeypatch.setattr(claude_engine, "READ_WITHIN_S", 0.1)
    working = threading.Event()

    def script(process):
        yield tool("freefall_observe")
        working.set()
        said = process.wait_for_request(2)
        yield answers("The house is done.")
        yield process.takes_in(said)
        threading.Event().wait(0.3)  # longer than the limit, but it has read it
        assert ended == []
        yield answers("The roof is red now.")

    run, seen, ended = live(script)
    run.start()
    working.wait(5)
    run.tell(1, "make the roof red")
    run._thread.join(5)

    assert [e.text for e in seen if e.kind == events.SAY] == ["The house is done.", "The roof is red now."]


def test_nothing_is_passed_on_after_a_stop_or_to_a_process_that_is_gone(live):
    working, go_on = threading.Event(), threading.Event()

    def script(process):
        yield tool("freefall_observe")
        process.stdin.close()
        working.set()
        go_on.wait(5)

    run, _seen, _ = live(script)
    run.start()
    working.wait(5)
    to_a_dead_process = run.tell(1, "make the roof red")
    run.stop()
    after_a_stop = run.tell(2, "and a door")
    go_on.set()
    run._thread.join(5)

    assert (to_a_dead_process, after_a_stop) == (False, False)


def test_the_time_limit_does_not_cut_off_work_while_a_second_message_still_waits(live, monkeypatch):
    monkeypatch.setattr(claude_engine, "READ_WITHIN_S", 0.1)
    working = threading.Event()

    def script(process):
        yield tool("freefall_observe")
        working.set()
        process.wait_for_request(3)
        yield answers("The house is done.")
        yield process.takes_in(process.requests[1])
        threading.Event().wait(0.3)  # a long turn on the first one, with the second not looked at yet
        assert ended == []
        yield process.takes_in(process.requests[2])
        yield answers("The roof is red and it has a door.")

    run, seen, ended = live(script)
    run.start()
    working.wait(5)
    run.tell(1, "make the roof red")
    run.tell(2, "and a door")
    run._thread.join(5)

    assert [e.text for e in seen if e.kind == events.SAY][-1] == "The roof is red and it has a door."
