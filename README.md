# Freefall for Windows

Say or type what you want done, and it uses your PC to do it. "Open Notepad and write a shopping list." "Find the cheapest flight on this page." "Draw a house in Paint."

![The prompt bar, the status card while it works, and the card when it is done](docs/windows.png)

It runs on a subscription you already have, Claude Code or a ChatGPT plan, so it needs no API key. Requests count towards that plan's usual limits. Speech is turned into text on your own PC.

This is a Windows app for [Freefall](https://github.com/walidboulanouar/freefall), the open-source screen agent. Freefall has a Mac app and an experimental Windows console version; this adds the tray app, the pointer, voice and real mouse and keyboard control on Windows. It is an independent project, not made or endorsed by the Freefall authors, OpenAI or Anthropic.

> **It really uses your computer.** In Act mode it clicks and types in whatever is open, and it can make mistakes. Start in Watch mode, which only shows what it would do. Press Esc twice to stop it at any time.

## What you need

- Windows 11. Windows 10 version 2004 or later should work, but has not been tried.
- One of these, installed and signed in:
  - [Claude Code](https://claude.com/claude-code) with a Claude plan
  - the [Codex CLI](https://developers.openai.com/codex/cli) with a ChatGPT plan
- [uv](https://docs.astral.sh/uv/), which installs Freefall and the right Python for it: `winget install astral-sh.uv`

A graphics card with 4 GB or more makes speech faster and more accurate. It is not required.

## Install

### Let your agent do it

Paste this into Claude Code, Codex or another agent that can run commands on your PC:

```text
Install Freefall for Windows on this PC for me.

Download https://raw.githubusercontent.com/JASGENIUS/freefall-windows/main/AGENTS.md and read the whole file, not a summary. Then follow its section "Install it for someone", step by step. Ask me where it says to ask me, and leave to me what it says to leave to me. When you're done, tell me what you installed, how I start it and how I stop it.
```

[AGENTS.md](AGENTS.md) is what it will read. It asks you before it installs anything else or downloads a speech model, and it doesn't turn on mouse and keyboard control.

### Do it yourself

In PowerShell:

```powershell
uv tool install --python 3.13 "freefall-win @ https://github.com/JASGENIUS/freefall-windows/archive/refs/heads/main.zip"
uv tool update-shell
```

Open a new PowerShell window, then:

```powershell
freefall-win-setup
```

Setup finds your planner, asks which speech model you want, and adds Freefall to the Start menu. `freefall-win-setup --check` shows what it would find, and changes nothing. To update, quit Freefall and run the first command again with `--reinstall` added. To remove it, run `uv tool uninstall freefall-win`; your settings (`%APPDATA%\Freefall`) and speech models (`%USERPROFILE%\.freefall\models`) stay until you delete them.

## Using it

Open **Freefall for Windows** from the Start menu. It lives next to the clock.

| Do this | To |
|---|---|
| Tap Ctrl+Space | open the prompt bar and type a request |
| Hold Ctrl+Space | talk; let go to send. With Claude Code also while it works |
| Say "Freefall, open Notepad" | ask without a key, with **Always listening** on in the tray menu |
| Press Esc twice | stop it at once |
| Tap Ctrl+Space while it works | stop it |

**Watch** and **Act** are the two modes. Watch is the default: Freefall plans each step and shows it, and touches nothing. Act uses the real mouse and keyboard. It asks you once before turning on.

**Your mouse stays yours.** Freefall has its own blue pointer. Windows has only one real pointer and a click has to happen under it, so for each click yours jumps to the target for a moment and comes straight back.

**It waits for you.** With Claude Code, clicking or typing in Act mode while Freefall works pauses it. Clicks on Freefall's own windows don't count. When you have left the mouse buttons and keyboard alone for a second and a half, it looks at the screen again and carries on. If you are still busy after two minutes, it stops. With a ChatGPT plan, your click or key press stops the task.

## What it sees and who gets it

- Between requests, Freefall takes no pictures of your screen. It takes one each time it starts or changes mode, for its own brain on your PC. That one goes nowhere else.
- While it works on a request, pictures of the screen and your request go to the planner you chose: Anthropic through your Claude Code, or OpenAI through your Codex CLI. Freefall asks before the first time. It sends them nowhere else.
- What you say is turned into text on your PC. With **Always listening** on, nothing you say is sent until someone says the wake word. From then until "goodbye", every sentence said in the room is a request and goes to the planner with pictures of the screen.
- `app.log` records what kind of thing happened and when. It leaves out what you said, what was typed and what was on screen. `"transcript": true` in the settings keeps the words too, in a separate file, for finding out what went wrong.

### Limits you should know

- Text on the screen can try to give the planner orders. It is told to ignore them, and a safety gate checks each step, but neither is a guarantee. Don't let it work unattended on pages you don't trust, or where it is signed in to something important.
- **Ask before risky steps** is on by default, so in Act mode it asks before most typing and Enter presses. Turn it off in the tray menu if you accept the risk. It still asks before closing an app or window.
- During a spoken conversation Freefall can't tell you from someone else in the room or from a video. Say "goodbye" before you take a call.
- It can't act in windows that run as administrator, or on the lock screen.

## Voice

`freefall-win-setup` offers two speech models:

| Model | Download | Runs on | Time per sentence |
|---|---|---|---|
| `whisper:turbo-gpu` | 1.6 GB | graphics card, about 2.4 GB of its memory | 0.4 to 0.8 s on an RTX 3070 Ti laptop |
| `whisper:small` | 250 MB | processor | 1 to 2.3 s on the same laptop |

If the graphics card can't be used, Freefall switches to `whisper:small` when that is installed, and says so in `app.log`.

With **Always listening** on:

- Start with the wake word: "Freefall, search for movie tickets". After that, everything you say is a request until you end the conversation.
- "Stop" stops the current task. "Goodbye" or "turn off" ends the conversation.
- You can talk to it while it works, with Always listening or by holding Ctrl+Space. Claude Code decides what you meant. "No, make it a boat" changes the task it is on, and steps it had planned before you spoke don't run. "Then open Notepad" waits until the task is done. Up to 5 requests wait, in the order you said them. "Never mind the Notepad thing" takes one out, and "stop" ends the task and empties the queue. The card shows what it decided: `changing`, `next`, `called off` or `left out`.
- With the ChatGPT plan, everything you say while it works waits for its turn, because that planner takes nothing in during a task. Holding Ctrl+Space stops the task there.
- Speech is set to English (`SPEECH_LANGUAGE` in `voice.py`).

## Settings

The tray menu has the planner, the mode, which display to use, asking before risky steps, and always listening. The rest is in `%APPDATA%\Freefall\settings.json`; restart Freefall after changing it.

| Setting | Default | What it is |
|---|---|---|
| `hotkey` | `ctrl+space` | the shortcut |
| `wake_word` | `freefall` | 4 to 24 letters and spaces |
| `claude_model` | `sonnet` | the model Claude Code plans with |
| `speech_model` | set by setup | `whisper:turbo-gpu` or `whisper:small` |
| `transcript` | `false` | keep requests, steps and answers in `transcript.log` |

Logs are in `%LOCALAPPDATA%\Freefall\logs`.

**Display.** "The display the pointer is on" is the default. "All displays" gives the planner every monitor as one wide picture. One display is sharper for the planner and lighter on the PC.

## If something is wrong

- **Nothing happens on Ctrl+Space.** Another program has the shortcut. Change `hotkey`, or click the tray icon.
- **"Claude Code is not installed" or no Codex.** Run `freefall-win-setup` to see what it finds. Codex has to be the real `codex.exe`; an npm install only has a script, which Freefall won't run.
- **It says another account can change Claude Code or Codex.** Freefall refuses a planner that another user on the PC could replace. Install it for your own user.
- **It doesn't react to your voice.** Set `"transcript": true`, say a request and read `transcript.log`. No new line means the microphone heard nothing.

## How it works

Freefall's own brain runs as a local process. Its code is the original; when it starts, this app swaps in a Windows version of its check on who can replace the Codex program, because the original only works on Mac and Linux. The app is the brain's client: it takes the pictures, posts the input, and shows what is going on.

With a ChatGPT plan, the brain plans through the Codex CLI. The brain refuses to use a Claude plan that way, and this app leaves that refusal in place. With Claude Code it works the other way round: your own signed-in `claude` does the planning and drives Freefall through its MCP tools. The app never reads your sign-in, and it doesn't pass on environment variables that are named like keys, tokens or passwords. Either way, each step goes through Freefall's safety gate.

| File | What it does |
|---|---|
| `controller.py` | connects planners, session and windows |
| `speech_control.py` | what you say, by shortcut or always listening, and what becomes of it |
| `session.py` | the client session: pictures out, steps in, real input |
| `screen.py` | when pictures are taken, and when a wait can end early |
| `pause.py`, `pointer_loan.py` | staying out of the user's way |
| `claude_engine.py` | runs Claude Code as the planner |
| `steering.py` | what you say while it works: change the task, or wait in the queue |
| `brain.py`, `brainproc.py` | start and stop the brain |
| `codex_win.py`, `trust_win.py` | who may replace the planner's program |
| `voice.py`, `gpu_speech.py`, `name_hint.py` | microphone and speech |
| `ui/` | prompt bar, status card, pointer, tray icon |

## Developing

```powershell
git clone https://github.com/JASGENIUS/freefall-windows
cd freefall-windows
uv sync --python 3.13
uv run freefall-win
uv run pytest
uv run ruff check .
```

The tests use stand-ins for the screen, mouse, keyboard and microphone, so they are safe to run while you work. `scripts/` has checks against a real brain; `smoke_pause.py` touches nothing, `smoke_steer.py` talks to a running task on a drawn screen (it touches nothing either, and uses a little of your Claude plan), `smoke_drive.py` moves the mouse once.

## Licence

[MIT](LICENSE). [THIRD_PARTY.md](THIRD_PARTY.md) lists what it builds on. Freefall is by [its contributors](https://github.com/walidboulanouar/freefall), also MIT.
