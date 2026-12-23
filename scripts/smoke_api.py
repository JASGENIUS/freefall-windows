"""Headless check of planning with an API key: the real brain against a stand-in for each service, on this PC.

Nothing reaches Windows or the internet: the screen is a drawing, Watch mode only plans, and the keys are made up.
Usage: smoke_api.py WORK_FOLDER [service ...]
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from freefall_win import brainproc, events
from freefall_win import session as session_module
from freefall_win.api_providers import API_PROVIDERS
from freefall_win.session import SessionConfig
from freefall_win.session_runner import SessionRunner

GOOD, WRONG = "made-up-key-that-is-right", "made-up-key-that-is-wrong"
REPLY = '<think>\nclick 1 1\n</think>click 500 500\ndone "It works."\n'
PLAIN = REPLY.partition("</think>")[2]  # only NVIDIA's models put their thoughts in the reply
GRID = {"gemini", "nvidia", "deepseek"}  # their 500 500 is the middle of the picture
LIMIT_S = 20.0


class Drawing:
    name = "drawing"

    def grab(self, _display, max_edge):
        return Image.new("RGB", (max_edge, max_edge * 9 // 16), (243, 243, 243))


def lines_for(path: str) -> list[dict]:
    """The reply as this service would stream it."""
    if path.endswith("/messages"):
        text = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": PLAIN}}
        return [{"type": "message_start", "message": {}}, text, {"type": "message_stop"}]
    if path.endswith("/responses"):
        return [
            {"type": "response.output_text.delta", "delta": PLAIN},
            {"type": "response.completed", "response": {}},
        ]
    if "streamGenerateContent" in path:
        return [{"candidates": [{"content": {"parts": [{"text": PLAIN}]}}]}]
    text = REPLY if path.startswith("/nvidia") else PLAIN
    return [{"choices": [{"delta": {"content": piece}}]} for piece in (text[:9], text[9:40], text[40:]) if piece]


class StandIn(BaseHTTPRequestHandler):
    asked: list[dict] = []  # noqa: RUF012  (one server per run)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"])).decode()
        sent = " ".join(self.headers.get(h, "") for h in ("authorization", "x-api-key", "x-goog-api-key"))
        picture = any(mark in body for mark in ("data:image/", '"inline_data"', '"type":"base64"', '"type": "base64"'))
        StandIn.asked.append({"path": self.path, "picture": picture, "body": json.loads(body)})
        if GOOD not in sent:
            google = self.path.startswith("/gemini")
            return self.answer(400 if google else 401, {"error": {"message": f"API key not valid: {WRONG}"}})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for line in lines_for(self.path):
            self.wfile.write(f"data: {json.dumps(line)}\n\n".encode())

    def answer(self, status: int, body: dict) -> None:
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *_args):
        pass


def ask(name: str, key: str, work: Path) -> tuple[list, str]:
    """One request through a brain of its own. Returns what the app was told, and the brain's log."""
    provider = API_PROVIDERS[name]
    spec = brainproc.BrainSpec(f"{name}:{provider.default_model}", key_env=provider.key_env, key=key)
    handle = brainproc.start(spec, work)
    seen, over = [], threading.Event()

    def sink(event) -> None:
        seen.append(event)
        if event.kind in (events.SAY, events.ERROR):
            over.set()

    runner = SessionRunner(SessionConfig(handle.url, handle.owner_token, "dry-run", False), sink).start()
    try:
        ready = time.monotonic() + LIMIT_S
        while not any(e.kind == events.CONNECTED for e in seen) and time.monotonic() < ready:
            time.sleep(0.1)
        runner.submit("click the middle of the screen")
        over.wait(LIMIT_S)
        time.sleep(0.3)
    finally:
        runner.close()
        brainproc.stop(handle)
    return seen, handle.log_path.read_text(encoding="utf-8", errors="replace")


def check(name: str, work: Path) -> list[str]:
    """What is wrong with planning through this service. Empty when all is well."""
    StandIn.asked.clear()
    seen, log = ask(name, GOOD, work)
    commands = [e.text for e in seen if e.kind == events.COMMAND]
    middle = "click 640 360" if name in GRID else "click 500 500"
    problems = [] if commands and commands[0].startswith(middle) else [f"wanted {middle}, got {commands}"]
    problems += [] if StandIn.asked and StandIn.asked[0]["picture"] else ["no picture was sent"]
    refused, refused_log = ask(name, WRONG, work)
    said = [e.text for e in refused if e.kind == events.ERROR]
    problems += [] if said and "in Freefall's settings" in said[0] else [f"a wrong key said {said}"]
    told = log + refused_log + " ".join(e.text for e in seen + refused)
    problems += ["a key was shown or logged"] if GOOD in told or WRONG in told else []
    where, fields = StandIn.asked[0]["path"], sorted(StandIn.asked[0]["body"])
    print(f"{name:10} {'OK ' if not problems else 'BAD'} {where} {fields}\n           {commands[:1]} | {said[:1]}")
    return problems


def main() -> int:
    work = Path(sys.argv[1]).resolve()
    names = sys.argv[2:] or list(API_PROVIDERS)
    server = ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    session_module.make_backend = lambda _name: Drawing()
    os.environ["USERPROFILE"] = str(work)  # a home of its own, so it cannot stand in the way of a Freefall in use
    for name in names:
        os.environ[f"FREEFALL_{name.upper()}_BASE_URL"] = f"http://127.0.0.1:{server.server_port}/{name}"
    problems = {name: found for name in names if (found := check(name, work / name))}
    server.shutdown()
    for name, found in problems.items():
        print(f"{name}: {'; '.join(found)}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
