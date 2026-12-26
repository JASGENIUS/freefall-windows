# Freefall for Windows and Mac

Say or type what you want done, and it uses your PC or Mac to do it. "Open Notepad and write a shopping list." "Find the cheapest flight on this page." "Draw a house in Paint."

![The prompt bar, and the card while it works, when it asks something and when it is done](docs/windows.png)

It runs on a subscription you already have, Claude Code or a ChatGPT plan, and requests count towards that plan's usual limits. Without one, use an API key from Gemini (there are free ones), OpenRouter, NVIDIA NIM, OpenAI, Anthropic, DeepSeek or Vercel. Speech is turned into text on your own computer.

This is an app for [Freefall](https://github.com/walidboulanouar/freefall), the open-source screen agent. Freefall has a Mac app of its own and an experimental Windows console version. This one is the same on both systems: a tray or menu bar app with its own pointer, voice, your phone as a walkie-talkie, and real mouse and keyboard control. It is an independent project, not made or endorsed by the Freefall authors, OpenAI or Anthropic.

> **It really uses your computer.** In Act mode it clicks and types in whatever is open, and it can make mistakes. Start in Watch mode, which only shows what it would do. Press Esc twice to stop it at any time.

## What you need

- Windows 11, or a Mac with Apple silicon and macOS 14 or later: see [On a Mac](#on-a-mac). Windows 10 version 2004 or later should work, but has not been tried.
- One of these to plan with:
  - [Claude Code](https://claude.com/claude-code), signed in with a Claude plan
  - the [Codex CLI](https://developers.openai.com/codex/cli), signed in with a ChatGPT plan
  - [an API key](#planning-with-an-api-key)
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

Setup finds your planner, asks which speech model you want, and adds Freefall to the Start menu. `freefall-win-setup --check` shows what it would find, and changes nothing. To remove Freefall, quit it and run `uv tool uninstall freefall-win`; your settings (`%APPDATA%\Freefall`), logs (`%LOCALAPPDATA%\Freefall`) and speech models (`%USERPROFILE%\.freefall\models`) stay until you delete them.

### Updating

Freefall updates itself. It looks for a new version soon after it starts and then once an hour, downloads it beside the one you are using, and tries it out there. Once nothing has been running for a minute, it closes, puts the new version in place and opens again. A task, an open question or a spoken conversation you haven't ended holds that off. If the new version doesn't start on your PC, the old one comes back.

The tray menu shows the version you have, **Check for updates**, and **Update automatically**. With that switched off, Freefall asks GitHub nothing by itself. **Check for updates** still works, and then offers the new version in the same place in the menu.

Versions before 0.3.0 can't do this. Quit Freefall and run this once:

```powershell
uv tool install --reinstall --python 3.13 "freefall-win @ https://github.com/JASGENIUS/freefall-windows/archive/refs/heads/main.zip"
```

A copy that runs from a source folder is never installed over. It restarts by itself when a new version is out and the folder already has it.

## Using it

Open **Freefall for Windows** from the Start menu. It lives next to the clock.

| Do this | To |
|---|---|
| Tap Ctrl+Space | open the prompt bar and type a request |
| Hold Ctrl+Space | talk once the bars move; let go to send. With Claude Code also while it works |
| Say "Freefall, open Notepad" | ask without a key, with **Always listening** on in the tray menu |
| Press Esc twice | stop it at once |
| Tap Ctrl+Space while it works | stop it |

**Watch** and **Act** are the two modes. Watch is the default: Freefall plans each step and shows it, and touches nothing. Act uses the real mouse and keyboard. It asks you once before turning on.

**Your mouse stays yours.** Freefall has its own pointer, a small parachute that points with the tip of its lines. Pick another shape or colour under **Pointer** in the settings. Windows has only one real pointer and a click has to happen under it, so for each click yours jumps to the target for a moment and comes straight back.

**The parachute on the card says whose turn it is.** Yellow: it waits for you. Red: something went wrong. Otherwise it has the colour of the text. Each mark under the words is a step it has done. The windows follow Windows' light or dark mode.

**It waits for you.** With Claude Code, clicking or typing in Act mode while Freefall works pauses it. Clicks on Freefall's own windows don't count. When you have left the mouse buttons and keyboard alone for a second and a half, it looks at the screen again and carries on. If you are still busy after two minutes, it stops. With any other planner, your click or key press stops the task.

## On a Mac

It is the same Freefall, in the menu bar at the top of the screen. In Terminal:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
~/.local/bin/uv tool install --managed-python --python 3.13 "freefall-win @ https://github.com/JASGENIUS/freefall-windows/archive/refs/heads/main.zip"
~/.local/bin/freefall-win-setup
```

The first line installs [uv](https://docs.astral.sh/uv/); leave it out if you have it. Setup finds your planner, asks which speech model you want, and puts **Freefall for Mac** in the Applications folder of your own user.

**Permissions.** macOS lets no program see the screen or use the mouse until you say so. The first time, Freefall opens its **Permissions** page, with a button for each:

| Permission | What for |
|---|---|
| Screen Recording | seeing what is on the screen. macOS closes Freefall once after this: open it again |
| Accessibility | the mouse and keyboard, in Act mode, and stopping with Esc |
| Microphone | talking to it. The sound stays on your Mac |

They stay when Freefall updates itself. They also mean that a program you run yourself could reach them by changing Freefall's files, as with any app whose files belong to you. So install Freefall only on a Mac whose programs you trust. The part of the app that macOS gives them to is a small launcher that doesn't change with a new version. It is made and signed on your own Mac, so there is no warning about a download. Its source is `launcher/launcher.c`.

About once a month macOS asks whether Freefall may still see the screen. Press **Allow**. No setting turns that off.

**On a MacBook with a notch**, Freefall lives in it. The bar grows out of the notch when you press **Ctrl+Space**. While Freefall works, there is only a small parachute beside the notch, and **Esc** twice stops it. When there is something to read or to answer, it comes down. At rest nothing is there. On other screens the bar hangs from the top edge.

**Battery and memory.** At rest Freefall draws nothing and uses next to no processor time. Speech takes over 1 GB of memory while it is loaded, so after five minutes without a word it is let go. It loads again while you hold **Ctrl+Space** and talk. With always listening on it stays loaded, and the microphone and the speech model keep working: leave that off to save the battery.

**What is different.** Freefall opens apps, folders and web pages directly instead of searching for them, so "open Notes" doesn't wait for a model. API keys are kept in your login keychain, and you add them in the settings, not with `freefall-win-setup --key`. Speech runs on the processor. Settings are in `~/Library/Application Support/Freefall for Mac`, logs in `~/Library/Logs/Freefall for Mac`. A wake word, your phone, updates and the rest work as described here.

To remove it, quit Freefall, run `~/.local/bin/uv tool uninstall freefall-win` and put the app in the Trash.

If you would rather have an app by Freefall's own authors, [theirs](https://github.com/walidboulanouar/freefall) is made for the Mac. This one adds Claude Code as the planner, your phone, a wake word and updates by itself.

## Talk from your phone

Your phone becomes a walkie-talkie: hold the button, say what you want done, let go. Your PC does it, and the phone shows the same card as the PC, with a button to stop and one to answer when Freefall asks.

It goes over [Tailscale](https://tailscale.com/download), which is free for personal use and connects your own devices to each other. A phone's browser only gives a page the microphone over HTTPS, and Tailscale takes care of that. It also works away from home.

1. Install Tailscale on the PC and on the phone, and sign in to the same account on both.
2. Right-click the tray icon, **Talk from your phone**, and turn the switch on. If Tailscale needs something first, such as HTTPS for your account, the page says so and takes you there.
3. Scan the code with the phone's camera, and allow the microphone when the phone asks.
4. Put the page on your home screen, so that you don't have to scan again.

The PC has to be on and unlocked, with Freefall running. Whether it clicks and types is up to the mode it is in, Watch or Act. While you hold the button, always listening on the PC is paused, so nothing is done twice.

**Who can use it.** Only devices signed in to your own Tailscale account, and only with the code. Don't share the code: turn the switch off and it is worth nothing any more, on again and there is a new one. The page is never on the open internet, and Freefall leaves other things you share with Tailscale as they are.

## Planning with an API key

Right-click the tray icon, open **Settings**, pick the service on the left and add your key. Then pick a model from the list and click **Plan with** (the service). In a terminal, `freefall-win-setup --key gemini` asks for the key too.

| Service | Get a key | Model it starts with | Cost, and what becomes of what you send |
|---|---|---|---|
| Gemini | [aistudio.google.com](https://aistudio.google.com/apikey) | `gemini-4-hydrogen` | Has free keys. With those, Google uses what you send to improve its products, and people may read it |
| NVIDIA NIM | [build.nvidia.com](https://build.nvidia.com/settings/api-keys) | `nvidia/nemotron-3.5-super-vl-120b-a12b` | For trying models out. NVIDIA may store what you send and use it to improve its products |
| OpenRouter | [openrouter.ai](https://openrouter.ai/settings/keys) | `anthropic/claude-haiku-5.5` | Billed to your account. Models that end in `:free` cost nothing, but whoever runs them may keep what you send |
| OpenAI API | [platform.openai.com](https://platform.openai.com/api-keys) | `gpt-6-luna` | Billed to your account. A ChatGPT plan doesn't cover it |
| Claude API | [platform.claude.com](https://platform.claude.com/settings/keys) | `claude-haiku-5-5` | Billed to your account. A Claude plan doesn't cover it |
| DeepSeek | [platform.deepseek.com](https://platform.deepseek.com/api_keys) | `deepseek-flash` | Billed to your account |
| Vercel AI | [vercel.com](https://vercel.com/docs/ai-gateway/authentication) | `anthropic/claude-haiku-5.5` | Billed to your account |

What you send includes pictures of your screen. Google and NVIDIA both ask you not to send personal or confidential information on their free and trial keys, so close such things first or use another service.

Freefall keeps the key in Windows Credential Manager. It isn't written to the settings or the logs, and only the service it belongs to gets it. If there is no saved key, Freefall can use one from a Windows variable such as `GEMINI_API_KEY`, but only after you pick that service. If you have pointed Freefall's brain at another address with a variable such as `FREEFALL_OPENAI_BASE_URL`, the key and the pictures go to that address.

**Models.** Once there is a key, the settings list the models of the service, straight from the service, and you can search them. A model has to see pictures to be of use. OpenRouter, Vercel, Anthropic and DeepSeek say which ones do, and only those are listed. Gemini, OpenAI and NVIDIA don't say, so there you may pick one that can't. Freefall tells you when that happens. Six NVIDIA models that can't see pictures or are no longer there are left out. A model that isn't listed can be typed into the search field.

Opening the page of a service asks it for its list, if you gave Freefall a key for it. OpenRouter, NVIDIA and Vercel show theirs to anyone and don't get the key for it. If you have given a service another address, nothing is asked, and you type the name of the model.

API keys are new in version 0.2.0. All seven services pass a check against a stand-in for each, but not every one has been tried with a real key. If yours gives trouble, please [open an issue](https://github.com/JASGENIUS/freefall-windows/issues).

## What it sees and who gets it

- Between requests, Freefall takes no pictures of your screen. It takes one each time it starts or changes mode, for its own brain on your PC. That one goes nowhere else.
- While it works on a request, pictures of the screen and your request go to the planner you chose: Anthropic through your Claude Code, OpenAI through your Codex CLI, or the service whose API key you use. Freefall asks before the first time. It sends them nowhere else.
- What you say is turned into text on your PC. With **Always listening** on, nothing you say is sent until someone says the wake word. From then until "goodbye", every sentence said in the room is a request and goes to the planner with pictures of the screen.
- What you say into your phone goes to your PC, encrypted by Tailscale, and becomes text there like the rest. Neither the phone's page nor the PC keeps the sound. The phone also gets what the card on the PC shows. This is off until you turn it on.
- Freefall asks GitHub for the newest version soon after it starts and once an hour. An update comes from GitHub, and the packages it needs from PyPI. They see your internet address, as with any download, but Freefall tells them nothing about you or what you do. Turn off **Update automatically** to stop it.
- `app.log` records what kind of thing happened and when. It leaves out what you said, what was typed and what was on screen. `"transcript": true` in the settings keeps the words too, in a separate file, for finding out what went wrong.

### Limits you should know

- Text on the screen can try to give the planner orders. It is told to ignore them, and a safety gate checks each step, but neither is a guarantee. Don't let it work unattended on pages you don't trust, or where it is signed in to something important.
- **Ask before risky steps** is on by default, so in Act mode it asks before most typing and Enter presses. Turn it off in the tray menu if you accept the risk. It still asks before closing an app or window.
- During a spoken conversation Freefall can't tell you from someone else in the room or from a video. Say "goodbye" before you take a call.
- Whoever has your unlocked phone with the page on it can use your PC. If you lose the phone, turn **Talk from your phone** off, or remove the phone in Tailscale.
- It can't act in windows that run as administrator, or on the lock screen.
- An update is new code from this repository, and it can do all that Freefall can. A release is only made after the tests pass, but you still trust whoever can publish here. If you would rather read the changes first, turn off **Update automatically**.

## Voice

`freefall-win-setup` offers two speech models:

| Model | Download | Runs on | Time per sentence |
|---|---|---|---|
| `whisper:turbo-gpu` | 1.6 GB | graphics card, about 2.4 GB of its memory | 0.4 to 0.8 s on an RTX 3070 Ti laptop |
| `whisper:small` | 250 MB | processor | 1 to 2.3 s on the same laptop |

If the graphics card can't be used, Freefall switches to `whisper:small` when that is installed, and says so in `app.log`.

On a Mac both run on the processor. Measured on 15 short sentences by computer voices, on an M1 with three cores (one of GitHub's Macs):

| Model | Download | Time per sentence | Understood |
|---|---|---|---|
| `parakeet:v3` (recommended) | 670 MB | 0.1 s | 13 of 15 |
| `whisper:small` | 250 MB | 0.9 to 1.3 s | 13 of 15 |

With **Always listening** on:

- Start with the wake word: "Freefall, search for movie tickets". After that, everything you say is a request until you end the conversation.
- "Stop" stops the current task. "Goodbye" or "turn off" ends the conversation.
- You can talk to it while it works, with Always listening or by holding Ctrl+Space. Claude Code decides what you meant. "No, make it a boat" changes the task it is on, and steps it had planned before you spoke don't run. "Then open Notepad" waits until the task is done. Up to 5 requests wait, in the order you said them. "Never mind the Notepad thing" takes one out, and "stop" ends the task and empties the queue. The card shows what it decided: `changing`, `next`, `called off` or `left out`.
- With any other planner, everything you say while it works waits for its turn, because they take nothing in during a task. Holding Ctrl+Space stops the task there.
- Speech is set to English (`SPEECH_LANGUAGE` in `voice.py`).

## Settings

Right-click the tray icon and open **Settings**. It has a page for each planner, with its key and its model, a **General** page for the shortcut, the mode, the display, the wake word, updates and the log, a **Pointer** page and a **Phone** page. What you change there counts at once. The settings close when a task starts, so that the planner can't click on them.

They are kept in `%APPDATA%\Freefall\settings.json`. If you change the file by hand, restart Freefall. Its names for what isn't plain from the window:

| Setting | Default | What it is |
|---|---|---|
| `hotkey` | `ctrl+space` | the shortcut |
| `wake_word` | `freefall` | 4 to 24 letters and spaces |
| `claude_model` | `sonnet` | the model Claude Code plans with |
| `api_models` | none | the model for each service, where you picked another than the first suggestion |
| `speech_model` | set by setup | `whisper:turbo-gpu` or `whisper:small` |
| `pointer`, `pointer_colour` | `parachute`, `white` | Freefall's own pointer |
| `transcript` | `false` | the log of requests and answers, `transcript.log` |
| `auto_update` | `true` | **Update automatically** |
| `phone`, `phone_port` | `false`, none | **Talk from your phone**, and the port it had last, so that the phone finds it again |

Logs are in `%LOCALAPPDATA%\Freefall\logs`.

**Display.** "The display the pointer is on" is the default. "All displays" gives the planner every monitor as one wide picture. One display is sharper for the planner and lighter on the PC.

## If something is wrong

- **Nothing happens on Ctrl+Space.** Another program has the shortcut. Pick another one in the settings, or click the tray icon.
- **"Claude Code is not installed" or no Codex.** Run `freefall-win-setup` to see what it finds. Codex has to be the real `codex.exe`; an npm install only has a script, which Freefall won't run.
- **"Check the key in Freefall's settings".** The service refused the key. Copy it again from the service's own page.
- **It says another account can change Claude Code or Codex.** Freefall refuses a planner that another user on the PC could replace. Install it for your own user.
- **It doesn't update.** Pick **Check for updates** in the tray menu; the card says what is in the way. `update.log`, beside the other logs, has the details.
- **The phone says "Can't reach your PC".** Is the PC on, with Freefall running? Tailscale has to be on at both ends. The Phone page in the settings says what is missing on the PC.
- **It doesn't react to your voice.** Set `"transcript": true`, say a request and read `transcript.log`. No new line means the microphone heard nothing.

## How it works

Freefall's own brain runs as a local process. Its code is the original; when it starts, this app swaps in a Windows version of its check on who can replace the Codex program, because the original only works on Mac and Linux. The app is the brain's client: it takes the pictures, posts the input, and shows what is going on.

With an API key, the brain asks the service itself. Upstream already knows six of the seven; this app adds NVIDIA's when the brain starts. With a ChatGPT plan, the brain plans through the Codex CLI. The brain refuses to use a Claude plan that way, and this app leaves that refusal in place. With Claude Code it works the other way round: your own signed-in `claude` does the planning and drives Freefall through its MCP tools. The app never reads your sign-in, and it doesn't pass on environment variables that are named like keys, tokens or passwords. The one exception is the key of the service you picked, which only the brain gets. Either way, each step goes through Freefall's safety gate.

| File | What it does |
|---|---|
| `controller.py` | connects planners, session and windows |
| `speech_control.py` | what you say, by shortcut or always listening, and what becomes of it |
| `session.py`, `session_runner.py` | the client session: pictures out, steps in, real input |
| `screen.py`, `desktop_picture.py` | when pictures are taken, when a wait can end early, and taking them without holding up the desktop |
| `progress.py` | what it is doing right now, in plain words for the card |
| `at_once.py` | requests that need no model, such as "press enter" |
| `pause.py`, `pointer_loan.py`, `user_watch.py` | staying out of the user's way |
| `claude_engine.py` | runs Claude Code as the planner |
| `steering.py` | what you say while it works: change the task, or wait in the queue |
| `phone_control.py` | what is said into the phone, and what the phone gets to see |
| `phone_server.py`, `phone_page/` | the page on the phone, the small server behind it, and who gets in |
| `phone_link.py`, `tailnet.py` | keeping the way for the phone open, through Tailscale |
| `brain.py`, `brainproc.py` | start and stop the brain |
| `api_providers.py`, `api_keys.py` | the services you can use a key for, and where the keys are kept |
| `credentials.py` | the system's own store for the keys: Windows Credential Manager, or a Mac's keychain |
| `model_lists.py` | which models a service has, for the settings window |
| `api_brain.py` | NVIDIA's models, and other additions to the brain for API keys |
| `codex_win.py`, `trust_win.py`, `trust_mac.py` | who may replace the planner's program |
| `system.py`, `words.py` | picks the part for Windows or the Mac, and what things are called there |
| `win32.py`, `mac.py` | the same few calls to each system: shortcut, pointer, windows |
| `mac_pictures.py`, `mac_permissions.py` | pictures of the screen on a Mac, and what macOS allows |
| `mac_open.py` | opening apps, folders and pages by name on a Mac |
| `mac_keys.py` | pressing keys on a Mac, whose keyboard layout may only be asked for on the main thread |
| `mac_app/`, `launcher/launcher.c` | the app on a Mac, and the small program inside it |
| `leash.py` | ends a helper program on a Mac when Freefall is gone |
| `updater.py`, `updates.py` | when to look for a new version, and getting and trying it |
| `update_helper.py`, `selftest.py` | putting it in place while the app is closed, and the test it has to pass first |
| `voice.py`, `gpu_speech.py`, `name_hint.py` | recording and speech |
| `microphone.py`, `mac_microphone.py` | the microphone itself, on Windows and on a Mac |
| `ui/` | prompt bar, status card, pointer, tray icon, settings window |

## Developing

```powershell
git clone https://github.com/JASGENIUS/freefall-windows
cd freefall-windows
uv sync --python 3.13
uv run freefall-win
uv run pytest
uv run ruff check .
```

The tests use stand-ins for the screen, mouse, keyboard and microphone, so they are safe to run while you work. `scripts/` has checks against a real brain; `smoke_pause.py` touches nothing, `smoke_api.py` checks every API key service against a stand-in on your PC, `smoke_steer.py` talks to a running task on a drawn screen (it touches nothing either, and uses a little of your Claude plan), `smoke_drive.py` moves the mouse once. `tests/live_mac/run.py` opens the whole app on a Mac and types with it; it only runs on GitHub's Macs.

### Releases

`__version__` in `freefall_win/__init__.py` is the only place the version is written. After a push to `main`, GitHub runs the tests, and if they pass and the version is new, it makes a release. Every Freefall that updates itself has it within about an hour. A change to the app without a higher version fails the tests, because it would reach nobody. `uv run python scripts/check_version.py` tells you beforehand.

## Licence

[MIT](LICENSE). [THIRD_PARTY.md](THIRD_PARTY.md) lists what it builds on. Freefall is by [its contributors](https://github.com/walidboulanouar/freefall), also MIT.
