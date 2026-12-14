"""The one place the app asks Claude for a decision, in one of two ways.

api    The app calls the Claude API itself (needs an API key or `ant auth login`).
paste  No key needed: the app copies a ready-made prompt, you paste it into a new
       chat in the AI chat of your choice (Claude, ChatGPT, Gemini or another), then
       copy its reply back. Uses your normal plan with that chat.

AI_MODE in .env picks one; the default "auto" uses the API when credentials are set
up and the paste option otherwise.

Either way the reply is checked, and if it breaks a rule Claude is asked once to fix it.
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Callable, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from . import config
from .util import StudioError

T = TypeVar("T", bound=BaseModel)
Check = Callable[[T], list[str]]

# Who supplies Claude's reply in paste mode. None means the terminal (copy, paste,
# press Enter). The web app sets this, per worker thread, to a function that shows
# the prompt on the page and waits for the reply to be pasted there:
#     fn(prompt_text, first_round) -> reply text
_reply_source = threading.local()


def set_reply_source(fn: Callable[[str, bool], str] | None) -> None:
    _reply_source.fn = fn


# The chats paste mode can use. Any chat that can follow instructions works; these
# get a link and their name on the page. "other" is for anything else.
CHATS = {
    "claude": {"name": "Claude", "url": "https://claude.ai/new"},
    "chatgpt": {"name": "ChatGPT", "url": "https://chatgpt.com/"},
    "gemini": {"name": "Gemini", "url": "https://gemini.google.com/app"},
    "other": {"name": "your AI chat", "url": ""},
}


def chat() -> str:
    """Which chat the volunteer pastes into: saved on the page, else CHAT_APP in .env."""
    from . import db
    saved = (db.get_setting("chat") or {}).get("app")
    choice = (saved or config.CHAT_APP or "claude").strip().lower()
    return choice if choice in CHATS else "claude"


def set_chat(app: str) -> None:
    from . import db
    if app not in CHATS:
        raise StudioError(f"Unknown chat: {app}")
    db.set_setting("chat", {"app": app})


def chat_name() -> str:
    return CHATS[chat()]["name"]


def reply_problem(text: str, prompt: str) -> str | None:
    """Why pasted text is not the chat's reply, or None if it looks right."""
    if not text.strip():
        return "Nothing was pasted."
    if text.strip() == prompt.strip() or prompt.strip()[:80] in text:
        return "That's still the prompt, not the reply. Copy the AI's reply instead."
    if extract_json(text) is None:
        return ("That doesn't contain the JSON reply. Use the copy button under the AI's whole reply. "
                "If the reply opened in a side panel (Canvas), copy from there.")
    return None


def mode() -> str:
    if config.AI_MODE in ("api", "paste"):
        return config.AI_MODE
    has_key = os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")
    has_login = (Path.home() / ".config" / "anthropic").exists()  # from `ant auth login`
    return "api" if has_key or has_login else "paste"


def ask_structured(name: str, system: str, request: str, model_cls: type[T], workdir: Path,
                   check: Check | None = None, what: str = "a decision") -> tuple[T, list[str]]:
    """Ask Claude, validate the reply, and retry once if it breaks a rule.

    Returns the reply and any problems left after the retry (the caller decides what
    to drop). Raises StudioError if no usable reply comes back.
    """
    paste = mode() == "paste"
    asker = _PasteAsker(name, system, model_cls, workdir) if paste else _ApiAsker(system, model_cls)
    result: T | None = None
    errs: list[str] = []
    message = request
    for attempt in (1, 2):
        if not paste:
            print(f"  Asking Claude ({config.CLAUDE_MODEL}) for {what}..." if attempt == 1
                  else "  Asking Claude to fix its reply...")
        result, read_error = asker.ask(message, first=attempt == 1)
        errs = [read_error] if read_error else (check(result) if check else [])
        if not errs:
            break
        if attempt == 1:
            print("  The reply has problems; asking for a fix:")
            for e in errs:
                print(f"    - {e}")
        message = ("Please fix these problems and reply again with the complete JSON:\n- " + "\n- ".join(errs))
    if result is None:
        raise StudioError("The AI's reply could not be read. Run it again to retry.")
    return result, errs


# --- API ---------------------------------------------------------------------

class _ApiAsker:
    def __init__(self, system: str, model_cls: type[BaseModel]):
        self.client = anthropic.Anthropic()
        self.system = system
        self.model_cls = model_cls
        self.messages: list[dict] = []

    def ask(self, message: str, first: bool):
        self.messages.append({"role": "user", "content": message})
        try:
            resp = self.client.beta.messages.parse(
                model=config.CLAUDE_MODEL,
                max_tokens=16000,
                system=self.system,
                messages=self.messages,
                output_format=self.model_cls,
                # If a safety check declines the request, the API retries it on a
                # suitable fallback model instead of returning nothing.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as e:
            raise StudioError("Claude API key missing or invalid. Put ANTHROPIC_API_KEY in clipping-studio/.env, "
                              "or set AI_MODE=paste to use your Claude chat instead.") from e
        except anthropic.RateLimitError as e:
            raise StudioError("Claude API rate limit hit. Wait a minute and run the command again.") from e
        except anthropic.APIConnectionError as e:
            raise StudioError("Could not reach the Claude API. Check the internet connection.") from e
        except anthropic.APIStatusError as e:
            raise StudioError(f"Claude API error {e.status_code}: {e.message}") from e
        if resp.stop_reason == "refusal":
            raise StudioError("Claude declined this request.")
        self.messages.append({"role": "assistant", "content": resp.content})
        if resp.parsed_output is None:
            return None, "The reply did not match the expected format."
        return resp.parsed_output, None


# --- Paste into claude.ai --------------------------------------------------------

def _copy_to_clipboard(path: Path) -> bool:
    system = platform.system()
    try:
        if system == "Darwin":
            subprocess.run(["pbcopy"], input=path.read_bytes(), check=True)
        elif system == "Windows":
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"Get-Content -Raw -Encoding UTF8 -LiteralPath '{path}' | Set-Clipboard"],
                           check=True, capture_output=True)
        else:
            return False
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def _read_clipboard() -> str | None:
    system = platform.system()
    try:
        if system == "Darwin":
            out = subprocess.run(["pbpaste"], capture_output=True, check=True).stdout
        elif system == "Windows":
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"],
                                 capture_output=True, check=True).stdout
        else:
            return None
        return out.decode("utf-8", errors="replace").replace("\r\n", "\n")
    except (OSError, subprocess.CalledProcessError):
        return None


_QUOTES = str.maketrans({"\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'", "\u00a0": " "})


def _loads(candidate: str) -> dict | None:
    """Parse one JSON object, forgiving the slips chat apps make: trailing commas,
    // comments, and curly quotes or no-break spaces around the JSON syntax."""
    attempts = [candidate]
    fixed = re.sub(r"(?m)^\s*//.*$", "", candidate)
    fixed = re.sub(r",(\s*[}\]])", r"\1", fixed)
    attempts.append(fixed)
    attempts.append(fixed.translate(_QUOTES))  # last: this may change quotes inside text
    for a in attempts:
        try:
            data = json.loads(a)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


def extract_json(text: str) -> dict | None:
    """Pull the JSON object out of a chat reply, whichever chat app wrote it: in a ```
    code block or not, with words before or after it, or with small syntax slips."""
    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    found: list[dict] = []
    for block in re.findall(r"```[a-zA-Z]*\s*\n?(.*?)```", text, re.S):
        if "{" in block:
            data = _loads(block[block.find("{"): block.rfind("}") + 1])
            if data is not None:
                found.append(data)
    if not found:
        start = text.find("{")
        if start >= 0:
            data = _loads(text[start: text.rfind("}") + 1])
            if data is None:  # words after the JSON that contain a "}": read just the first object
                try:
                    data, _ = json.JSONDecoder().raw_decode(text[start:])
                except json.JSONDecodeError:
                    data = None
            if isinstance(data, dict):
                found.append(data)
    # Several blocks (e.g. an example and the answer): the biggest is the answer.
    return max(found, key=lambda d: len(json.dumps(d))) if found else None


class _PasteAsker:
    def __init__(self, name: str, system: str, model_cls: type[BaseModel], workdir: Path):
        self.name = name
        self.system = system
        self.model_cls = model_cls
        self.prompt_path = workdir / f"{name}-prompt.txt"
        self.reply_path = workdir / f"{name}-reply.txt"

    def _full_prompt(self, message: str, first: bool) -> str:
        if not first:
            return message
        schema = json.dumps(self.model_cls.model_json_schema(), indent=1)
        return (f"{self.system}\n\n---\n\n{message}\n\n---\n\n"
                "Reply with only a JSON object that matches this JSON Schema, and no other text:\n\n"
                f"{schema}\n\n"
                "Format rules: put the JSON object in a single ```json code block in this chat. "
                "Don't use Canvas, files, code tools or web search, and don't add comments inside the JSON.\n")

    def ask(self, message: str, first: bool):
        # A reply saved earlier (e.g. by hand, or by the web app later) is used as-is.
        if first and self.reply_path.exists():
            print(f"  Using the reply saved in {self.reply_path.name}")
            return self._parse(self.reply_path.read_text(encoding="utf-8"), consume=True)

        prompt = self._full_prompt(message, first)
        self.prompt_path.write_text(prompt, encoding="utf-8")
        web = getattr(_reply_source, "fn", None)
        if web:
            return self._parse(web(prompt, first), consume=False)
        copied = _copy_to_clipboard(self.prompt_path)

        name, url = chat_name(), CHATS[chat()]["url"]
        print()
        if first:
            print(f"  > Your turn: get the choice from {name}")
            print(f"    1. {'The prompt is copied.' if copied else 'Open this file and copy all of it: ' + str(self.prompt_path)}")
            print(f"    2. {'In the browser window that opens, p' if url else 'P'}aste it into a NEW chat in {name} and send.")
            print("    3. When it finishes, click the copy button under its reply.")
            print("    4. Come back here and press Enter.")
            if url and sys.stdin.isatty():  # only when someone is at the keyboard
                webbrowser.open(url)
        else:
            print(f"  > {name} needs to fix a few things.")
            print(f"    1. {'The fix-up message is copied.' if copied else 'Copy everything in: ' + str(self.prompt_path)}")
            print("    2. Paste it into the SAME chat and send.")
            print("    3. Copy the new reply, come back here and press Enter.")

        while True:
            try:
                answer = input("  Press Enter once the reply is copied (or type q to stop): ").strip().lower()
            except EOFError:
                raise StudioError(
                    f"No one is here to paste the reply. Save the reply as {self.reply_path} "
                    "and run the same command again.") from None
            if answer == "q":
                raise StudioError("Stopped. The prompt is saved in " + str(self.prompt_path))
            text = _read_clipboard()
            if text is None and self.reply_path.exists():
                text = self.reply_path.read_text(encoding="utf-8")
            if text is None:
                print(f"  Couldn't read the clipboard here. Save the reply as {self.reply_path} and press Enter.")
                continue
            problem = reply_problem(text, prompt)
            if problem:
                print(f"  {problem} Then press Enter again.")
                continue
            return self._parse(text, consume=False)

    def _parse(self, text: str, consume: bool):
        if consume:
            self.reply_path.unlink(missing_ok=True)
        data = extract_json(text)
        if data is None:
            return None, "The reply was not a single JSON object."
        try:
            return self.model_cls.model_validate(data), None
        except ValidationError as e:
            first_error = e.errors()[0]
            where = ".".join(str(p) for p in first_error["loc"])
            return None, f"The JSON doesn't match the schema ({where}: {first_error['msg']})."
