"""Smoke-test a local Betterleaks executable before creating project hooks."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys

from guard import DETECTED, inspect_event


def smoke_test(binary):
    # Synthetic test value assembled only in memory. Never validate it online.
    demo = "GITHUB_TOKEN=ghp_" + "".join(["aB3dE5fG7hI9", "jK1mN3pQ5rS7", "tU9vW1xY3zA5"])
    cases = [
        ({"hook_event_name": "UserPromptSubmit", "prompt": "通常の質問です。"}, None),
        ({"hook_event_name": "UserPromptSubmit", "prompt": demo}, DETECTED),
        ({"hook_event_name": "PostToolUse", "tool_response": {"output": demo}}, DETECTED),
    ]
    for event, expected in cases:
        if inspect_event(json.dumps(event).encode(), binary) != expected:
            raise ValueError("検査テスト失敗。Betterleaks v2 の実行権限・対応フラグ・検出ルールを確認してください。")


def config(binary):
    args = [sys.executable, "-I", str(Path(__file__).resolve().with_name("guard.py")), str(binary)]
    if os.name == "nt":
        # Codex passes the command to PowerShell. Quote paths as literals,
        # including the executable, and invoke it with the call operator.
        if any(re.search(r'[%!^&|<>"\r\n\u2018-\u201b]', arg) for arg in args):
            raise ValueError("Windows のコマンド特殊文字やスマート引用符を含まないパスを使用してください。")
        command = "& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in args)
    else:
        command = shlex.join(args)
    handler = {"type": "command", "command": command, "timeout": 10}
    return {"hooks": {
        "UserPromptSubmit": [{"hooks": [handler]}],
        "PostToolUse": [{"matcher": "^Bash$", "hooks": [handler]}],
    }}


def install(project, settings):
    path = project.resolve() / ".codex" / "hooks.json"
    default_home = Path.home() / ".codex"
    codex_home = Path(os.environ.get("CODEX_HOME") or default_home)
    if (path.parent.resolve() != path.parent
            or path.parent in (default_home.resolve(), codex_home.resolve())):
        raise ValueError("リンクやユーザー共通の .codex には設定できません。")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as out:
        out.write(json.dumps(settings, indent=2) + "\n")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, help="Trusted Betterleaks v2 executable")
    parser.add_argument("--project", type=Path, help="Create a new .codex/hooks.json here")
    args = parser.parse_args()
    try:
        found = args.binary or shutil.which("betterleaks")
        if not found:
            raise ValueError("Betterleaks が見つかりません。--binary で指定してください。")
        binary = Path(found).resolve(strict=True)
        if os.name == "nt" and binary.suffix.lower() != ".exe":
            raise ValueError("Windows では公式の betterleaks.exe を指定してください。")
        settings = config(binary)
        print("Scanner:", binary, flush=True)
        smoke_test(binary)
        print("OK: 通常文を許可、ダミーの入力とツール結果を遮断")
        if args.project:
            print("新規作成:", install(args.project, settings))
    except FileExistsError:
        parser.error("既存の hooks.json は変更していません。")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
