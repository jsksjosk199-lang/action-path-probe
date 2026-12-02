# Action Path Probe

See which changed file makes your GitHub Actions path filter run or skip a workflow. Each file's result shows the matching rules in order, including rules that reverse an earlier decision. Run the checks locally before pushing, or keep a few expected outcomes as regression cases alongside the workflow.

## Try it from this checkout

Requires Python 3.10 or later. Git is needed only when comparing commits.

```shell
python action_path_probe.py --cases examples/monorepo.json
```

```text
PASS documentation only (expected skip)
Path filter: skip
  exclude 'web/docs/help.md' (#1 'web/**', #2 '!web/docs/**')
PASS required screenshot (expected run)
Path filter: run
  include 'web/docs/screenshot.png' (#1 'web/**', #2 '!web/docs/**', #3 'web/docs/screenshot.png')
PASS active application file (expected run)
Path filter: run
  include 'web/app.py' (#1 'web/**')
```

## Use your own paths

Pass the rules in the same order as your workflow. Quote patterns in your shell.

```shell
python action_path_probe.py --pattern 'web/**' --pattern '!web/docs/**' --file 'web/docs/setup.md'
python action_path_probe.py --mode paths-ignore --pattern '**/*.md' --file src/app.py --format json
python action_path_probe.py --pattern 'web/**' --event pr --base main --head HEAD
python -m pip install .
action-path-probe --version
```

Use `--event pr` for the three-dot comparison, which is the default. Use `--event push` for a two-dot comparison of an existing branch. Local diffs count both the old and new names of a renamed file. Use explicit `--file` arguments if you already know the exact changed-file list.

Case files define `mode`, ordered `patterns`, and a list of cases. Each case contains a `name`, `files`, and Boolean `expect`. Exit codes are 0 for a completed probe or passing cases, 1 for failing cases or a skip with `--require-run`, and 2 for an input error. With no changed files, the path filter skips.

The probe covers patterns passed explicitly, including directory globstars, case-sensitive paths, negation, and the documented literal character quantifiers and ranges. The result covers the path filter only. Overall scheduling also depends on event and branch conditions, new-branch handling, and GitHub server-side changed-file limits. The CLI takes your rules as input and does not parse the workflow YAML. [GitHub workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#onpushpull_requestpull_request_targetpathspaths-ignore)

```shell
python -m unittest discover -s tests -v
```
