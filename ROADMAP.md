# What could come next

Nothing here has a date. If you want to take something on, open an issue first so that nobody does it twice.

## Good places to start

- Leave more private files out of the index by default, such as `.netrc` and `id_rsa`.
- Support Git's `[[:alpha:]]` style classes in ignore files.
- Add a language. [CONTRIBUTING.md](CONTRIBUTING.md#common-changes) lists the steps.

## Larger work

- Build and test on macOS.
- Support Python 3.15 once Tree-sitter has a build for it.
- Use native file notifications on Windows. `watch` checks for changes on a timer there.
- Improve scopes, overloads and import handling for each language.
- Test embeddings with real local models.
- Try the Blood UI renderer in place of Tk.
