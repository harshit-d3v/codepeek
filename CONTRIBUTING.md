# Contributing to CodePeek

Thank you for helping. Bug reports, small fixes and documentation are all welcome. Please follow the [code of conduct](CODE_OF_CONDUCT.md).

- **Found a bug or have an idea?** [Open an issue](https://github.com/harshit-d3v/codepeek/issues/new/choose). A few lines of code that show the problem help most.
- **Found a security problem?** Report it [privately](SECURITY.md), not in an issue.
- **Want to change something large?** Open an issue first, so we can agree on it before you do the work. [ROADMAP.md](ROADMAP.md) has ideas.

## Change the Python code

Most changes need no compiler. You need Git and Python 3.12, 3.13 or 3.14. You also need the library and packages from the [latest release](https://github.com/harshit-d3v/codepeek/releases/latest), so [install CodePeek](README.md#install) first. Then fork the repository, clone your fork and copy both into it. Use a different folder from the installed `codepeek`.

On Windows, in PowerShell:

```powershell
git clone https://github.com/YOUR-NAME/codepeek codepeek-dev
cd codepeek-dev
Copy-Item -Recurse "$HOME\codepeek\.deps", "$HOME\codepeek\peek.dll" .
python -m unittest discover -s tests
```

On Linux:

```sh
git clone https://github.com/YOUR-NAME/codepeek codepeek-dev
cd codepeek-dev
cp -r ~/codepeek/.deps ~/codepeek/libpeek.so .
python3 -m unittest discover -s tests
```

The tests take a few minutes. To run one, add `-k` and part of its name. To try your change, run the `codepeek` file in your clone.

This works while the `.blood` files match the release. If they have changed since, or you want to change them, [build from source](#build-from-source).

## Open a pull request

1. Create a branch from the latest `main`. Keep one change per pull request.
2. Add a test that fails without your change. Documentation needs none.
3. Add a line to the top section of `CHANGELOG.md` if people will notice the change.
4. Open the pull request against `main` and say what you tested.

GitHub Actions then builds and tests your change on Linux and Windows, so you don't need both. The maintainer starts that run for people from outside the project. CodeRabbit, an automated reviewer, also comments. Fix what it gets right and say why you disagree with the rest.

You may use an AI assistant. Read and test what it writes, because you answer for the change.

By contributing, you agree that your work is under the [MIT licence](LICENSE).

## Common changes

- Add a language by verifying a grammar and pinning its wheel, mapping extensions in parser.blood, registering the grammar in syntax.py and adding declaration examples to tests/languages.txt. Inspect the actual node fields before mapping them.
- Parser adapters emit tag, name, one-based line and byte column, end line, zero-based start and exclusive end bytes, and alias. Update scope.blood and the PARSER revision in adapter.py together. Test malformed syntax and duplicate definitions.
- To add a read-only MCP tool, extend TOOLS, schema and load in mcp_tools.py, then check the operation name and projection in mcp_batch.py. Add subprocess tests for validation, discovery, invocation and repository isolation.
- Never point build tools at a repository you only want to index.
- For releases, run the complete test suite in a clean checkout, inspect git status, verify benchmark output and bump package, CLI and server versions together. Do not distribute indexes, local dependency trees or environment paths as release binaries. Only publish the zips that GitHub Actions builds.

## Website

The site at https://codepeek-hazel.vercel.app is the static folder `site/`, with no build step. Preview it with `python3 -m http.server --directory site`. To publish, run `vercel link --project codepeek` once in that folder, then `vercel deploy --prod`. Update its figures when `benchmarks/` changes.

## Troubleshooting

If Clang cannot start, set BLOOD_CC to a supported Clang or put clang on PATH. If libpeek.so is missing, run make. If Python reports missing modules, install requirements.txt into .deps using the same Python interpreter as the launcher. SQLite must support FTS5. If an index is corrupt or from a different root, keep a backup and use a fresh --cache. For a stale source error run index again. After ignore file or grammar changes, use index --rebuild. Run the CLI without ui on headless hosts.

## Build from source

On Linux, use the [official Blood release](https://github.com/anomalyco/blood/releases/tag/v0.0.23) with its adjacent std-store, Clang 19, make, Git, Python 3.12 with pip and SQLite FTS5. Tested on Debian 13 x86-64. Tk is optional. Run from a trusted checkout.

```sh
./scripts/install.sh
export PATH="$PWD:$PATH"
codepeek doctor
cd fixtures/example
codepeek init
codepeek index .
codepeek stats
codepeek search login
codepeek definition login
codepeek references login
codepeek callers login
codepeek dependencies src/auth.py
codepeek context "authentication flow"
```

The fixture has four Python files. Look for login at src/auth.py line 3, calls from handle_request and test_login, and a dependency on src/identity.py. The CLI launcher loads libpeek.so relative to itself. Keep it with its checkout.

On Windows, use Git, the GitHub CLI and Python 3.12.4 to 3.14 from python.org. GitHub Actions compiles and tests `peek.dll`, so you need no compiler. In PowerShell, from the checkout:

```powershell
$run = gh run list --workflow build.yml --commit (git rev-parse HEAD) --status success --limit 1 --json databaseId --jq '.[0].databaseId'
if ($run) { gh run download $run --name codepeek-windows-x86_64 } else { 'No successful build for this commit yet' }
python -m pip install --only-binary :all: --target .deps -r requirements.txt
function codepeek { python -I C:\path\to\checkout\codepeek @args }
codepeek doctor
```

The build has to match your commit, so wait for it after a push. Artifacts expire after 90 days, after which you can rerun the workflow. Delete the old `peek.dll` before you download a new one, because `gh` does not overwrite it. To compile it yourself, install Blood's Windows release, Clang 16 or later and the Visual Studio C++ Build Tools, then run `blood build codepeek --emit cdylib --emit-header peek.h -o peek.dll`.

## Releases

Push a tag such as `v0.1.1` that matches `codepeek version`. The build workflow runs every check, then attaches `codepeek-windows-x86_64.zip` and `codepeek-linux-x86_64.zip` to the GitHub Release for that tag. It creates the release if there is none.

`scripts/package.sh` builds each zip from the licence, the third-party notices, the launcher, the Python modules, the library and `requirements.txt`. Only google-re2 and tree-sitter have a separate build per Python version, so the zip carries both for 3.12, 3.13 and 3.14. The script then unzips the result into an empty folder and runs `doctor`, `index` and a query with each version. To support another Python version, add it to both `package.sh` lines in the workflow and to the message at the end of `codepeek`.

## GitHub Actions

Every pull request builds with the pinned Blood release on Linux and Windows. Linux runs `make verify`. Windows builds `peek.dll`, then runs the native tests, the Python tests and the desktop smoke test. Both then build the release zip and test it. Each run keeps the built library and the zip as artifacts, so you can get one without a local Blood or Clang install.

## CodeRabbit reviews

`.coderabbit.yaml` asks for a review of every pull request, drafts included, and of each new commit. To request a full review, comment `@coderabbitai full review`.

## End-to-end checks

Run `make e2e` to launch the CLI on an isolated copy of the example, query all 18 MCP tools over stdio and keep a reader open across edits and rebuilds. The tests reject stale context and invalid tool parameters. Add `CODEPEEK_OPENCODE=/absolute/path/to/opencode make e2e` to verify the checked-in configuration with an installed OpenCode client. This uses a temporary home and checks for an actual connected status, since the client can return success even for failed connections. No model inference is requested.
