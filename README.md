# ☕ Brewline: a GitHub Issues & Projects demo

[![CI](https://github.com/speakmin-test-organization/issues-and-projects-demo/actions/workflows/ci.yml/badge.svg)](https://github.com/speakmin-test-organization/issues-and-projects-demo/actions/workflows/ci.yml)

Brewline is a tiny coffee-ordering library. The code is deliberately small. The point of this repository is the
**work around the code**: issues, sub-issues, issue types and fields, milestones, pull requests, and a GitHub
**Project** that ties everything together.

> **The story:** the shop shipped its ordering MVP (**v0.1**, closed), is in the middle of **v0.2 (Loyalty & Promotions)**,
> and is planning **v1.0 (public launch)**. Everything you see is the paperwork of that journey.

## 🗺️ Feature map

### GitHub Issues

| Feature | Where to see it |
| ------- | --------------- |
| **Issue forms** (structured YAML templates) | [New issue](../../issues/new/choose) → Bug, Feature, Task, Epic. Source: [`.github/ISSUE_TEMPLATE/`](.github/ISSUE_TEMPLATE) |
| **Markdown template** + `config.yml` (blank issues off, contact links) | The *Question* template and the links at the bottom of the chooser |
| **Issue types** | [`type:Bug`](../../issues?q=is%3Aissue%20type%3ABug) · [`type:Feature`](../../issues?q=is%3Aissue%20type%3AFeature) · [`type:Task`](../../issues?q=is%3Aissue%20type%3ATask) |
| **Issue fields** (org-wide Priority, Effort, Start/Target date) | Sidebar of [#13](../../issues/13) (Urgent) |
| **Labels** (areas, `needs-triage`, `blocked`, `good first issue`…) | [Labels](../../labels) |
| **Milestones** with due dates & progress | [v0.1 (closed, 100%)](../../milestone/1) · [v0.2](../../milestone/2) · [v1.0](../../milestone/3) |
| **Sub-issues** (parent/child with progress) | Epics [#1](../../issues/1), [#7](../../issues/7), [#14](../../issues/14), [#18](../../issues/18). Two levels deep: [#18](../../issues/18) → [#21](../../issues/21) → [#22](../../issues/22) |
| **Issue dependencies** (blocked by / blocking) | [#11](../../issues/11) is blocked by [#10](../../issues/10) and [#13](../../issues/13); [#16](../../issues/16) by [#15](../../issues/15) and [#17](../../issues/17) |
| **Rich Markdown**: task lists, Mermaid, alerts, tables, `<details>` | [#7](../../issues/7) (Mermaid + alerts), [#13](../../issues/13) (details + table) |
| **Mentions & cross-references** | [#8](../../issues/8), [#13](../../issues/13) |
| **Linked PRs & closing keywords** | [#33](../../pull/33) closes [#3](../../issues/3); [#34](../../pull/34) fixes [#5](../../issues/5) |
| **Branch from issue** ("Development" sidebar) | [#8](../../issues/8) → [#35](../../pull/35), [#15](../../issues/15) → [#36](../../pull/36) (draft) |
| **Close reasons**: completed, duplicate, not planned | [#2](../../issues/2) · [#30](../../issues/30) (duplicate of #26) · [#31](../../issues/31) (not planned) |
| **Pinned issues** | Top of the [issue list](../../issues) |
| **Reactions** | [#13](../../issues/13), [#26](../../issues/26), [#28](../../issues/28) |
| **Good first issue / help wanted** | [#28](../../issues/28), [#12](../../issues/12) |
| **Issue ↔ Discussion** | [#29](../../issues/29) is a conversion candidate; see [Discussions](../../discussions) |
| **Assign to Copilot** | Assign [#28](../../issues/28) to **Copilot** and watch it open a PR |
| **Automation with Actions** | [`triage.yml`](.github/workflows/triage.yml) auto-labels new issues; [`stale.yml`](.github/workflows/stale.yml) closes stale ones |

### GitHub Projects (**Brewline Roadmap**, org members only)

| Feature | What's configured |
| ------- | ----------------- |
| **Table, Board and Roadmap layouts** | 11 saved views: All items, Triage, Backlog, Sprint board, Roadmap, Hierarchy, Bugs, Blocked, Pull requests, My items, By sprint |
| **Custom fields**: every type | Status (single select), **Sprint** (iteration with a holiday break), Area (single select), Points (number), Notes (text), Review by (date) |
| **Issue fields in a project** | Priority, Effort, Start date, Target date appear as columns |
| **Filtering, sorting, grouping, slicing** | Backlog (group by Area), Bugs (`type:Bug`), Sprint board (`sprint:@current`), My items (`assignee:@me`) |
| **Hierarchy** | *Parent issue* and *Sub-issues progress* in the Hierarchy view |
| **Draft issues** | Three drafts that live only in the project |
| **Issues *and* pull requests together** | 32 issues + 4 PRs + 3 drafts |
| **Status updates** | *On track* / *At risk* history in the project header |
| **README & description** | Project settings |
| **Insights (charts)** | Burn-up and custom charts |
| **Built-in workflows & auto-add** | Project → **Workflows** |
| **Actions + API automation** | [`add-to-project.yml`](.github/workflows/add-to-project.yml) |

## 🧪 The code

```bash
python -m pip install pytest
python -m pytest
```

`brewline/` contains `menu.py`, `cart.py`, `loyalty.py` and (on a draft PR) `promo.py`. Some bugs in the issue tracker
are real: try `Cart().receipt()` to reproduce [#26](../../issues/26).

## 🔁 Resetting the demo

The **Reset demo** workflow (Actions → *Reset demo* → *Run workflow*) puts the repo and the project back to the saved
baseline, so you can rehearse again and again:

- `main` gets one new commit that restores the files from the [`demo-baseline`](../../tags) tag (no history rewrite).
- The loyalty pull request is recreated (branch `8-earn-loyalty-points`, same title and body, "Closes #8", ready for review) and labeled `demo-payoff`.
- Everything in [`.github/demo/baseline.json`](.github/demo/baseline.json) is restored: issue state, status, fields, labels, relations, pins and every project item's field values.
- Whatever the demo created is deleted: new issues and sub-issues, Copilot's pull request, extra project items, status updates and discussions.
- Optional `demo_date` shifts sprints, milestones and issue dates so that day looks like "today".

Run it as a **dry run** first (the default): it only prints, and lists in the job summary, what would change. To run it for real, untick *dry run* and type `RESET`.

**One-time setup:** create a [fine-grained token](https://github.com/settings/personal-access-tokens/new) owned by `speakmin-test-organization`, limited to this repository, with **Contents**, **Issues**, **Pull requests** and **Workflows**: read and write, plus organization **Projects**: read and write (optionally **Discussions**: read and write). Save it as the repository secret `DEMO_TOKEN`. `GITHUB_TOKEN` cannot be used: it cannot edit organization projects, and pull requests it opens do not trigger CI.

**After you change the demo on purpose** (new issue, new project field, new sample code): run `python .github/demo/reset.py snapshot` with your own `gh` login, commit `baseline.json`, then move the tag with `git tag -f demo-baseline HEAD && git push -f origin demo-baseline`. The reset never rolls back `.github/demo/` or `reset-demo.yml`.

Still by hand: turn project built-in workflows back **off** (the API cannot toggle them), and anything the job summary lists under *Still needs doing by hand*.

## 🤝 Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how issues, labels and pull requests are used here.
