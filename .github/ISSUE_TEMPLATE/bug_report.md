---
name: Bug report
about: Something produces the wrong verdict, the wrong anchor, or crashes
labels: bug
---

## What you ran

```bash
clause-audit review --contracts ... --checksheet ... --out ...
```

## What you expected

<!-- The verdict / article you expected, and why. -->

## What happened

<!-- The comment text, or the traceback. -->

## Which document

- [ ] `fixtures/tpa-01.docx`
- [ ] `fixtures/tpa-02.docx`
- [ ] `fixtures/tpa-03.docx`
- [ ] my own contract (describe the clause shape, do **not** paste client text)

## Environment

- Python version:
- `clause-audit --help` works:
- judge backend (`offline` / `llm`):