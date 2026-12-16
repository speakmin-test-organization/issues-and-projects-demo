# Contributing to Brewline

This repository is a **demo** used to explore GitHub Issues and GitHub Projects. The process below is the
one the demo project models.

## Filing work

| I want to…                         | Use                                  |
| ---------------------------------- | ------------------------------------ |
| Report something broken            | **🐛 Bug report** form (type: Bug)    |
| Suggest a customer-facing change   | **✨ Feature request** form (type: Feature) |
| Track an engineering chore         | **🧱 Task** form (type: Task)         |
| Plan a large initiative            | **🏔️ Epic** form (Feature + `epic` label), then break it into **sub-issues** |
| Ask an open-ended question         | **Discussions**                      |

## Triage

1. New issues land in the **Triage** column of the [Brewline Roadmap](https://github.com/orgs/speakmin-test-organization/projects/4) project.
2. A maintainer sets **Priority** and **Effort** (organization-level *issue fields*), an **Area**, and removes `needs-triage`.
3. Work that is planned gets a **milestone** (release) and a **Sprint** (iteration).

## Pull requests

- Branch from the issue (**Development → Create a branch**) so the link is automatic.
- Use a closing keyword in the PR description (`Closes #123`) so the issue closes on merge.
- Open a **draft** PR early; mark it ready when tests pass.

## Labels

| Label | Meaning |
| ----- | ------- |
| `needs-triage` | Not yet reviewed by a maintainer |
| `blocked` | Waiting on another issue (also see *Blocked by* relationships) |
| `epic` | Parent issue that groups sub-issues |
| `area: …` | Product area |
| `customer-reported` | Came from a real customer |
| `tech-debt` | Internal clean-up |
