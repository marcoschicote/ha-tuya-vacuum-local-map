# Working in this repo

Start with [docs/PROTOCOL.md](docs/PROTOCOL.md): what the vacuum sends, and how sure we are of it. [docs/PLAN.md](docs/PLAN.md) is the plan the integration was built from. It's history: don't follow it as instructions, and don't update it.

**Where to document a change:** the reasons go in code comments and the pull request, what users will notice goes in the release notes, and open work goes in GitHub issues.

**Work as if this repo were public.** It is public, with its full history, so assume everything pushed here gets read and copied, and that deleting it later doesn't undo that. Git history, issues, PRs, CI logs and screenshots all count. Only the owner decides whether the repo is public or private.

## Rules

1. **Nothing private goes in the repo.** That means device IDs, local keys, IP addresses, Tuya user IDs, `mapId` values, real room names and real coordinates from someone's home. It applies to code, fixtures, docs, commit messages, issues, PRs, test output and images. Anonymise captures before they become fixtures: keep the structure and make up every value. Raw captures stay in `captures/`, which is git-ignored. If something private gets pushed, stop and tell the owner: a key may need rotating and history rewriting, and that's their decision.
2. **Read-only towards the vacuum.** The integration may ask for status and send heartbeats. It must never set a data point or send a command. Sending anything else needs the owner's explicit approval first, every time, including in a one-off test: a command can start the vacuum, and DP 129 wipes the map.
3. **`core/` has no Home Assistant imports.** A test enforces this. Everything that decodes, assembles or draws lives there and gets tested without Home Assistant. The HA glue on top stays thin.
4. **Never log the local key.** Redact it, the device ID and the host in diagnostics.
5. **Don't tie anything to one vacuum.** DP numbers differ by maker, so recognise frames by content (PROTOCOL, "Recognising a frame"). If a behaviour was only seen on one model, say so in a comment.
6. **Mark what you verify.** When a capture confirms or disproves something in `docs/PROTOCOL.md`, update its confidence label in the same change.
7. **Ask before posting elsewhere.** Show the owner the text before posting to another project's issues or PRs.
8. **Check the README before a release.** It must match what the release does (options, limits). The checklist is in docs/TESTING.md, "Releasing".
9. **Run the privacy check before every commit** (below), and look at any image yourself before adding it, since the check can't read images. Screenshots and sample maps must use made-up data: a real map shows the layout of someone's home.

## Checks

```sh
uv venv && uv pip install -e ".[test]"
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest
.venv/bin/python tools/check_private.py
```

`check_private.py` scans tracked and staged files, commit messages and git emails for things that look like private data. A fresh clone needs `git config user.email` set to a GitHub noreply address first, since a machine's default email can reveal its hostname. CI runs it too, but by then it's already public, so run it first. For the owner's own values, it also reads `.private-terms`, a git-ignored file with one term per line. Never commit that file, and never copy its contents anywhere.

Dependabot (`.github/dependabot.yml`) opens monthly PRs for GitHub Actions and `pyproject.toml`. The `automerge` job in `.github/workflows/ci.yml` merges them once `test`, `hassfest` and `hacs` pass, except a tinytuya update (its range is also in `manifest.json`, which Dependabot doesn't read, and it needs a check on a real vacuum) or a major version. Pin GitHub Actions to a full commit SHA with the version in a comment; hassfest and the HACS action track a branch, as their docs recommend.

## Lessons from setting this up

Things that nearly went wrong, kept here because they will again. None of them involve real values, and none should.

- **A machine's default git email can reveal its hostname and network name.** It lands in every commit and in public searches by email. Use a GitHub noreply address, set in `git config --global user.email`, before the first commit. The check fails on any other email.
- **Rewriting history is not an undo.** A pushed commit can stay reachable by its ID for good, and the CI run for it keeps listing it. Here, a rewritten history left the original commit fetchable by its ID, and the only sure fix was a new repository. Prevent leaks instead of cleaning them up, and let the owner decide how to clean up.
- **GitHub builds commits in your name, with your account's email.** A pull request's CI checks out a merge commit GitHub makes, and its Merge and Squash buttons write one too. If the account's commit email is private, they carry it. Turn on "Keep my email addresses private" and "Block command line pushes that expose my email" in the account's email settings before the first pull request, and check `refs/pull/N/merge` on a throwaway one. `check_private.py` skips only that temporary merge commit, on `pull_request` runs.
- **A shallow checkout hides history.** `actions/checkout` fetches one commit by default, so a check on emails or commit messages sees only the tip. CI uses `fetch-depth: 0`.
- **A failing check can print the thing it found.** Make a check report where, not what, and delete the logs of any run that printed a private value.
- **Scripts written against a real device tend to have its ID, host or key hardcoded.** Take them from environment variables, as `tools/capture.py` does.
- **Command output ends up in logs and transcripts.** Don't print device IDs, keys or hosts, not even while debugging.
- **Shifting or scaling a real map still shows the home's layout.** Generate made-up coordinates for fixtures and samples.
- **Look at the real thing before writing about it.** Several message shapes here came from notes, and the raw captures were gone. Keep anonymised fixtures, so the formats stay checkable.

Home Assistant tests (in `tests/ha/`) need `pytest-homeassistant-custom-component` and `tinytuya`, which the `test` extra installs. Without Home Assistant, `pytest` skips `tests/ha/` and the core tests still run.
