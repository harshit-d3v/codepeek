# Security

## Report a problem

Please don't open a public issue for a security problem. Open the repository's **Security** tab and choose **Report a vulnerability**. Only the maintainer can read the report.

Say which version you use, what you did and what happened. A small example repository helps most. One person maintains CodePeek, so a reply can take a few days.

Fixes go into the newest release only.

## What counts

CodePeek reads repositories that you may not trust. These are security problems:

- Indexing or querying a repository runs its code.
- CodePeek reads or writes files outside the repository and its own cache folder.
- CodePeek connects to anything other than the Ollama port on your own computer.
- A repository or an MCP request keeps CodePeek busy without end, or makes it use all memory.

## What to know

- The index holds a plain-text copy of your source, in the `.codepeek` folder or the folder you pass to `--cache`. It is private to your user account.
- Your assistant receives the code it asks CodePeek for, and may send it to its own provider.
- An ignored file stays out of the index. List anything private in `.gitignore` or `.codepeekignore` before you index.
