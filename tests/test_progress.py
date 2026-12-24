import pytest

from freefall_win.progress import LOOK, Progress, step_words


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("click 5 5", "Clicking"),
        ("double 5 5", "Double-clicking"),
        ('type "my password"', "Typing"),
        ("press ctrl+shift+t", "Pressing Ctrl+Shift+T"),
        ("hold right", "Holding Right"),
        ("wait 5000", "Waiting for the screen"),
        ('open "Google Chrome"', "Opening Google Chrome"),
        ('open "https://example.com/?q=private"', "Opening a page"),
        ("wait 300", ""),  # over before it can be read
        (LOOK, "Looking at the screen"),
        ("release right", ""),
        ("press", ""),
        ("", ""),
    ],
)
def test_a_step_has_plain_words_and_never_what_is_typed(line, words):
    assert step_words(line) == words


def test_it_names_the_line_that_runs_now_not_the_one_before_it():
    progress, now = Progress(), []

    progress.announce(["click 1 1", "wait 300", "press return"])
    now.append(progress.now)
    for line in ("click 1 1", "wait 300", "press return"):
        progress.ran(line, ok=True)
        now.append(progress.now)

    assert now == ["click 1 1", "wait 300", "press return", "press return"] and progress.steps == 2


def test_a_look_asked_for_with_the_lines_comes_after_them():
    progress = Progress()

    progress.announce(["click 1 1"])
    progress.look()
    during = progress.now
    progress.ran("click 1 1", ok=True)

    assert (during, progress.now) == ("click 1 1", LOOK)


def test_lines_nobody_announced_and_steps_that_failed_are_followed_too():
    progress = Progress()

    progress.ran("click 1 1", ok=False)  # the ChatGPT planner does not say what comes
    alone = progress.now, progress.steps
    progress.announce(["press win", "click 2 2", "click 3 3"])
    progress.ran("click 2 2", ok=True)  # the news of the first one came late

    assert alone == ("click 1 1", 0) and progress.now == "click 3 3"
