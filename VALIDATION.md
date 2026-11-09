# Validation — 0.3.0-beta.1

Validation date: 2026-11-09. This is a beta, not a claim of complete host compatibility.

- 123 offline tests passed, with zero failures, errors or skips, on Windows / Python 3.13.
- Tests cover public-only source checks, local comparison, provenance boundaries, reminder deduplication and choices, old-cache isolation, pinned startup, resource budgets, setup refusal for existing state, first-use profile reuse, environment invalidation and backup on explicit refresh.
- A separate reviewer exercised 13 scenarios on the earlier combined core. Its final narrative report was incomplete; the host-profile feature was added later and did not receive an independent review.
- Live GitHub check: own-your-view, observed v0.1.1 commit to v0.1.3 commit 6aa0962eebdd88ae69785d488a7ef3a7ecafa0d5; upstream_changed, local_compared=false.
- Live SkillHub check: skill-update-notifier public default 0.2.1 compared with 0.2.1; identical public file lists, comparison_only, no local read.
- Host-profile CLI init/read succeeded in an isolated preview. This did not install a startup route in a real host.
- Python AST, strict UTF-8, local Markdown links and package allowlist checks passed.
- The official skill-creator YAML validator could not run in the test interpreter because PyYAML was absent. Required frontmatter was manually checked; platform metadata is separately checked by the SkillHub CLI.
- Distribution archives are verified by member list and byte-for-byte readback. SHA256SUMS.txt accompanies the release.

## Not established

Actual Grok Bot/Yuanbao/Doubao capabilities or automatic profile loading; actual Codex native Hook delivery in the new version; other operating systems; measured token savings; automated migration from an older reminder installation.

The ordinary checker and host-profile helper do not upload local skill contents. Codex setup is optional and changes local configuration only when requested; native trust must be reviewed by the user. Existing reminder state is refused by the first-use helper.

Run from the repository root:

```text
python -B -X utf8 -m unittest discover -s tests -v
```

Tests use synthetic data and isolated directories. tests/legacy_support contains historical helpers solely for compatibility regressions; it is not an installation or migration entrypoint and is excluded from the installable SkillHub package.
