"""Explain GitHub Actions path filters from local file lists or commits."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import sys

VERSION = "0.1.0"


@dataclass(frozen=True)
class Token:
    kind: str
    value: str = ""
    repeat: str = ""

    def accepts(self, char):
        if self.kind == "class":
            return re.fullmatch(self.value, char) is not None
        return self.value == char


def tokenize(pattern):
    if not pattern or pattern.startswith("/") or "\x00" in pattern:
        raise ValueError("expected a nonempty, repository-relative pattern")
    tokens = []
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if char == "\\":
            i += 1
            if i == len(pattern):
                raise ValueError("trailing escape")
            tokens.append(Token("literal", pattern[i]))
        elif char == "*":
            if pattern.startswith("**/", i) and (i == 0 or pattern[i - 1] == "/"):
                tokens.append(Token("directories"))
                i += 2
            elif pattern.startswith("**", i):
                tokens.append(Token("globstar"))
                i += 1
            else:
                tokens.append(Token("star"))
        elif char == "[":
            closing = pattern.find("]", i + 1)
            if closing == -1:
                raise ValueError("unclosed character set")
            group = pattern[i + 1:closing]
            if not re.fullmatch(r"(?:[A-Za-z0-9](?:-[A-Za-z0-9])?)+", group):
                raise ValueError("unsupported character set")
            try:
                re.compile(f"[{group}]")
            except re.error as error:
                raise ValueError("invalid character range") from error
            for start, end in re.findall(r"([A-Za-z0-9])-([A-Za-z0-9])", group):
                if not (start.isdigit() and end.isdigit()
                        or start.islower() and end.islower()
                        or start.isupper() and end.isupper()):
                    raise ValueError("a range must stay within 0-9, A-Z or a-z")
            tokens.append(Token("class", f"[{group}]"))
            i = closing
        elif char in "?+":
            if (not tokens or tokens[-1].repeat or tokens[-1].kind not in {"literal", "class"}
                    or tokens[-1].value == "/"):
                raise ValueError(f"{char} must follow a literal or a character set")
            previous = tokens[-1]
            tokens[-1] = Token(previous.kind, previous.value, char)
        else:
            tokens.append(Token("literal", char))
        i += 1
    return tuple(tokens)


def matches(tokens, path):
    previous = [True] + [False] * len(path)
    for token in tokens:
        current = [False] * (len(path) + 1)
        if token.kind in {"star", "globstar"}:
            current[0] = previous[0]
            for i, char in enumerate(path, 1):
                current[i] = previous[i] or (current[i - 1] and (token.kind == "globstar" or char != "/"))
        elif token.kind == "directories":
            current[0] = previous[0]
            started = False
            for i, char in enumerate(path, 1):
                started = started or previous[i - 1]
                current[i] = previous[i] or (char == "/" and started)
        else:
            current[0] = previous[0] and token.repeat == "?"
            for i, char in enumerate(path, 1):
                skips = token.repeat == "?" and previous[i]
                repeats = token.repeat == "+" and current[i - 1]
                current[i] = skips or ((previous[i - 1] or repeats) and token.accepts(char))
        previous = current
    return previous[-1]


def compile_rules(mode, patterns):
    if mode not in {"paths", "paths-ignore"} or not isinstance(patterns, list) or not patterns:
        raise ValueError("choose paths or paths-ignore and provide at least one pattern")
    rules = []
    for pattern in patterns:
        if not isinstance(pattern, str):
            raise ValueError("patterns must be strings")
        negative = pattern.startswith("!")
        if negative and mode == "paths-ignore":
            raise ValueError("negative patterns require paths mode")
        try:
            rules.append((pattern, negative, tokenize(pattern[1:] if negative else pattern)))
        except ValueError as error:
            raise ValueError(f"pattern {pattern!r}: {error}") from error
    if all(negative for _, negative, _ in rules):
        raise ValueError("paths mode requires at least one positive pattern")
    return rules


def evaluate(mode, rules, files):
    if not isinstance(files, list):
        raise ValueError("files must be a list")
    for name in files:
        if (not isinstance(name, str) or "\x00" in name
                or re.match(r"^[A-Za-z]:[\\/]", name)
                or any(part in {"", ".", ".."} for part in name.split("/"))):
            raise ValueError("changed paths must be repository-relative using /")
    results = []
    for name in sorted(set(files)):
        included = mode == "paths-ignore"
        trace = []
        for index, (pattern, negative, tokens) in enumerate(rules, 1):
            if matches(tokens, name):
                included = mode == "paths" and not negative
                trace.append({"rule": index, "pattern": pattern, "included": included})
        results.append({"file": name, "included": included, "matches": trace})
    return {"mode": mode, "runs_on_paths": any(result["included"] for result in results), "files": results}


def git_files(repo, base, head, event):
    def git(*args):
        try:
            return subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True).stdout
        except FileNotFoundError as error:
            raise ValueError("Git is required for --base and --head") from error
        except subprocess.CalledProcessError as error:
            detail = error.stderr.decode("utf-8", errors="replace").strip()
            raise ValueError(detail or "git failed") from error

    base_sha = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip().decode("ascii")
    head_sha = git("rev-parse", "--verify", "--end-of-options", head + "^{commit}").strip().decode("ascii")
    separator = "..." if event == "pr" else ".."
    raw = git("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", base_sha + separator + head_sha, "--")
    return raw.decode("utf-8", errors="surrogateescape").split("\x00")[:-1]


def run_cases(config):
    if not isinstance(config, dict):
        raise ValueError("case file must contain a JSON object")
    mode = config.get("mode", "paths")
    rules = compile_rules(mode, config.get("patterns"))
    cases = config.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("case file must include at least one case")
    results = []
    for case in cases:
        if (not isinstance(case, dict) or not isinstance(case.get("name"), str)
                or not isinstance(case.get("expect"), bool)):
            raise ValueError("each case needs a name, files list and Boolean expect")
        result = evaluate(mode, rules, case.get("files"))
        results.append({"name": case["name"], "expected": case["expect"], **result,
                        "passed": case["expect"] == result["runs_on_paths"]})
    return {"cases": results, "passed": all(case["passed"] for case in results)}


def display(result):
    if "cases" in result:
        for case in result["cases"]:
            status = "PASS" if case["passed"] else "FAIL"
            expectation = "run" if case["expected"] else "skip"
            print(f"{status} {case['name']} (expected {expectation})")
            display(case)
        return
    prediction = "run" if result["runs_on_paths"] else "skip"
    print(f"Path filter: {prediction}")
    for item in result["files"]:
        status = "include" if item["included"] else "exclude"
        reasons = ", ".join(f"#{match['rule']} {match['pattern']!r}" for match in item["matches"])
        print(f"  {status:7} {item['file']!r} ({reasons or 'no matching rule'})")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--mode", choices=["paths", "paths-ignore"])
    parser.add_argument("--pattern", action="append", help="rule in workflow order; repeat as needed")
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--file", action="append", help="repo-relative changed file; repeat as needed")
    sources.add_argument("--base", help="base commit or ref, used with --head")
    sources.add_argument("--cases", type=Path, help="JSON test cases including patterns and expectations")
    parser.add_argument("--head", help="head commit or ref")
    parser.add_argument("--event", choices=["pr", "push"], help="PR uses three dots; existing branch push uses two")
    parser.add_argument("--repo", help="local Git checkout, default current directory")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    parser.add_argument("--require-run", action="store_true", help="exit 1 if the filter skips")
    args = parser.parse_args(argv)
    git_options = (args.head, args.event, args.repo)
    try:
        if args.cases is not None:
            if args.pattern or args.mode or any(git_options) or args.require_run:
                raise ValueError("--cases supplies configuration; combine only with --format")
            result = run_cases(json.loads(args.cases.read_text(encoding="utf-8-sig")))
            failed = not result["passed"]
        else:
            if args.base is None and any(git_options):
                raise ValueError("--head, --event and --repo require --base")
            if args.base is not None and not args.head:
                raise ValueError("--base requires --head")
            mode = args.mode or "paths"
            rules = compile_rules(mode, args.pattern)
            files = (git_files(args.repo or ".", args.base, args.head, args.event or "pr")
                     if args.base is not None else args.file or [])
            result = evaluate(mode, rules, files)
            failed = args.require_run and not result["runs_on_paths"]
    except (ValueError, OSError) as error:
        print(f"{parser.prog}: {error}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(result, indent=2))
    else:
        display(result)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
