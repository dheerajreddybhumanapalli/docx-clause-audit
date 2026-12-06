# Security policy

## Reporting a vulnerability

Please report suspected vulnerabilities privately via GitHub's ["Report a vulnerability"](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
flow on this repository, or by opening a draft security advisory. Please do not open a public
issue for an exploitable problem.

Include: what you did, the impact you believe it has, and the fixture or input that triggers it.

## Scope notes specific to this project

This repository processes **fictional** contract documents. It has no service endpoints, no
authentication and no database, so the usual web-application surface does not apply. The areas
that do matter:

- **Credential handling.** `LLM_API_KEY` / `DOCINTEL_KEY` are read from the environment only
  (`.env.example` documents the names; no values are committed). A PR that adds a real key,
  token or endpoint secret will be rejected.
- **Prompt injection through documents.** Contract text is untrusted input to `LLMJudge`. The
  system prompt instructs the model to treat the document as data, and the JSON schema constrains
  the output; a document that tries to redirect the review is a finding about the corpus, not a
  trusted instruction.
- **Artefact integrity.** Injection copies the source `.docx` and adds comments; it never rewrites
  body text. `tests/test_inject.py` asserts the body text is unchanged.
- **Dependencies.** `python-docx` and `PyYAML` are pinned; CI installs from the lockfile-free
  `pyproject.toml` with `uv sync`.

## Supported versions

`main` is the only supported version.