# Contributing to claude-ffmpeg-production

Corrections backed by primary documentation, reproducible bug reports and tested examples are the most useful contributions to this skill.

## Ground rules

- One topic per pull request.
- Technical claims need a source. Add or update the row in `references/sources.md` and record the date you checked it.
- Scripts and examples must run. State the exact commands and tool versions you used. Label anything you could not run "Documented, not tested".
- Keep `SKILL.md` short. Detail belongs in `references/`, and `SKILL.md` must say when to read each file.
- No filler, no marketing language, no invented results or statistics.
- Stay inside this skill's scope. The README's Related skills section lists where neighbouring topics live.

## Set up and run the checks

```bash
git clone https://github.com/cbevss/claude-ffmpeg-production.git
cd claude-ffmpeg-production
python -m pip install -r tests/requirements.txt
python scripts/validate.py
python -m pytest tests -q
```

`scripts/validate.py` checks the frontmatter, file references, links, script syntax and repository hygiene. The same two commands run in GitHub Actions on every push and pull request.

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/): `fix: correct frame conversion for fractional frame rates`, `docs: add a troubleshooting entry for banding`, `feat: add a rim light preset`.

## Reporting problems

Open an issue with the bug report or feature request form. For wrong guidance, link the documentation that shows the correct behaviour.

## Licence

By contributing you agree that your contribution is released under the [MIT License](LICENSE).
