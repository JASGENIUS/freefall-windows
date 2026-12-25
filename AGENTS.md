# For AI agents

The first part is for an agent asked to install Freefall on somebody's Windows PC, and [on a Mac](#install-it-on-a-mac). The last is for an agent working on this code.

## Install it for someone

Freefall for Windows is a tray app that uses the mouse and keyboard to do what the user says or types. Claude Code or the Codex CLI plans the steps, on a subscription the user already has. Without one, an API key from one of seven services does it.

Work through the steps in order, in PowerShell. Each command may run in a new shell, so none of them relies on a variable from an earlier step. Nothing here needs administrator rights. If a step fails, look at the table at the end, and tell the user what you saw. Don't work around a refusal by the app.

**Ask the user before you:**

- install uv, Claude Code or the Codex CLI, if they are missing
- download the speech model (250 MB or 1.6 GB, step 5)
- quit a Freefall that is already running, or replace one that is already installed

**Leave these to the user:**

- Signing in to Claude Code or Codex, and entering an API key. Never ask for a password, a key or a token, and don't read one from the PC.
- The two questions the app asks: where pictures of the screen may go (before the first request), and whether it may use the mouse and keyboard (Act mode). Don't answer them, and don't get around them by editing `settings.json`.
- Turning on Act mode, Always listening or **Talk from your phone**. The code for the phone lets their devices use the PC: don't read it, copy it or send it anywhere.

### 1. Look at what is there

```powershell
[Environment]::OSVersion.Version.ToString()
Get-Command uv, claude, codex -ErrorAction SilentlyContinue | Select-Object Name, Source | Format-List
```

The version must be 10.0.19041 or higher. The user needs `uv`, and one of `claude`, `codex` or an API key.

### 2. uv, if it is missing

```powershell
winget install --id astral-sh.uv --exact --accept-package-agreements --accept-source-agreements
```

A shell that was already open won't find `uv` yet. Put this in front of the commands below if so:

```powershell
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
```

### 3. Something to plan with

For Claude Code. The first line matters: Freefall doesn't hand API keys on, so what counts is the sign-in underneath.

```powershell
$env:ANTHROPIC_API_KEY = $null
claude auth status
```

`loggedIn` must be true and `authMethod` must be `claude.ai`. If not, ask the user to run `claude auth login` themselves.

For Codex, `codex login status` must say it is logged in using ChatGPT. If not, ask the user to run `codex login`. Codex has to be the real `codex.exe`: the npm package only gives a script, which Freefall won't run.

One of the two is enough. If neither is installed, ask which one the user has a subscription for, and point them to [Claude Code](https://claude.com/claude-code) or the [Codex CLI](https://developers.openai.com/codex/cli).

If they have no subscription, or would rather use an API key, go on with step 4. They enter the key themselves in step 5. The [README](README.md#planning-with-an-api-key) says what each service costs and what it does with what it gets. Tell them that part before they choose: pictures of their screen go to that service, and with a free Gemini key or an NVIDIA key they may be used to improve its products.

### 4. Install Freefall

```powershell
uv tool install --python 3.13 "freefall-win @ https://github.com/JASGENIUS/freefall-windows/archive/refs/heads/main.zip"
```

This takes from ten seconds to a few minutes and ends with `Installed 2 executables: freefall-win, freefall-win-setup`. If it says `freefall-win` is already installed, look at `uv tool list`. From version 0.3.0 on, Freefall updates itself, and there is nothing to do here. For an older one, ask the user whether to update it. For that they quit Freefall from its tray icon, and you run the same command with `--reinstall` after `install`.

### 5. Set it up

See what setup finds. This changes nothing:

```powershell
& (Join-Path (uv tool dir --bin) 'freefall-win-setup.exe') --check
```

It lists the planners and any API keys (where they are, never the key itself), and says which speech model suits this PC and whether it is already there. Ask the user which one they want:

- `whisper:turbo-gpu`: a 1.6 GB download. The most accurate, for a graphics card with 4 GB or more.
- `whisper:small`: a 250 MB download. Runs on any PC.
- `none`: typing only.

Then run setup with their choice. `recommended` takes the one setup named. The download can take several minutes, so give the command a long time limit or run it in the background.

```powershell
& (Join-Path (uv tool dir --bin) 'freefall-win-setup.exe') --speech recommended
```

It ends with `Done.` Every file it downloads is checked against a known hash. Running it again is safe.

If the user wants to plan with an API key, ask them to run this in a terminal of their own and paste the key there. It doesn't work from yours, on purpose. The names are `gemini`, `openrouter`, `nvidia`, `openai`, `anthropic`, `deepseek` and `vercel`.

```powershell
& (Join-Path (uv tool dir --bin) 'freefall-win-setup.exe') --key gemini
```

They can also do it later: right-click the tray icon, **Settings**, then the service. The model is picked there too.

### 6. Check it

```powershell
& (Join-Path (uv tool dir --bin) 'freefall-win-setup.exe') --check
Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Freefall for Windows.lnk"
```

The chosen model must say `installed`, the settings must be `there`, and the second command must print `True`.

### 7. Hand it over

Tell the user what you installed, and this:

- Open **Freefall for Windows** from the Start menu. It lives next to the clock.
- Tap Ctrl+Space to type a request, or hold it to talk.
- It starts in Watch mode, which shows each step and touches nothing. Act mode, in the tray menu, uses the real mouse and keyboard.
- Press Esc twice to stop it at any time.
- It updates itself from GitHub when nothing is running. **Update automatically** in the tray menu turns that off.

Don't send it requests yourself. It would use the computer while the user is on it.

### If something goes wrong

| What you see | What to do |
|---|---|
| `uv` is not recognized | Use the `$env:Path` line from step 2, or a new shell |
| `claude.ps1 cannot be loaded because running scripts is disabled` | Type `claude.cmd` in place of `claude`. Leave the script policy as it is |
| `Access is denied` or a file in use, while installing | Freefall is running. Ask the user to quit it from its tray icon |
| `Claude Code: not found` though `claude` works | Install Claude Code for this Windows user, then run step 5 again |
| `ChatGPT plan: not found` though `codex` works | It is probably the npm script. The real `codex.exe` is needed |
| `Nobody answered. Say which with --speech` | You left out `--speech` |
| `The speech model was not installed` | The reason follows it. Usually the connection: run step 5 again |
| The app says another account can change the planner | The planner is installed where other Windows users can write. Install it for this user |

The log is `%LOCALAPPDATA%\Freefall\logs\app.log`. It holds no requests and no screen contents. `update.log` beside it says how updates went.

### Remove it

After the user has quit Freefall:

```powershell
uv tool uninstall freefall-win
Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Freefall for Windows.lnk"
```

Settings (`%APPDATA%\Freefall`), logs (`%LOCALAPPDATA%\Freefall`) and speech models (`%USERPROFILE%\.freefall\models`) stay. Ask before deleting them.

## Install it on a Mac

What to ask the user before you do it, and what to leave to them, is the same as at the top of this page. Leave them the permissions too: macOS asks for them, and nobody else may say yes. Don't change macOS' permission files, and don't use `sudo` for any of this.

1. `sw_vers -productVersion` must say 14 or higher, and `uname -m` must say `arm64`. An Intel Mac can't run it.
2. If `uv` is missing: `curl -LsSf https://astral.sh/uv/install.sh | sh`. It goes to `~/.local/bin`, which a shell that was already open may not know yet.
3. Something to plan with. `env -u ANTHROPIC_API_KEY claude auth status` must say `loggedIn` true and `authMethod` `claude.ai`, or `codex login status` that it is logged in using ChatGPT. If not, the user signs in themselves, or uses an API key: they add it later, in Freefall's own settings. `--key` doesn't work on a Mac.
4. Install and set up:

   ```sh
   ~/.local/bin/uv tool install --managed-python --python 3.13 "freefall-win @ https://github.com/JASGENIUS/freefall-windows/archive/refs/heads/main.zip"
   ~/.local/bin/freefall-win-setup --check
   ```

   `--check` changes nothing and names the speech models. Ask which one they want: `parakeet:v3` (670 MB), `whisper:small` (250 MB), or `none` for typing only. Then:

   ```sh
   ~/.local/bin/freefall-win-setup --speech parakeet:v3
   ```

   It ends with `Done.` and makes `~/Applications/Freefall for Mac.app`. `codesign --verify --strict ~/Applications/"Freefall for Mac.app"` says nothing when that is in order.
5. Hand it over. Tell the user to open **Freefall for Mac** from the Applications folder in their own user folder, and to press **Allow** for each line on the page that opens. After Screen Recording, macOS closes Freefall once: they open it again. It lives in the menu bar at the top of the screen. The rest is as in step 7 for Windows.

The logs are in `~/Library/Logs/Freefall for Mac`. To remove it, after the user has quit it: `~/.local/bin/uv tool uninstall freefall-win`, and the app goes in the Trash.

## Work on the code

- Set up with `uv sync --python 3.13`. Before you call something done, run `uv run pytest -q`, `uv run ruff check .` and `uv run ruff format --check .`
- The tests use stand-ins for the screen, mouse, keyboard and microphone. Keep it that way: a test must never touch the real ones.
- A test must not depend on how fast the PC is. `HandTimer` in `tests/test_controller.py` shows how.
- `README.md` says what each file does. Keep files under 800 lines.
- `scripts/smoke_pause.py`, `scripts/smoke_steer.py` and `scripts/smoke_api.py` run against the real brain and touch nothing. `scripts/smoke_drive.py` moves the user's mouse: ask first.
- What the user said or typed goes in `transcript.log`, and only when they turned that on. It never goes in `app.log`.
- An API key lives in Windows Credential Manager, or a Mac's keychain, and in the environment of the one brain that needs it. It never goes in the settings, a log, a command line or a message. Tests use made-up keys: `credentials` in `tests/conftest.py` stands in for the real store.
- The same goes for the key in the phone's code. Whoever passes `phone_server.py` can use the PC, so a change there needs a test that shows who is kept out. No test runs Tailscale: `no_tailscale` in `tests/conftest.py` sees to that.
- Freefall refuses to use a Claude plan as its built-in planner. Leave that refusal in place. Claude Code drives Freefall through its MCP tools instead.
- Raise `__version__` in `freefall_win/__init__.py` with every change to the app. A push to `main` that passes the tests becomes a release, and every installed Freefall changes over to it within about an hour, with nobody in between. `scripts/check_version.py` says whether the version has to go up.
  - The tests run on Windows and on a Mac, and a release waits for both. GitHub's Macs can be hard to get: a job may wait for a long time or be cancelled. Then nothing is released until somebody asks again with `gh run rerun <run> --failed`.
- Installed copies rely on some things of the version they change to. If one of these goes, no copy can update to it, or each one goes back to the old version:
  - `python -m freefall_win.selftest` ends with `freefall-win <version> works`.
  - The app starts with `--by-update-helper`, and writes its version to `running.json` once it is up (`updates.say_running`).
  - The package is called `freefall-win`, its program is `freefall-win.exe`, and releases are tagged `v1.2.3`.
  - It still runs on Python 3.12 and 3.13. A copy asks for the Python version it already has.
  - The repository and its account keep their names. Whoever takes over an old name on GitHub could send updates to every copy.
- `pyproject.toml` pins every package that an install brings in, because installed copies don't see `uv.lock`. After changing a dependency, take the versions from `uv export --no-dev --no-hashes`. A test fails when one is missing or different.
- `update_helper.py` runs by itself, outside the install, so it may import nothing but the standard library. Its tests, and those of `updates.py`, never run uv, reach GitHub or start the app.
- Don't install `onnxruntime` beside `onnxruntime-directml`. They overwrite each other. Windows gets the second, a Mac the first.
- What differs between Windows and a Mac goes in `win32.py` and `mac.py`, as a function with the same name in both. The rest of the code calls `desk.` and doesn't ask which system it is on. Names of things are in `words.py`.
- macOS ties its permissions to the exact files of the app in `~/Applications`. A change to `launcher/launcher.c`, `freefall_win/mac_app/__init__.py` or the icon makes every Mac user allow everything again. After changing the launcher, run `uv tool run --from ziglang==0.17.1 --python 3.12 python scripts/build_launcher.py`; it works on any computer, and GitHub checks that the result matches.
