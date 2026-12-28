# Contributing to Hyprfall

Thanks for helping. Hyprfall is [Freefall](https://github.com/walidboulanouar/freefall) made to work on Hyprland. What it adds is in `src/freefall/talk/` and in the files named `*linux*`, `_hyprland.py` and `_wayland.py`. Everything else is Freefall's code: a change to that belongs in the original project, and so does anything for the Mac or Windows. This repository is for Linux only.

Pull requests go to the branch `linux-hyprland`. A few rules keep this safe to run on people's machines.

For a change to `hyprfall talk` these are the tests that matter. They need no microphone, no Claude and no running Hyprland:

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -e ".[dev,local-stt]"
.venv/bin/python -m pytest tests/test_talk_*.py tests/test_linux_*.py tests/test_new_name.py tests/test_gate_shell_text.py
ruff check . && ruff format --check .
```

One test in the full suite fails if your clone also has Freefall as a remote: `test_this_tree_is_never_laxer_than_mains_tree` compares the safety rules with Freefall's newest ones, and those are stricter ([SECURITY.md](SECURITY.md) says where). In a plain clone it is skipped, and says why. It is left as it is on purpose.

What is refused as text is in `src/freefall/safety/shell_text.py` and `gate.py`, and once more in Rust in `clients/brain/gate`. Both read the list in `clients/brain/gate/tests/fixtures/shell_text_cases.json`: add a line there for each change, one that is refused and one that is not. Test the check only, never run such a command.

## Taking changes from Freefall

The files for the Mac and Windows were removed in 0.8.2, so a plain merge of Freefall's `main` no longer works without care:

- Git reports a conflict for each removed file that Freefall has changed since. Leave those files deleted.
- New files for the Mac or Windows come in without a conflict (`app/`, `clients/windows/`, `packaging/homebrew/`, `act/windows.py`, `act/quartz.py` and the like). Delete them again, and what refers to them in the Makefile, the workflows and `pyproject.toml`.
- What stays on purpose is the *rules* for those systems in the safety gate, the key names and the protocol (`safety/gate.py`, `act/keys.py`, `platforms.py`, `clients/brain/gate`). They are shared, checked against recorded cases, and taking them out would make the gate harder to compare with Freefall's.
- Taking over single commits is easier than merging. Run the full test suite afterwards.

The rest of this page comes from Freefall and still holds for the shared code.

## Setup

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest
```

## The merge gate: `make ci`

Nothing merges unless `make ci` passes. CI runs the same targets, one job per
part, on every pull request. It stops at the first problem:

| Part | Target | What it checks |
| --- | --- | --- |
| Lint | `make ci-lint` | `ruff check`, `ruff format --check`, `cargo fmt --check`; mypy prints its error count (report only for now) |
| Schema | `make ci-schema` | the protocol schema is valid, its examples validate, the brain's frames match it |
| Python | `make ci-python` | every test, with the line coverage |
| Rust | `make ci-rust` | `cargo clippy -D warnings`, every Rust test |
| Security | `make ci-security` | gitleaks on the full history; pip-audit on every pin and lock; cargo-deny (advisories, licenses, crates.io only); actionlint, zizmor and the workflow policy; the leak scan |

`make fmt` formats Python and Rust and applies the safe lint fixes. The tools
are pinned and checksum-verified into `.tools/` by `scripts/ci/tools.sh`
(`make tools`); Rust is the pinned toolchain from rustup (`rustup toolchain
install 1.98.1 --component clippy,rustfmt`).

Run `make tools` to install the full set. Individual CI targets install only
their required binaries and share the same pinned Python tools environment
when needed. The standalone `make ci-leaks` and `make ci-conflicts` scans
use an existing project interpreter or Python 3.11+ on the path.
`make ci-workflows` checks the tool selection. To run just that check
offline, use `sh scripts/ci/test_tools.sh`.

Workflow policy (checked by `make ci-workflows`): no `pull_request_target`,
every action pinned by full commit SHA, a read-only token by default, a
timeout on every job, no `continue-on-error`.

A test that runs over 2 minutes stops pytest with every thread's traceback
(`tests/hang_guard.py`), so a hang fails its job fast instead of at the job's
time limit. A test that needs longer says so with
`@pytest.mark.timeout_s(seconds)`; `FREEFALL_TEST_TIMEOUT_S=0` turns the limit
off for a debugger. Coverage (`make ci-python`) makes tests slower and CI
runners are slower still, so mark any test that takes over 40 s under
`make ci-python` (`--durations=40` lists them). In a test that makes many calls,
share one event loop (`asyncio.Runner`, as in `tests/test_gate_always_ask.py`)
rather than an `asyncio.run` per call.

## What a change has to keep

- **The safety gate holds.** It asks before sending a
  message or email, deleting, purchases and payments, and entering
  credentials. No answer within 60 s means no, a client with no screen
  answers no unless told otherwise, and Space or Return asks when Freefall
  cannot tell what it would press. Quitting an app or closing a window or
  tab asks even with confirmations off. Details: [SECURITY.md](SECURITY.md).

## Rules

1. **Tests stay offline.** No network, no real screen injection. Use `providers/fake.py`, `decide/fake.py`, `httpx.MockTransport` and synthetic frames.
2. **Dry-run stays the default.** Anything that injects input must go through `act/executor.py`, the safety gate and the kill switch.
3. **No vendor SDKs.** Provider adapters use httpx directly and follow `providers/base.py` (`create(model, config)`, set `self.timing`, never put keys in errors).
4. **No remote telemetry or analytics,** ever. Local JSONL only.
5. **Pin exact versions** for any new dependency and explain why it is needed.
6. **No secrets in code, tests, fixtures or git history.**

## Adding a provider

1. Add `src/freefall/providers/<vendor>.py` with `create(model, config) -> Provider`.
2. Register the vendor alias in `providers/__init__.py` (`VENDORS`).
3. Add a key env var default in `config.py` (`DEFAULT_KEY_ENVS`) and a base URL if needed.
4. Add a mocked streaming test in `tests/test_providers.py`.

## Adding a decider

Implement `decide/base.py`'s `Decider` protocol in `decide/<name>.py` with `create(spec_rest, config)`, register it in `decide/__init__.py`, and test it with a mocked transport.

## The Rust parts

`clients/` holds Freefall's own Linux client and the Rust copy of the gate and
the line parser. `hyprfall talk` does not use them. `make test-clients` runs
their tests, [clients/README.md](clients/README.md) describes them. The wire
protocol is `protocol/freefall-protocol.v1.json`: change it first, then the
brain and the client (`make test-protocol`).

## Style

Python 3.11+, type hints, small modules, plain docstrings that say why. Run `make ci` before sending a change.
