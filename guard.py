"""Synchronous Codex hook. No input or scanner output is logged."""
import json
import os
from pathlib import Path
import subprocess
import sys

LIMIT = 4 * 1024 * 1024
FLAGS = (
    "stdin", "--redact", "--exit-code=10", "--no-allow-signatures",
    "--validate=false", "--analyze=false",
)
DETECTED = "Betterleaks: 認証情報の可能性があるため遮断しました。値を除去してください。"
FAILED = "Betterleaks: 検査が完了しなかったため遮断しました。ローカル設定を確認してください。"


def fields(value):
    """Preserve decoded multiline text and key/value associations."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                yield key
                yield from fields(item)
            else:
                yield f"{key}={item}"
    elif isinstance(value, list):
        for item in value:
            yield from fields(item)
    else:
        yield str(value)


def extract(event):
    name = event["hook_event_name"]
    if name == "UserPromptSubmit" and isinstance(event["prompt"], str):
        return event["prompt"]
    if name == "PostToolUse" and event["tool_response"] is not None:
        return "\n".join(fields(event["tool_response"]))
    raise ValueError("unsupported payload")


def inspect_event(raw, binary):
    """Return None only on a successful scan with no findings."""
    try:
        if len(raw) > LIMIT or not Path(binary).is_absolute():
            return FAILED
        content = extract(json.loads(raw.decode("utf-8-sig"))).encode("utf-8")
        if len(content) > LIMIT or b"\0" in content:
            return FAILED
        # Keep application credentials and Betterleaks config overrides out.
        env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
        result = subprocess.run(
            [str(binary), *FLAGS], input=content, shell=False, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        )
        return {0: None, 10: DETECTED}.get(result.returncode, FAILED)
    except Exception:
        # Never echo exception messages: these may contain original input.
        return FAILED


def main():
    try:
        reason = inspect_event(sys.stdin.buffer.read(LIMIT + 1), sys.argv[1])
    except Exception:
        reason = FAILED
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))
    # No stdout on success: Codex can treat plain stdout as additional context.


if __name__ == "__main__":
    main()
