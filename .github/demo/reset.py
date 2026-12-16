#!/usr/bin/env python3
"""Put the Brewline demo (this repo + org project #4) back to its saved baseline.

    python .github/demo/reset.py snapshot                 # save the live state to .github/demo/baseline.json
    python .github/demo/reset.py reset                    # dry run: print what would change
    python .github/demo/reset.py reset --apply            # do it
    python .github/demo/reset.py reset --demo-date 2027-01-20   # also shift dates so that day looks like "today"

Needs `gh` and a token in GH_TOKEN (see the README, "Resetting the demo").
The Reset demo workflow runs this script; read-only commands need no other setup.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

OWNER = "speakmin-test-organization"
REPO = "issues-and-projects-demo"
FULL = f"{OWNER}/{REPO}"
PROJECT_NUMBER = 4
BASE_TAG = "demo-baseline"
PAYOFF_LABEL = "demo-payoff"
PAYOFF_BRANCH = "8-earn-loyalty-points"
MAIN_BRANCH = os.environ.get("DEMO_MAIN_BRANCH", "main")  # override only to test against a scratch branch
API_VERSION = "2026-03-10"
BASELINE_FILE = Path(__file__).with_name("baseline.json")
# The reset never rolls these back, so you can keep improving the reset itself.
EXEMPT_PATHS = (".github/demo/", ".github/workflows/reset-demo.yml")
NATIVE_TYPES = {"SINGLE_SELECT", "ITERATION", "NUMBER", "TEXT", "DATE"}
OPEN_STATUSES = {"Draft", "Backlog", "Todo", "In progress", "In review"}
# A rehearsal creates a handful of things. More than this means the baseline is probably wrong, so stop.
MAX_DELETIONS = 10


# ----------------------------------------------------------------------------- GitHub API
class ApiError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _run_gh(args, body=None):
    for attempt in range(4):
        r = subprocess.run(["gh", *args], input=json.dumps(body) if body is not None else None,
                           capture_output=True, text=True)
        text = (r.stderr or "") + (r.stdout or "")
        retry = r.returncode != 0 and re.search(r"HTTP (429|502|503|504)|secondary rate limit|abuse detection", text)
        if not retry or attempt == 3:
            return r
        time.sleep(5 * (attempt + 1) ** 2)
    return r


def rest(method, path, body=None, ok=()):
    """REST call. Returns parsed JSON (None for empty bodies and for HTTP codes listed in `ok`)."""
    args = ["api", "-X", method, path, "-H", "Accept: application/vnd.github+json",
            "-H", f"X-GitHub-Api-Version: {API_VERSION}"]
    if body is not None:
        args += ["--input", "-"]
    r = _run_gh(args, body)
    if r.returncode != 0:
        m = re.search(r"HTTP (\d{3})", (r.stderr or "") + (r.stdout or ""))
        status = int(m.group(1)) if m else None
        if status in ok:
            return None
        detail = (r.stdout or r.stderr).strip().replace("\n", " ")[:300]
        raise ApiError(f"{method} {path} failed (HTTP {status}): {detail}", status)
    out = r.stdout.strip()
    return json.loads(out) if out else None


def rest_list(path):
    items, page = [], 1
    sep = "&" if "?" in path else "?"
    while True:
        chunk = rest("GET", f"{path}{sep}per_page=100&page={page}")
        items += chunk
        if len(chunk) < 100:
            return items
        page += 1


def gql(query, **variables):
    r = _run_gh(["api", "graphql", "--input", "-"], {"query": query, "variables": variables})
    try:
        out = json.loads(r.stdout) if r.stdout.strip() else {}
    except json.JSONDecodeError:
        out = {}
    if r.returncode != 0 or out.get("errors"):
        detail = json.dumps(out.get("errors")) if out.get("errors") else (r.stderr or r.stdout)
        raise ApiError(f"GraphQL failed: {detail.strip()[:400]}")
    return out["data"]


# ----------------------------------------------------------------------------- collecting live state
ITEM_FRAGMENT = """id isArchived
  content{__typename ... on Issue{number} ... on PullRequest{number} ... on DraftIssue{title body}}
  fieldValues(first:40){nodes{__typename
    ... on ProjectV2ItemFieldSingleSelectValue{name field{... on ProjectV2FieldCommon{name}}}
    ... on ProjectV2ItemFieldIterationValue{title field{... on ProjectV2FieldCommon{name}}}
    ... on ProjectV2ItemFieldNumberValue{number field{... on ProjectV2FieldCommon{name}}}
    ... on ProjectV2ItemFieldTextValue{text field{... on ProjectV2FieldCommon{name}}}
    ... on ProjectV2ItemFieldDateValue{date field{... on ProjectV2FieldCommon{name}}}
  }}"""

PROJECT_QUERY = """query($o:String!,$n:Int!){organization(login:$o){projectV2(number:$n){
  id title shortDescription readme public
  fields(first:60){nodes{__typename
    ... on ProjectV2Field{id name dataType}
    ... on ProjectV2SingleSelectField{id name dataType options{id name}}
    ... on ProjectV2IterationField{id name dataType configuration{duration
      iterations{id title startDate duration} completedIterations{id title startDate duration}}}}}
  workflows(first:50){nodes{id name number enabled}}
  statusUpdates(first:50){nodes{id status body startDate targetDate}}
  views(first:50){nodes{number name layout filter}}
}}}"""

ITEMS_QUERY = ("query($p:ID!,$after:String){node(id:$p){... on ProjectV2{items(first:100,after:$after){"
               "pageInfo{hasNextPage endCursor} nodes{" + ITEM_FRAGMENT + "}}}}}")


def collect_main():
    sha = rest("GET", f"/repos/{FULL}/git/ref/heads/{MAIN_BRANCH}")["object"]["sha"]
    tree = rest("GET", f"/repos/{FULL}/git/commits/{sha}")["tree"]["sha"]
    tag = rest("GET", f"/repos/{FULL}/git/ref/tags/{BASE_TAG}", ok=(404,))
    if tag is None:
        raise SystemExit(f"The tag {BASE_TAG} does not exist. Create it first (see the README, 'Resetting the demo').")
    tsha = tag["object"]["sha"]
    if tag["object"]["type"] == "tag":
        tsha = rest("GET", f"/repos/{FULL}/git/tags/{tsha}")["object"]["sha"]
    btree = rest("GET", f"/repos/{FULL}/git/commits/{tsha}")["tree"]["sha"]
    changes, ahead = [], 0
    if sha != tsha:
        ahead = rest("GET", f"/repos/{FULL}/compare/{tsha}...{sha}?per_page=1")["ahead_by"]
    if tree != btree:
        def tree_map(t):
            data = rest("GET", f"/repos/{FULL}/git/trees/{t}?recursive=1")
            if data.get("truncated"):
                raise ApiError("Tree too large to compare")
            return {e["path"]: (e["mode"], e["sha"]) for e in data["tree"] if e["type"] == "blob"}
        bt, mt = tree_map(btree), tree_map(tree)
        for path in sorted(set(bt) | set(mt)):
            if path.startswith(EXEMPT_PATHS) or bt.get(path) == mt.get(path):
                continue
            if path not in bt:
                changes.append({"op": "delete", "path": path, "mode": mt[path][0], "sha": None})
            else:
                changes.append({"op": "add" if path not in mt else "modify", "path": path,
                                "mode": bt[path][0], "sha": bt[path][1]})
    return {"sha": sha, "tree": tree, "baseline_sha": tsha, "ahead": ahead, "changes": changes}


def collect_project(native_names=None):
    p = gql(PROJECT_QUERY, o=OWNER, n=PROJECT_NUMBER)["organization"]["projectV2"]
    if p is None:
        raise ApiError(f"Project {OWNER}#{PROJECT_NUMBER} not found (or the token cannot see it)")
    fields = []
    for f in p["fields"]["nodes"]:
        e = {"name": f["name"], "type": f["dataType"], "_id": f["id"]}
        if f["__typename"] == "ProjectV2SingleSelectField":
            e["options"] = [{"name": o["name"], "_id": o["id"]} for o in f["options"]]
        if f["__typename"] == "ProjectV2IterationField":
            cfg = f["configuration"]
            its = cfg["iterations"] + cfg["completedIterations"]
            e["duration"] = cfg["duration"]
            e["iterations"] = sorted(({"title": i["title"], "start_date": i["startDate"], "duration": i["duration"],
                                       "_id": i["id"]} for i in its), key=lambda i: i["start_date"])
        fields.append(e)
    if native_names is None:
        native_names = [f["name"] for f in fields if f["type"] in NATIVE_TYPES]
    raw_items, after = [], None
    while True:
        page = gql(ITEMS_QUERY, p=p["id"], after=after)["node"]["items"]
        raw_items += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    items = []
    for node in raw_items:
        c = node["content"] or {}
        kind = {"Issue": "issue", "PullRequest": "pr", "DraftIssue": "draft"}.get(c.get("__typename"))
        if kind is None:
            continue
        values = {}
        for fv in node["fieldValues"]["nodes"]:
            name = (fv.get("field") or {}).get("name")
            if name not in native_names:
                continue
            t = fv["__typename"]
            values[name] = (fv["name"] if t.endswith("SingleSelectValue") else fv["title"] if t.endswith("IterationValue")
                            else float(fv["number"]) if t.endswith("NumberValue") else fv["text"] if t.endswith("TextValue")
                            else fv["date"])
        item = {"kind": kind, "fields": dict(sorted(values.items())), "_id": node["id"]}
        if kind == "draft":
            item.update(title=c["title"], body=c.get("body") or "")
        else:
            item["number"] = c["number"]
        items.append(item)
    items.sort(key=lambda i: (i["kind"], i.get("number", 0), i.get("title", "")))
    return {
        "owner": OWNER, "number": PROJECT_NUMBER, "title": p["title"],
        "short_description": p["shortDescription"] or "", "readme": p["readme"] or "", "public": p["public"],
        "native_fields": list(native_names), "fields": fields,
        "workflows": sorted(({"number": w["number"], "name": w["name"], "enabled": w["enabled"], "_id": w["id"]}
                             for w in p["workflows"]["nodes"]), key=lambda w: w["number"]),
        "status_updates": [{"status": s["status"], "body": s["body"] or "", "start_date": s["startDate"],
                            "target_date": s["targetDate"], "_id": s["id"]} for s in p["statusUpdates"]["nodes"]],
        "views": [{"number": v["number"], "name": v["name"], "layout": v["layout"], "filter": v["filter"] or ""}
                  for v in p["views"]["nodes"]],
        "items": items, "_id": p["id"],
    }


def collect(base=None):
    """Read everything the reset cares about. `base` (the baseline) is None while taking a snapshot."""
    repo = rest("GET", f"/repos/{FULL}")
    live = {"repo": FULL, "_repo_id": repo["node_id"]}
    if base is not None:
        live["main"] = collect_main()
    branch = (base or {}).get("payoff", {}).get("branch", PAYOFF_BRANCH)
    ref = rest("GET", f"/repos/{FULL}/git/ref/heads/{branch}", ok=(404,))
    live["payoff_branch_sha"] = ref["object"]["sha"] if ref else None

    live["labels"] = {l["name"]: {"name": l["name"], "color": l["color"], "description": l["description"] or ""}
                      for l in rest_list(f"/repos/{FULL}/labels")}
    live["milestones"] = [{"title": m["title"], "description": m["description"] or "", "due_on": m["due_on"],
                           "state": m["state"], "_number": m["number"]}
                          for m in rest_list(f"/repos/{FULL}/milestones?state=all")]
    comments = {}
    for c in rest_list(f"/repos/{FULL}/issues/comments"):
        comments.setdefault(int(c["issue_url"].rsplit("/", 1)[1]), []).append(c["id"])

    issues, field_defs = {}, {}
    for i in rest_list(f"/repos/{FULL}/issues?state=all"):
        if "pull_request" in i:
            continue
        values = {}
        for fv in i.get("issue_field_values") or []:
            field_defs[fv["issue_field_name"]] = {"id": fv["issue_field_id"], "data_type": fv["data_type"]}
            values[fv["issue_field_name"]] = (fv["single_select_option"]["name"] if fv["data_type"] == "single_select"
                                              else fv["value"])
        n = i["number"]
        issues[str(n)] = {
            "number": n, "title": i["title"], "body": i["body"] or "", "state": i["state"],
            "state_reason": i.get("state_reason") if i["state"] == "closed" else None,
            "status": (i.get("status") or {}).get("name"), "type": (i.get("type") or {}).get("name"),
            "labels": sorted(l["name"] for l in i["labels"]), "assignees": sorted(a["login"] for a in i["assignees"]),
            "milestone": (i.get("milestone") or {}).get("title"), "fields": dict(sorted(values.items())),
            "parent": None, "blocked_by": [], "comments": sorted(comments.get(n, [])),
            "_id": i["id"], "_node_id": i["node_id"],
            "_sub_total": (i.get("sub_issues_summary") or {}).get("total", 0),
            "_blocked_total": (i.get("issue_dependencies_summary") or {}).get("total_blocked_by", 0),
        }
    for n, i in issues.items():
        if i["_sub_total"]:
            for s in rest_list(f"/repos/{FULL}/issues/{n}/sub_issues"):
                if str(s["number"]) in issues:
                    issues[str(s["number"])]["parent"] = int(n)
        if i["_blocked_total"]:
            i["blocked_by"] = sorted(b["number"] for b in rest_list(f"/repos/{FULL}/issues/{n}/dependencies/blocked_by"))
    live["issues"] = dict(sorted(issues.items(), key=lambda kv: int(kv[0])))

    prs = {}
    for p in rest_list(f"/repos/{FULL}/pulls?state=all"):
        n = p["number"]
        prs[str(n)] = {
            "number": n, "title": p["title"], "body": p["body"] or "", "state": p["state"],
            "merged": bool(p.get("merged_at")), "draft": bool(p["draft"]), "head": p["head"]["ref"],
            "head_sha": p["head"]["sha"], "head_repo": (p["head"].get("repo") or {}).get("full_name"),
            "base": p["base"]["ref"], "author": p["user"]["login"],
            "labels": sorted(l["name"] for l in p["labels"]), "assignees": sorted(a["login"] for a in p["assignees"]),
            "milestone": (p.get("milestone") or {}).get("title"), "comments": sorted(comments.get(n, [])),
            "_node_id": p["node_id"], "_url": p["html_url"],
        }
    live["pull_requests"] = dict(sorted(prs.items(), key=lambda kv: int(kv[0])))

    pins = gql("""query($o:String!,$r:String!){repository(owner:$o,name:$r){pinnedIssues(first:10){nodes{issue{number}}}}}""",
               o=OWNER, r=REPO)["repository"]["pinnedIssues"]["nodes"]
    live["pinned"] = sorted(p["issue"]["number"] for p in pins)
    try:  # needs the optional Discussions permission
        d = gql("""query($o:String!,$r:String!){repository(owner:$o,name:$r){discussions(first:100){nodes{id number title}}}}""",
                o=OWNER, r=REPO)["repository"]["discussions"]["nodes"]
        live["discussions"] = [{"number": x["number"], "title": x["title"], "_id": x["id"]} for x in d]
    except ApiError:
        live["discussions"] = None

    if base is None:
        try:
            for f in rest("GET", f"/orgs/{OWNER}/issue-fields"):
                field_defs[f["name"]] = {"id": f["id"], "data_type": f["data_type"]}
        except ApiError:
            pass
        live["issue_field_defs"] = dict(sorted(field_defs.items()))
        proj = collect_project()
        # Org issue fields show up as project columns too, but they are written through the issue, not the project.
        native = [n for n in proj["native_fields"] if n not in field_defs]
        for item in proj["items"]:
            item["fields"] = {k: v for k, v in item["fields"].items() if k in native}
        proj["native_fields"] = native
        live["project"] = proj
    else:
        live["issue_field_defs"] = base["issue_field_defs"]
        live["project"] = collect_project(base["project"]["native_fields"])
    return live


# ----------------------------------------------------------------------------- baseline file
def strip_private(x):
    if isinstance(x, dict):
        return {k: strip_private(v) for k, v in x.items() if not k.startswith("_")}
    if isinstance(x, list):
        return [strip_private(v) for v in x]
    return x


def take_snapshot(path):
    live = collect(None)
    payoff = [p for p in live["pull_requests"].values() if p["state"] == "open" and PAYOFF_LABEL in p["labels"]]
    if len(payoff) != 1:
        raise SystemExit(f"Expected exactly one open pull request labeled {PAYOFF_LABEL}, found {len(payoff)}.")
    pr = payoff[0]
    closes = re.search(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)", pr["body"])
    if not closes:
        raise SystemExit("The payoff pull request body must contain 'Closes #<issue>'.")
    for item in live["project"]["items"]:
        if item["kind"] == "pr" and item["number"] == pr["number"]:
            item["payoff"] = True
    payoff_block = {k: pr[k] for k in ("number", "title", "body", "draft", "base", "labels", "assignees", "milestone")}
    payoff_block.update(branch=pr["head"], head_sha=pr["head_sha"], issue=int(closes.group(1)),
                        label=live["labels"][PAYOFF_LABEL])
    snap = {
        "schema": 1,
        "captured_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "anchor_date": dt.date.today().isoformat(),
        "repo": FULL,
        "payoff": payoff_block,
        "issue_field_defs": live["issue_field_defs"],
        "milestones": live["milestones"],
        "issues": live["issues"],
        "pull_requests": live["pull_requests"],
        "pinned": live["pinned"],
        "discussions": live["discussions"],
        "project": live["project"],
    }
    for pr_ in snap["pull_requests"].values():
        pr_.pop("body", None)
    snap = strip_private(snap)
    path.write_text(json.dumps(snap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    # Keep the PR's commits reachable even after the branch is deleted by a merge.
    tag = f"demo-baseline-{pr['head']}"
    exists = rest("GET", f"/repos/{FULL}/git/ref/tags/{tag}", ok=(404,))
    if exists is None:
        rest("POST", f"/repos/{FULL}/git/refs", {"ref": f"refs/tags/{tag}", "sha": pr["head_sha"]})
    elif exists["object"]["sha"] != pr["head_sha"]:
        rest("PATCH", f"/repos/{FULL}/git/refs/tags/{tag}", {"sha": pr["head_sha"], "force": True})
    print(f"Wrote {path} ({len(snap['issues'])} issues, {len(snap['project']['items'])} project items, "
          f"payoff PR #{pr['number']} on {pr['head']} @ {pr['head_sha'][:7]}); tag {tag} is in place.")


# ----------------------------------------------------------------------------- date shifting
def week_shift(anchor, demo_date):
    monday = lambda d: d - dt.timedelta(days=d.weekday())
    return (monday(demo_date) - monday(anchor)).days // 7 * 7


def _shift(value, days):
    if not value:
        return value
    return (dt.date.fromisoformat(value[:10]) + dt.timedelta(days=days)).isoformat() + value[10:]


def shifted(base, days):
    """A copy of the baseline with every date moved by `days`."""
    b = copy.deepcopy(base)
    if not days:
        return b
    for m in b["milestones"]:
        m["due_on"] = _shift(m["due_on"], days)
    for f in b["project"]["fields"]:
        for it in f.get("iterations", []):
            it["start_date"] = _shift(it["start_date"], days)
    date_issue_fields = {n for n, d in b["issue_field_defs"].items() if d["data_type"] == "date"}
    for i in b["issues"].values():
        for name in date_issue_fields & set(i["fields"]):
            i["fields"][name] = _shift(i["fields"][name], days)
    date_fields = {f["name"] for f in b["project"]["fields"] if f["type"] == "DATE"}
    for item in b["project"]["items"]:
        for name in date_fields & set(item["fields"]):
            item["fields"][name] = _shift(item["fields"][name], days)
    return b


# ----------------------------------------------------------------------------- run bookkeeping
class Run:
    def __init__(self, apply, quiet=False):
        self.apply, self.quiet = apply, quiet
        self.log = []          # (section, text, status)
        self.manual = []       # things only a person can do
        self.section = ""
        self.nmap = {}         # baseline issue number -> number of the recreated issue
        self.payoff = None     # {"number", "url", "node_id"} of the current demo pull request
        self.gone = set()      # issue numbers deleted (or planned for deletion)
        self.undeletable = set()
        self.touched = set()   # issues whose state or assignees the reset changed (their status may follow)

    def header(self, name):
        self.section = name
        if not self.quiet:
            print(f"\n== {name} ==")

    def say(self, text):
        if not self.quiet:
            print(f"  {text}")

    def todo(self, text):
        if text not in self.manual:
            self.manual.append(text)

    def act(self, text, fn=None, soft=False):
        """Plan (dry run) or perform one change. Returns False if it failed, None in a dry run."""
        if not self.apply:
            self.log.append((self.section, text, "planned"))
            self.say(f"PLAN  {text}")
            return None
        try:
            result = fn() if fn else None
        except Exception as e:  # one bad action must not stop the rest of the reset
            self.log.append((self.section, text, "skipped" if soft else "failed"))
            self.say(f"{'SKIP' if soft else 'FAIL'}  {text}\n        {type(e).__name__}: {e}")
            return False
        self.log.append((self.section, text, "done"))
        self.say(f"DONE  {text}")
        time.sleep(0.3)
        return result if result is not None else True

    @property
    def planned(self):
        return [x for x in self.log if x[2] == "planned"]

    @property
    def failed(self):
        return [x for x in self.log if x[2] == "failed"]

    @property
    def changed(self):
        return any(x[2] == "done" for x in self.log)

    def L(self, n):
        return self.nmap.get(int(n), int(n))


def clip(s, n=60):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


# ----------------------------------------------------------------------------- sections
def sec_main(run, base, live):
    run.header(f"{MAIN_BRANCH} branch")
    m = live["main"]
    if not m["changes"]:
        run.say(f"{MAIN_BRANCH} already has the demo-baseline content.")
        return
    ops = {}
    for c in m["changes"]:
        ops[c["op"]] = ops.get(c["op"], 0) + 1
    names = ", ".join(c["path"] for c in m["changes"][:6]) + (" …" if len(m["changes"]) > 6 else "")

    def restore():
        entries = [{"path": c["path"], "mode": c["mode"], "type": "blob", "sha": c["sha"]} for c in m["changes"]]
        tree = rest("POST", f"/repos/{FULL}/git/trees", {"base_tree": m["tree"], "tree": entries})
        commit = rest("POST", f"/repos/{FULL}/git/commits", {
            "message": f"Reset demo: restore {MAIN_BRANCH} to {BASE_TAG}\n\n"
                       f"Undoes {m['ahead']} commit(s) made since the baseline by writing the baseline files back "
                       "(one new commit, no history rewrite). Generated by the Reset demo workflow.",
            "tree": tree["sha"], "parents": [m["sha"]]})
        rest("PATCH", f"/repos/{FULL}/git/refs/heads/{MAIN_BRANCH}", {"sha": commit["sha"], "force": False})
        return commit["sha"]

    summary = ", ".join(f"{n} {op}" for op, n in sorted(ops.items()))
    run.act(f"add one commit to {MAIN_BRANCH} that restores the {BASE_TAG} files ({summary}: {names}); "
            f"{MAIN_BRANCH} is {m['ahead']} commit(s) ahead of the tag", restore)


def sec_labels(run, base, live):
    run.header("demo-payoff label")
    want = base["payoff"]["label"]
    if PAYOFF_LABEL not in live["labels"]:
        run.act(f"create the {PAYOFF_LABEL} label", lambda: rest("POST", f"/repos/{FULL}/labels", {
            "name": want["name"], "color": want["color"], "description": want["description"]}))
    else:
        run.say(f"The {PAYOFF_LABEL} label exists.")


def sec_milestones(run, base, live):
    run.header("milestones")
    by_title = {m["title"]: m for m in live["milestones"]}
    ok = True
    for b in base["milestones"]:
        m = by_title.get(b["title"])
        if m is None:
            run.todo(f"Milestone “{b['title']}” is missing; recreate it by hand (Issues → Milestones).")
            continue
        patch = {}
        if (m["due_on"] or "")[:10] != (b["due_on"] or "")[:10]:
            patch["due_on"] = b["due_on"]
        if m["state"] != b["state"]:
            patch["state"] = b["state"]
        if m["description"] != b["description"]:
            patch["description"] = b["description"]
        if patch:
            ok = False
            show = lambda d, k: (d[k][:10] if k == "due_on" and d[k] else clip(d[k]) or "none")
            run.act(f"milestone “{b['title']}”: " + ", ".join(f"{k} {show(m, k)} → {show(b, k)}" for k in patch),
                lambda m=m, patch=patch: rest("PATCH", f"/repos/{FULL}/milestones/{m['_number']}", patch))
    if ok:
        run.say("Milestones match.")


def delete_issue(i):
    gql("mutation($i:ID!){deleteIssue(input:{issueId:$i}){clientMutationId}}", i=i["_node_id"])


def sec_new_items(run, base, live):
    """Issues and pull requests that did not exist at the baseline."""
    run.header("things the demo created")
    found = False
    known = {int(n) for n in base["issues"]} | {int(n) for n in base["pull_requests"]} | set(run.nmap.values())
    for n, i in live["issues"].items():
        if int(n) in known or int(n) in run.gone:
            continue
        found = True
        what = "sub-issue" if i["parent"] else "issue"
        res = None if int(n) in run.undeletable else run.act(
            f"delete {what} #{n} “{clip(i['title'])}”", lambda i=i: delete_issue(i), soft=True)
        if res is False or int(n) in run.undeletable:
            run.undeletable.add(int(n))
            if i["state"] == "open":
                run.act(f"deleting #{n} was not possible; close it as not planned instead",
                        lambda n=n: rest("PATCH", f"/repos/{FULL}/issues/{n}",
                                         {"state": "closed", "state_reason": "not_planned"}))
            run.todo(f"Issue #{n} “{clip(i['title'])}” could not be deleted, so it was closed as not planned and "
                     "removed from the project. Delete it by hand (… menu → Delete issue) if you want it gone; "
                     "deleting issues needs the token owner to be a repo admin.")
        else:
            run.gone.add(int(n))
    payoff_number = run.payoff["number"] if run.payoff else None
    protected = {MAIN_BRANCH, base["payoff"]["branch"]} | {p["head"] for p in base["pull_requests"].values()}
    for n, p in live["pull_requests"].items():
        if n in base["pull_requests"] or p["number"] == payoff_number:
            continue
        if p["state"] != "open":
            continue
        found = True
        agent = "Copilot" in p["author"] or p["head"].startswith("copilot/")
        run.act(f"close {'Copilot’s ' if agent else ''}pull request #{n} “{clip(p['title'])}”",
                lambda n=n: rest("PATCH", f"/repos/{FULL}/pulls/{n}", {"state": "closed"}))
        if p["head_repo"] == FULL and p["head"] not in protected:
            run.act(f"delete its branch {p['head']}",
                    lambda p=p: rest("DELETE", f"/repos/{FULL}/git/refs/heads/{p['head']}", ok=(404, 422)), soft=True)
    if not found:
        run.say("No extra issues or pull requests.")


def recreate_issue(run, b, live):
    ms = {m["title"]: m["_number"] for m in live["milestones"]}
    body = {"title": b["title"], "body": b["body"], "labels": b["labels"], "assignees": b["assignees"]}
    if b["type"]:
        body["type"] = b["type"]
    if b["milestone"]:
        body["milestone"] = ms.get(b["milestone"])
    i = rest("POST", f"/repos/{FULL}/issues", body)
    run.nmap[b["number"]] = i["number"]
    live["issues"][str(i["number"])] = {
        "number": i["number"], "title": b["title"], "body": b["body"], "state": "open", "state_reason": None,
        "status": None, "type": b["type"], "labels": list(b["labels"]), "assignees": list(b["assignees"]),
        "milestone": b["milestone"], "fields": {}, "parent": None, "blocked_by": [], "comments": [],
        "_id": i["id"], "_node_id": i["node_id"]}
    return i["number"]


def sec_issues(run, base, live):
    run.header("issues")
    ms = {m["title"]: m["_number"] for m in live["milestones"]}
    defs = base["issue_field_defs"]
    synced = 0
    for bn in sorted(base["issues"], key=int):
        b = base["issues"][bn]
        n = run.L(bn)
        i = live["issues"].get(str(n))
        if i is None:
            run.act(f"issue #{bn} “{clip(b['title'])}” no longer exists (deleted or converted to a discussion); "
                    "create a replacement with the same content (then pin it and add it to the project)",
                    lambda b=b: recreate_issue(run, b, live))
            run.todo(f"Issue #{bn} “{clip(b['title'])}” was gone, so the reset "
                     + ("created a replacement with a new number." if run.apply else "would create a replacement with a new number.")
                     + " The old number cannot come back (converting to a discussion is one-way).")
            if not run.apply:
                continue
            n = run.L(bn)
            i = live["issues"].get(str(n))
            if i is None:
                continue
        patch, notes = {}, []
        if i["title"] != b["title"]:
            patch["title"] = b["title"]; notes.append("title")
        if i["body"] != b["body"]:
            patch["body"] = b["body"]; notes.append("body")
        if i["type"] != b["type"]:
            patch["type"] = b["type"]; notes.append(f"type {i['type']} → {b['type']}")
        if i["labels"] != b["labels"]:
            patch["labels"] = b["labels"]; notes.append("labels " + ", ".join(
                [f"+{x}" for x in sorted(set(b["labels"]) - set(i["labels"]))] +
                [f"-{x}" for x in sorted(set(i["labels"]) - set(b["labels"]))]))
        if i["assignees"] != b["assignees"]:
            patch["assignees"] = b["assignees"]; notes.append("assignees " + ", ".join(
                [f"+{x}" for x in sorted(set(b["assignees"]) - set(i["assignees"]))] +
                [f"-{x}" for x in sorted(set(i["assignees"]) - set(b["assignees"]))]))
        if i["milestone"] != b["milestone"]:
            patch["milestone"] = ms.get(b["milestone"]) if b["milestone"] else None
            notes.append(f"milestone {i['milestone']} → {b['milestone']}")
        if i["state"] != b["state"] or (b["state"] == "closed" and i["state_reason"] != b["state_reason"]):
            patch["state"] = b["state"]
            if b["state"] == "closed":
                patch["state_reason"] = b["state_reason"]
            notes.append("reopen" if b["state"] == "open" else f"close as {b['state_reason']}")
        if patch:
            run.act(f"#{n} “{clip(b['title'], 40)}”: " + "; ".join(notes),
                    lambda n=n, patch=patch: rest("PATCH", f"/repos/{FULL}/issues/{n}", patch))
        sets = {k: v for k, v in b["fields"].items() if i["fields"].get(k) != v}
        clears = [k for k in i["fields"] if k not in b["fields"]]
        if sets or clears:
            def fix_fields(n=n, sets=sets, clears=clears):
                if sets:
                    rest("POST", f"/repos/{FULL}/issues/{n}/issue-field-values", {"issue_field_values": [
                        {"field_id": defs[k]["id"], "value": v} for k, v in sets.items()]})
                for k in clears:
                    rest("DELETE", f"/repos/{FULL}/issues/{n}/issue-field-values/{defs[k]['id']}")
            run.act(f"#{n}: issue fields " + ", ".join(
                [f"{k} {i['fields'].get(k, 'none')} → {v}" for k, v in sets.items()] + [f"clear {k}" for k in clears]), fix_fields)
        want_parent = run.L(b["parent"]) if b["parent"] else None
        if i["parent"] != want_parent:
            def fix_parent(i=i, want=want_parent):
                if i["parent"] and not want:
                    rest("DELETE", f"/repos/{FULL}/issues/{i['parent']}/sub_issue", {"sub_issue_id": i["_id"]})
                else:
                    rest("POST", f"/repos/{FULL}/issues/{want}/sub_issues", {"sub_issue_id": i["_id"], "replace_parent": True})
            run.act(f"#{n}: parent #{i['parent']} → #{want_parent}", fix_parent)
        want_blockers = sorted(run.L(x) for x in b["blocked_by"])
        if i["blocked_by"] != want_blockers:
            def fix_blockers(n=n, have=i["blocked_by"], want=want_blockers):
                for x in sorted(set(want) - set(have)):
                    rest("POST", f"/repos/{FULL}/issues/{n}/dependencies/blocked_by", {"issue_id": live["issues"][str(x)]["_id"]})
                for x in sorted(set(have) - set(want)):
                    rest("DELETE", f"/repos/{FULL}/issues/{n}/dependencies/blocked_by/{live['issues'][str(x)]['_id']}")
            run.act(f"#{n}: blocked by {i['blocked_by']} → {want_blockers}", fix_blockers)
        extra = [c for c in i["comments"] if c not in b["comments"]]
        if extra:
            run.act(f"#{n}: delete {len(extra)} comment(s) added after the baseline",
                    lambda extra=extra: [rest("DELETE", f"/repos/{FULL}/issues/comments/{c}", ok=(404,)) for c in extra])
        if patch or sets or clears or extra or i["parent"] != want_parent or i["blocked_by"] != want_blockers:
            synced += 1
        if "state" in patch or "assignees" in patch:
            run.touched.add(n)
    if not synced:
        run.say("All baseline issues match (state, title, body, type, labels, assignees, milestone, fields, relations, comments).")


def sec_status(run, base, live):
    run.header("issue statuses")
    bad = 0
    for bn in sorted(base["issues"], key=int):
        b, n = base["issues"][bn], run.L(bn)
        i = live["issues"].get(str(n))
        if not i or b["state"] != "open" or i["state"] != "open" or not b["status"] or i["status"] == b["status"]:
            continue
        bad += 1
        if b["status"] not in OPEN_STATUSES:
            run.todo(f"Issue #{n} status should be “{b['status']}”; set it from the issue sidebar.")
            continue
        suffix = " (the reopen or reassignment may change this on its own; it is re-checked afterwards)" \
            if not run.apply and n in run.touched else ""
        run.act(f"#{n}: status {i['status']} → {b['status']}{suffix}",
                lambda n=n, b=b: rest("PATCH", f"/repos/{FULL}/issues/{n}", {"status": b["status"]}))
    if not bad:
        run.say("Statuses match.")


def create_branch(run, base, live):
    po = base["payoff"]
    issue = live["issues"].get(str(run.L(po["issue"])))
    try:
        if issue is None:
            raise ApiError("no issue to link")
        gql("""mutation($i:ID!,$o:GitObjectID!,$n:String!,$r:ID!){createLinkedBranch(input:{issueId:$i,oid:$o,name:$n,repositoryId:$r}){
               linkedBranch{id}}}""", i=issue["_node_id"], o=po["head_sha"], n=po["branch"], r=live["_repo_id"])
    except ApiError as e:
        rest("POST", f"/repos/{FULL}/git/refs", {"ref": f"refs/heads/{po['branch']}", "sha": po["head_sha"]})
        run.todo(f"Branch {po['branch']} was recreated but could not be linked to issue #{run.L(po['issue'])} "
                 f"(Development sidebar): {str(e)[:120]}")


def sec_payoff(run, base, live):
    run.header("the pull request you merge live")
    po = base["payoff"]
    prs = live["pull_requests"]
    current = next((p for p in prs.values() if p["state"] == "open" and p["head"] == po["branch"]
                    and p["base"] == po["base"]), None)
    ms = {m["title"]: m["_number"] for m in live["milestones"]}
    reset_branch = lambda: rest("PATCH", f"/repos/{FULL}/git/refs/heads/{po['branch']}", {"sha": po["head_sha"], "force": True})
    if current is None:
        why = ("merged" if any(p["head"] == po["branch"] and p["merged"] for p in prs.values()) else
               "closed" if any(p["head"] == po["branch"] for p in prs.values()) else "missing")
        run.say(f"No open pull request on {po['branch']} (the last one was {why}).")
        if live["payoff_branch_sha"] is None:
            run.act(f"recreate branch {po['branch']} at {po['head_sha'][:7]} (linked to issue #{run.L(po['issue'])})",
                    lambda: create_branch(run, base, live))
        elif live["payoff_branch_sha"] != po["head_sha"]:
            run.act(f"move branch {po['branch']} back to {po['head_sha'][:7]}", reset_branch)

        def create_pr():
            p = rest("POST", f"/repos/{FULL}/pulls", {"title": po["title"], "head": po["branch"], "base": po["base"],
                                                       "body": po["body"], "draft": False})
            meta = {"labels": po["labels"], "assignees": po["assignees"]}
            if po["milestone"]:
                meta["milestone"] = ms.get(po["milestone"])
            rest("PATCH", f"/repos/{FULL}/issues/{p['number']}", meta)
            return {"number": p["number"], "url": p["html_url"], "node_id": p["node_id"]}
        res = run.act(f"open a new pull request “{po['title']}” from {po['branch']} into {po['base']} "
                      f"(ready for review, “Closes #{run.L(po['issue'])}”, labels {', '.join(po['labels'])})", create_pr)
        if res:
            run.payoff = res
            live["pull_requests"][str(res["number"])] = {
                "number": res["number"], "state": "open", "head": po["branch"], "base": po["base"], "merged": False,
                "labels": list(po["labels"]), "_node_id": res["node_id"], "_url": res["url"], "comments": [],
                "title": po["title"], "body": po["body"], "draft": False, "assignees": list(po["assignees"]),
                "milestone": po["milestone"], "author": "", "head_sha": po["head_sha"], "head_repo": FULL}
        elif not run.apply:
            run.payoff = {"number": None, "url": None, "node_id": None}
    else:
        run.payoff = {"number": current["number"], "url": current["_url"], "node_id": current["_node_id"]}
        n = current["number"]
        synced = True
        if live["payoff_branch_sha"] != po["head_sha"]:
            synced = False
            run.act(f"move branch {po['branch']} back to {po['head_sha'][:7]}", reset_branch)
        patch, notes = {}, []
        for k in ("title", "body"):
            if current[k] != po[k]:
                patch[k] = po[k]; notes.append(k)
        if current["labels"] != sorted(po["labels"]):
            patch["labels"] = po["labels"]; notes.append("labels")
        if current["assignees"] != sorted(po["assignees"]):
            patch["assignees"] = po["assignees"]; notes.append("assignees")
        if current["milestone"] != po["milestone"]:
            patch["milestone"] = ms.get(po["milestone"]) if po["milestone"] else None; notes.append("milestone")
        if patch:
            synced = False
            run.act(f"PR #{n}: restore " + ", ".join(notes),
                    lambda: rest("PATCH", f"/repos/{FULL}/issues/{n}", patch))
        if current["draft"]:
            synced = False
            run.act(f"PR #{n}: mark ready for review", lambda: gql(
                "mutation($p:ID!){markPullRequestReadyForReview(input:{pullRequestId:$p}){pullRequest{id}}}", p=current["_node_id"]))
        if synced:
            run.say(f"PR #{n} is open, ready for review, and unchanged.")
    if run.apply and run.payoff is None:
        run.say(f"Leaving {PAYOFF_LABEL} labels alone: the current demo PR could not be established.")
    else:
        keep = run.payoff["number"] if run.payoff else None
        for kind, coll in (("PR", live["pull_requests"]), ("issue", live["issues"])):
            for n, x in coll.items():
                if PAYOFF_LABEL in x.get("labels", []) and int(n) != keep and int(n) not in run.gone:
                    run.act(f"remove the {PAYOFF_LABEL} label from {kind} #{n} (it is no longer the current demo PR)",
                            lambda n=n: rest("DELETE", f"/repos/{FULL}/issues/{n}/labels/{PAYOFF_LABEL}", ok=(404,)), soft=True)
    for n, b in base["pull_requests"].items():  # other baseline PRs the reset cannot rebuild
        if int(n) == po["number"]:
            continue
        p = live["pull_requests"].get(n)
        if p is None or (p["state"], p["draft"], p["merged"]) != (b["state"], b["draft"], b["merged"]):
            run.todo(f"PR #{n} “{clip(b['title'])}” is not in its baseline state ({b['state']}"
                     f"{', draft' if b['draft'] else ''}); the reset only recreates the loyalty PR.")


def sec_pins(run, base, live):
    run.header("pinned issues")
    want = sorted(run.L(n) for n in base["pinned"])
    if live["pinned"] == want:
        run.say(f"Pinned: {', '.join('#' + str(n) for n in want)}.")
        return
    for n in sorted(set(live["pinned"]) - set(want)):
        i = live["issues"].get(str(n))
        if i and n not in run.gone:
            run.act(f"unpin #{n}", lambda i=i: gql("mutation($i:ID!){unpinIssue(input:{issueId:$i}){issue{number}}}", i=i["_node_id"]), soft=True)
    for n in sorted(set(want) - set(live["pinned"])):
        i = live["issues"].get(str(n))
        if i:
            run.act(f"pin #{n}", lambda i=i: gql("mutation($i:ID!){pinIssue(input:{issueId:$i}){issue{number}}}", i=i["_node_id"]))
        elif not run.apply:
            run.say(f"#{n} will be pinned again once the replacement issue exists.")


def sec_discussions(run, base, live):
    run.header("discussions")
    if live["discussions"] is None or base["discussions"] is None:
        run.say("Skipped: the token cannot read discussions (optional Discussions permission).")
        return
    known = {d["number"] for d in base["discussions"]}
    extra = [d for d in live["discussions"] if d["number"] not in known]
    for d in extra:
        run.act(f"delete discussion #{d['number']} “{clip(d['title'])}”",
                lambda d=d: gql("mutation($d:ID!){deleteDiscussion(input:{id:$d}){clientMutationId}}", d=d["_id"]), soft=True)
    if not extra:
        run.say("No extra discussions.")


def value_input(field, value):
    t = field["type"]
    if t == "SINGLE_SELECT":
        opt = next((o["_id"] for o in field["options"] if o["name"] == value), None)
        if opt is None:
            raise ApiError(f"the field “{field['name']}” has no option “{value}” any more")
        return {"singleSelectOptionId": opt}
    if t == "ITERATION":
        it = next((i["_id"] for i in field["iterations"] if i["title"] == value), None)
        if it is None:
            raise ApiError(f"the field “{field['name']}” has no iteration “{value}” any more")
        return {"iterationId": it}
    if t == "NUMBER":
        return {"number": float(value)}
    if t == "DATE":
        return {"date": value}
    return {"text": value}


def set_item_values(pid, item_id, fields, sets, clears):
    parts, variables = [], {}
    for k, (name, val) in enumerate(sets.items()):
        f = fields[name]
        parts.append(f'm{k}: updateProjectV2ItemFieldValue(input:{{projectId:$p,itemId:$i,fieldId:"{f["_id"]}",value:$v{k}}}){{projectV2Item{{id}}}}')
        variables[f"v{k}"] = value_input(f, val)
    for k, name in enumerate(clears):
        parts.append(f'c{k}: clearProjectV2ItemFieldValue(input:{{projectId:$p,itemId:$i,fieldId:"{fields[name]["_id"]}"}}){{projectV2Item{{id}}}}')
    if parts:
        decl = "".join(f",$v{k}:ProjectV2FieldValue!" for k in range(len(sets)))
        gql(f"mutation($p:ID!,$i:ID!{decl}){{ {' '.join(parts)} }}", p=pid, i=item_id, **variables)


def sec_project(run, base, live):
    run.header("project: Brewline Roadmap")
    BP, P = base["project"], live["project"]
    pid = P["_id"]
    quiet_ok = True

    # GitHub ignores an empty README/description in updates, so only compare those when the baseline has text.
    diffs = [k for k in ("title", "short_description", "readme", "public")
             if P[k] != BP[k] and (BP[k] or k in ("title", "public"))]
    if diffs:
        quiet_ok = False
        run.act("restore project " + ", ".join(diffs), lambda: gql(
            "mutation($p:ID!,$t:String!,$s:String!,$r:String!,$u:Boolean!){updateProjectV2(input:{projectId:$p,title:$t,shortDescription:$s,readme:$r,public:$u}){projectV2{id}}}",
            p=pid, t=BP["title"], s=BP["short_description"], r=BP["readme"], u=BP["public"]))

    known = {w["number"]: w for w in BP["workflows"]}
    for w in P["workflows"]:
        b = known.get(w["number"])
        if b is None:
            quiet_ok = False
            run.act(f"delete the workflow you created live: “{w['name']}”", lambda w=w: gql(
                "mutation($w:ID!){deleteProjectV2Workflow(input:{workflowId:$w}){clientMutationId}}", w=w["_id"]), soft=True)
        elif w["enabled"] != b["enabled"]:
            run.todo(f"Project → ⋯ → Workflows: turn **{'on' if b['enabled'] else 'off'}** “{w['name']}” "
                     "(built-in workflows can only be toggled in the UI; the API can only delete them).")
    for n, b in known.items():
        if not any(w["number"] == n for w in P["workflows"]):
            run.todo(f"The built-in workflow “{b['name']}” is missing from the project; re-add it in Project → ⋯ → Workflows.")

    fields = {f["name"]: f for f in P["fields"]}
    wiped = set()
    for bf in BP["fields"]:
        if bf["type"] != "ITERATION":
            continue
        f = fields.get(bf["name"])
        sig = lambda its: sorted((i["title"], i["start_date"], i["duration"]) for i in its)
        if f is None:
            run.todo(f"The project field “{bf['name']}” is missing; recreate it by hand.")
        elif sig(f["iterations"]) != sig(bf["iterations"]):
            quiet_ok = False
            first = min(i["start_date"] for i in bf["iterations"])

            def rewrite(f=f, bf=bf, first=first):
                gql("""mutation($f:ID!,$c:ProjectV2IterationFieldConfigurationInput!){updateProjectV2Field(input:{fieldId:$f,iterationConfiguration:$c}){
                       projectV2Field{... on ProjectV2IterationField{id}}}}""", f=f["_id"], c={
                    "startDate": first, "duration": bf["duration"],
                    "iterations": [{"title": i["title"], "startDate": i["start_date"], "duration": i["duration"]} for i in bf["iterations"]]})
            moved = [f"{i['title']} {i['start_date']}" for i in bf["iterations"] if i["title"] in {x["title"] for x in f["iterations"]}
                     and i["start_date"] != next(x["start_date"] for x in f["iterations"] if x["title"] == i["title"])]
            res = run.act(f"rewrite the {bf['name']} iterations ({len(moved)} of {len(bf['iterations'])} change dates: "
                          f"{', '.join(moved[:3])}{' …' if len(moved) > 3 else ''}); GitHub clears every item's "
                          f"{bf['name']} value when it does this, so they are all set again below", rewrite)
            if res or not run.apply:
                wiped.add(bf["name"])
                if run.apply:
                    live["project"] = P = collect_project(BP["native_fields"])
                    fields = {x["name"]: x for x in P["fields"]}

    # items
    payoff_no = run.payoff["number"] if run.payoff else None
    expected = {}
    for it in BP["items"]:
        if it["kind"] == "issue":
            expected[("issue", run.L(it["number"]))] = it
        elif it["kind"] == "pr":
            expected[("payoff",) if it.get("payoff") else ("pr", it["number"])] = it
        else:
            expected[("draft", it["title"])] = it
    have = {}
    for it in P["items"]:
        if it["kind"] == "issue":
            have[("issue", it["number"])] = it
        elif it["kind"] == "pr":
            have[("payoff",) if it["number"] == payoff_no else ("pr", it["number"])] = it
        else:
            have[("draft", it["title"])] = it

    extra_items = [k for k in have if k not in expected and not (k[0] == "issue" and k[1] in run.gone)]
    if len(extra_items) > 2 * MAX_DELETIONS:
        raise SystemExit(f"Refusing to remove {len(extra_items)} project items in one reset (limit {2 * MAX_DELETIONS}). "
                         "That looks like a wrong baseline, not a rehearsal.")
    for k, it in have.items():
        if k in expected or (k[0] == "issue" and k[1] in run.gone):
            continue
        quiet_ok = False
        label = (f"draft “{clip(k[1])}”" if k[0] == "draft" else f"PR #{it['number']}" if it["kind"] == "pr" else f"issue #{k[1]}")
        run.act(f"remove {label} from the project", lambda it=it: gql(
            "mutation($p:ID!,$i:ID!){deleteProjectV2Item(input:{projectId:$p,itemId:$i}){deletedItemId}}", p=pid, i=it["_id"]))

    for k, e in expected.items():
        it = have.get(k)
        if it is None:
            quiet_ok = False
            if k[0] == "issue":
                issue = live["issues"].get(str(k[1]))
                if issue is None:
                    continue
                desc, content = f"add issue #{k[1]}", issue["_node_id"]
            elif k[0] == "draft":
                desc, content = f"re-create draft “{clip(k[1])}”", None
            else:
                pr = live["pull_requests"].get(str(payoff_no)) if k[0] == "payoff" and payoff_no else live["pull_requests"].get(str(k[1])) if k[0] == "pr" else None
                if pr is None and not (k[0] == "payoff" and not run.apply):
                    run.todo("The project item for the demo pull request could not be added because the pull request "
                             "was not created; add it by hand once it exists." if k[0] == "payoff" else
                             f"PR #{k[1]} is not in the repository, so its project item cannot be re-added.")
                    continue
                desc = "add the new demo pull request" if k[0] == "payoff" else f"add PR #{k[1]}"
                content = pr["_node_id"] if pr else None
            sets = {n: v for n, v in e["fields"].items()}

            def add(e=e, k=k, content=content, sets=sets):
                if k[0] == "draft":
                    d = gql("mutation($p:ID!,$t:String!,$b:String!){addProjectV2DraftIssue(input:{projectId:$p,title:$t,body:$b}){projectItem{id}}}",
                            p=pid, t=e["title"], b=e["body"])["addProjectV2DraftIssue"]["projectItem"]["id"]
                else:
                    d = gql("mutation($p:ID!,$c:ID!){addProjectV2ItemById(input:{projectId:$p,contentId:$c}){item{id}}}",
                            p=pid, c=content)["addProjectV2ItemById"]["item"]["id"]
                set_item_values(pid, d, fields, sets, [])
            run.act(f"{desc} to the project with " + ", ".join(f"{n}={v}" for n, v in sets.items()), add)
            continue
        sets, clears = {}, []
        for name in BP["native_fields"]:
            ev, lv = e["fields"].get(name), it["fields"].get(name)
            if name in wiped:
                lv = None
            if ev is not None and ev != lv:
                sets[name] = ev
            elif ev is None and lv is not None:
                clears.append(name)
        if sets or clears:
            quiet_ok = False
            label = f"draft “{clip(k[1], 30)}”" if k[0] == "draft" else f"#{it['number']}"
            run.act(f"{label}: " + ", ".join([f"{n} {it['fields'].get(n, 'none')} → {v}" if n not in wiped else f"{n} → {v}"
                                              for n, v in sets.items()] + [f"clear {n}" for n in clears]),
                    lambda it=it, sets=sets, clears=clears: set_item_values(pid, it["_id"], fields, sets, clears))

    wanted = {(s["status"], s["body"]) for s in BP["status_updates"]}
    for s in P["status_updates"]:
        if (s["status"], s["body"]) not in wanted:
            quiet_ok = False
            run.act(f"delete the project status update you posted ({s['status']}: “{clip(s['body'], 40)}”)", lambda s=s: gql(
                "mutation($s:ID!){deleteProjectV2StatusUpdate(input:{statusUpdateId:$s}){clientMutationId}}", s=s["_id"]), soft=True)
    have_su = {(s["status"], s["body"]) for s in P["status_updates"]}
    for s in BP["status_updates"]:
        if (s["status"], s["body"]) not in have_su:
            run.todo(f"A baseline project status update ({s['status']}) is missing; post it again by hand.")

    bviews = {v["number"]: v for v in BP["views"]}
    lviews = {v["number"]: v for v in P["views"]}
    for n, v in lviews.items():
        if n not in bviews:
            run.todo(f"Project view “{v['name']}” was added after the baseline; delete it (view menu → Delete view).")
        elif (v["name"], v["layout"], v["filter"]) != (bviews[n]["name"], bviews[n]["layout"], bviews[n]["filter"]):
            run.todo(f"Project view “{v['name']}” was changed (baseline: “{bviews[n]['name']}”, filter “{bviews[n]['filter']}”); "
                     "views are not restored automatically.")
    for n, v in bviews.items():
        if n not in lviews:
            run.todo(f"Project view “{v['name']}” is missing; recreate it by hand.")
    if quiet_ok:
        run.say("The project matches (settings, Sprint dates, items and their field values, status updates).")


def run_sections(run, base, live):
    run.touched = set()
    run.payoff = None
    known = {int(n) for n in base["issues"]} | {int(n) for n in base["pull_requests"]} | set(run.nmap.values())
    extras = [n for n in live["issues"] if int(n) not in known and int(n) not in run.gone]
    if len(extras) > MAX_DELETIONS:  # checked first so a wrong baseline stops the run before anything is changed
        raise SystemExit(f"Refusing to delete {len(extras)} issues in one reset (limit {MAX_DELETIONS}). "
                         "That looks like a wrong baseline, not a rehearsal. Nothing was changed.")
    for sec in (sec_main, sec_labels, sec_milestones, sec_issues, sec_payoff, sec_new_items, sec_pins, sec_discussions,
                sec_project, sec_status):
        sec(run, base, live)


# ----------------------------------------------------------------------------- reporting
def summary_markdown(run, args, base, shift, remaining, error=None):
    mode = "Dry run: nothing was changed" if not run.apply else "Reset"
    lines = [f"## Reset demo: {mode}", ""]
    if error:
        lines += [f"**The reset stopped early:** {error}", ""]
    if args.demo_date:
        lines += [f"Dates shifted by **{shift:+d} days** so that {args.demo_date} lines up with the baseline "
                  f"({base['anchor_date']}).", ""]
    if run.payoff and run.payoff.get("url"):
        lines += [f"### Demo pull request\n\n{run.payoff['url']}", ""]
    rows = run.log
    if rows:
        verb = "Planned changes" if not run.apply else "Changes"
        lines += [f"### {verb} ({len(rows)})", "", "| Area | Change | Result |", "| --- | --- | --- |"]
        for sec, text, status in rows:
            lines.append(f"| {sec} | {text.replace('|', '&#124;')} | {status} |")
        lines.append("")
    elif not error:
        lines += ["Everything already matches the baseline; nothing to change.", ""]
    if remaining:
        lines += ["### Still different after the reset", ""] + [f"- {t}" for _, t, _ in remaining] + [""]
    lines += ["### Still needs doing by hand", ""]
    lines += [f"- [ ] {t}" for t in run.manual] if run.manual else ["- Nothing."]
    lines += ["", "<sub>Never touched by the reset: reactions, edits to existing comments, view layouts and filters, "
              "item order, Insights charts, roadmap date fields and field sums, repository settings.</sub>"]
    return "\n".join(lines) + "\n"


def do_reset(args):
    base = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))
    shift = 0
    if args.demo_date:
        try:
            demo = dt.date.fromisoformat(args.demo_date)
        except ValueError:
            raise SystemExit(f"--demo-date must look like 2027-01-20, got {args.demo_date!r}")
        shift = week_shift(dt.date.fromisoformat(base["anchor_date"]), demo)
    expected = shifted(base, shift)
    print(f"Baseline captured {base['captured_at']} (anchor date {base['anchor_date']}).")
    print(("APPLYING changes" if args.apply else "DRY RUN: nothing will be changed") +
          (f"; dates move by {shift:+d} days" if shift else "; dates stay as captured"))
    run = Run(args.apply)
    error = None
    remaining = []
    try:
        if args.live_file:
            if args.apply:
                raise SystemExit("--live-file is for dry runs only")
            live = json.loads(Path(args.live_file).read_text(encoding="utf-8"))
        else:
            try:
                live = collect(expected)
            except ApiError as e:
                raise SystemExit(f"Could not read the repository or project: {e}\n"
                                 "Check that DEMO_TOKEN has the permissions listed in the README ('Resetting the demo').")
        run_sections(run, expected, live)
        if run.apply and run.changed:
            print("\nWaiting for GitHub to settle, then checking again …")
            time.sleep(10)
            live = collect(expected)
            run_sections(run, expected, live)
            time.sleep(5)
            check = Run(False, quiet=True)
            run_sections(check, expected, collect(expected))
            remaining = check.planned
            for m in check.manual:
                run.todo(m)
    except (Exception, SystemExit) as e:  # keep the summary useful even when something unexpected breaks
        error = str(e) or type(e).__name__
        if not isinstance(e, (ApiError, SystemExit)):
            import traceback
            traceback.print_exc()
        print(f"\nERROR: {error}", file=sys.stderr)
    print("\n" + "=" * 60)
    if error:
        print(f"The reset stopped early: {error}")
    if not run.log:
        if not error:
            print("Nothing to change: the repo and project already match the baseline.")
    else:
        print(f"{len(run.log)} change(s) " + ("planned (dry run)" if not run.apply else "made")
              + (f"; {len(run.failed)} failed" if run.failed else "") + ".")
    if run.payoff and run.payoff.get("url"):
        print(f"Demo pull request: {run.payoff['url']}")
    if remaining:
        print("Still different after the reset:")
        for _, t, _ in remaining:
            print(f"  - {t}")
    if run.manual:
        print("Needs doing by hand:")
        for t in run.manual:
            print(f"  - {t}")
    out = args.summary or os.environ.get("GITHUB_STEP_SUMMARY")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(summary_markdown(run, args, base, shift, remaining, error))
    if error or run.failed or remaining:
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("snapshot", help="save the live repo + project state as the new baseline")
    r = sub.add_parser("reset", help="put the repo and project back to the baseline (dry run unless --apply)")
    r.add_argument("--apply", action="store_true", help="make the changes (default: only print them)")
    r.add_argument("--demo-date", help="YYYY-MM-DD: shift sprints, milestones and issue dates so this day looks like today")
    r.add_argument("--summary", help="append a Markdown summary to this file (default: $GITHUB_STEP_SUMMARY)")
    r.add_argument("--live-file", help=argparse.SUPPRESS)
    d = sub.add_parser("dump-live", help=argparse.SUPPRESS)
    d.add_argument("file")
    args = ap.parse_args()
    if os.environ.get("GITHUB_REPOSITORY", FULL) != FULL:
        raise SystemExit(f"This script is for {FULL}, not {os.environ['GITHUB_REPOSITORY']}.")
    if args.cmd == "snapshot":
        take_snapshot(BASELINE_FILE)
    elif args.cmd == "dump-live":
        base = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))
        Path(args.file).write_text(json.dumps(collect(base), indent=1, ensure_ascii=False), encoding="utf-8")
    else:
        sys.exit(do_reset(args))


if __name__ == "__main__":
    main()
