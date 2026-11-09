# Skill Update Notifier

English | [简体中文](README.zh-CN.md)

**0.3.0-beta.1 — public-source checks, first-use host profiles, optional Codex reminders.**

Review confirmed GitHub or SkillHub sources before deciding whether to update a skill. This beta checks only the skills the user names. It does not install, overwrite, or publish updates.

## What changed

- A real `--public-only` CLI path compares public snapshots without reading installed skills. A local comparison remains a separate, explicitly authorized action.
- First use selects a route from observed capabilities and saves a short local entry outside the package. Later use reads the small profile instead of repeating the whole host assessment. Environment changes invalidate the route; a host without persistent storage gets an explicit fallback.
- Product names do not establish capabilities. Codex, Grok Bot, Yuanbao and Doubao deployments may differ; none is claimed supported merely by its name.
- The optional Codex extension adds source registration, deduplication, independent check/reminder intervals and saved postpone/skip/off choices. It requires deliberate setup and native Hook review.
- The hardened runtime retains pinned hashes, bounded Git operations and isolated startup. Reminder registration, checks, task completion and Stop do not read tracked skill directories. Model-recorded use is not complete telemetry.

## Install and use

Download [v0.3.0-beta.1](https://github.com/NickQin001/skill-update-notifier/releases/tag/v0.3.0-beta.1) and copy the complete `skill-update-notifier/` directory to a skill location actually supported by your assistant. Preserve `scripts/` and `references/`. Back up and review an existing installation before replacing it.

Ask the assistant to use the skill. [SKILL.md](skill-update-notifier/SKILL.md) routes first-use setup and ordinary checks. A first-use profile is local to the user's environment; the package contains no author's profile or account configuration.

Python 3.10+ is required for standalone checks; Git is also required for GitHub sources. The Codex setup helper needs Python 3.11+. There are no third-party Python runtime dependencies.

From the installed skill directory, with the source and subdirectory already confirmed:

```text
python scripts/check_updates.py --public-only --repo <CONFIRMED_GITHUB_URL> --subdir <CONFIRMED_SUBDIRECTORY> --source-confirmed --format json
python scripts/check_updates.py --public-only --skillhub-slug <CONFIRMED_SLUG> --source-confirmed --format json
```

Replace those explanatory placeholders with verified values. `--source-confirmed` records the caller's evidence; it does not discover provenance. Without an evidenced baseline, the first result establishes a public observation, not that the installed copy is outdated. See [CLI documentation](skill-update-notifier/references/usage.md).

The optional [Codex setup](skill-update-notifier/references/first-use.md) refuses to overwrite an existing reminder installation or state. Existing users need a reviewed migration and renewed native trust, not an automatic upgrade. Profile reuse never grants permission to read other local skills.

## Evidence and limits

123 offline tests passed on Windows/Python 3.13 before publication; live public GitHub and SkillHub reads also succeeded. An independent pass exercised 13 scenarios on the earlier combined core; the subsequently added host-profile feature received main-process tests only. See [VALIDATION.md](VALIDATION.md).

Actual host loading, native reminder delivery, other operating systems and measured token savings remain unverified. Required runtime hash checks are not skipped to save tokens. The packaged instructions and CLI messages are mainly Chinese.

```text
python -B -X utf8 -m unittest discover -s tests -v
```

Report concrete, redacted feedback through [Issues](https://github.com/NickQin001/skill-update-notifier/issues). Do not include credentials, personal paths or private skill contents. MIT license.
