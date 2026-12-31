"""Project-aware categorization, bounded ranking adjustments and reversible reviews.

All persistent state belongs to the private registry. A search, display or file
timestamp is never counted as adoption. No prompt, script or chat history is mined.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import unicodedata

from registry import TOOLDIRS, add_source, canonical, checked, children, key, safe_name

WINDOW = 120
VERSIONS = 24
BATCH = 3
GENERIC = {"通用", "脚本", "程序", "工具", "Skill", "未分类"}
EVENTS = ("success", "failure", "rejected", "corrected")
COMMANDS = ("init", "organize", "feedback", "audit", "history", "rollback", "resume")


def setup(db):
    if "adaptive" not in db:
        existing = any(e["category"] not in GENERIC and not e.get("auto")
                       for e in db["entries"].values())
        db["adaptive"] = dict(
            schema=1, revision=0, history=[], events=[], serial=0, last_audit=0,
            epoch=0, paused=False, reviewed=0, review_due=not existing,
            model=dict(groups={}, moves={}, reviewed_at={}, user={}, projects={}, tools={}))
    a = db["adaptive"]
    if a["schema"] != 1:
        raise ValueError("未知的学习数据版本")
    a["model"].setdefault("reviewed_at", {})
    return a


def norm(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def short(value):
    if not isinstance(value, str) or not norm(value) or len(value) > 48 or any(
            c in value for c in "\r\n\t:|<>/\\") or not safe_name(value):
        raise ValueError("请使用简短的公开类别或标签，不要填写地址、凭据或整段需求")
    return value.strip()


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:20]


def scope_of(db, project=None):
    """Known project roots win over subdirectories. Store only a local scope key."""
    try:
        here = canonical(project or Path.cwd())
    except ValueError:
        if project:
            raise
        return "unscoped"
    if project and (not checked(here) or not here.is_dir()):
        raise ValueError("项目范围必须是有效目录")
    candidates = []
    for source in db["sources"]:
        d = Path(source["path"])
        if source["mode"] not in ("project", "workspace") or not here.is_relative_to(d):
            continue
        if source["mode"] == "workspace" and d != here:
            d /= here.relative_to(d).parts[0]
        candidates.append(d)
    if candidates:
        home = max(candidates, key=lambda d: len(d.parts))
    else:
        home = here
        # Unregistered command-line projects still use the same scope from
        # a conventional subfolder. Never enumerate arbitrary ancestors.
        if not project:
            for parent in (here, *list(here.parents)[:3]):
                if parent.name.casefold() in TOOLDIRS | {"src", "tests"} and len(parent.parts) > 2:
                    home = parent.parent
                    break
    return digest(key(home))


def bootstrap(db, projects, implicit=False):
    """Use only explicitly selected projects or a recognizable current workspace."""
    roots = projects or [os.getcwd()]
    for root in roots:
        try:
            p = canonical(root)
            if p in (Path.home(), Path.home().parent) or not checked(p):
                raise ValueError("需要选择一个有效的项目根目录")
            if implicit:
                markers = ("tools", "scripts", "工具", "脚本", ".git", "pyproject.toml",
                           "package.json", "Cargo.toml", "project.godot", "AGENTS.md", ".agents")
                if not any((p / m).exists() for m in markers):
                    continue
            if not any(key(p) == key(s["path"]) for s in db["sources"]):
                add_source(db, p, "project")
                db["adaptive"]["review_due"] = True
        except (OSError, ValueError):
            if not implicit:
                raise


def classify(uid, e, model):
    if uid in model["moves"]:
        return model["moves"][uid]
    if e["category"] not in GENERIC:
        return e["category"]
    features = {norm(v) for v in e.get("tags", []) + e.get("aliases", [])}
    title = norm(e["name"])
    scores = Counter()
    for label, terms in model["groups"].items():
        for term in {norm(t) for t in terms}:
            if term in features:
                scores[label] += 3
            elif len(term) >= 3 and term in title:
                scores[label] += 1
    best = scores.most_common(2)
    if best and (len(best) == 1 or best[0][1] > best[1][1]):
        return best[0][0]
    # Provisional groups come from this user's projects, never a bundled taxonomy.
    if e.get("project") and e["kind"] != "Skill" and e.get("path"):
        return e["project"]
    return e["category"]


def project_labels(db):
    """Show just enough of the parent to disambiguate similarly named roots."""
    grouped = defaultdict(list)
    for s in db["sources"]:
        if s["mode"] == "project":
            grouped[s["project"]].append(Path(s["path"]))
    labels = {}
    for title, roots in grouped.items():
        if len(roots) < 2:
            continue
        for p in roots:
            label = title + " · " + digest(key(p))[:8]
            # In unusual cases a short local identifier is preferable to the full path.
            for n in (1, 2):
                parts = p.parent.parts[1:][-n:]
                if parts and sum(other.parent.parts[1:][-n:] == parts for other in roots) == 1:
                    label = " › ".join((*parts, title))
                    break
            labels[p] = (title, label)
    return labels


def view(db, model=None):
    current = model if model is not None else db["adaptive"]["model"]
    items = {}
    labels = project_labels(db)
    for uid, entry in db["entries"].items():
        if labels and entry.get("path"):
            candidates = [d for d, (title, _) in labels.items()
                          if title == entry.get("project") and Path(entry["path"]).is_relative_to(d)]
            if candidates:
                parent = max(candidates, key=lambda x: len(x.parts))
                entry = dict(entry, project=labels[parent][1])
        category = classify(uid, entry, current)
        if category != entry["category"]:
            entry = dict(entry, category=category, registered_category=entry["category"])
        if current["groups"].get(category):
            entry = dict(entry, category_keywords=current["groups"][category])
        items[uid] = entry
    return dict(db, entries=items, adaptive=dict(db["adaptive"], model=current))


def remap(db, before):
    """A confirmed entry may supersede its temporary ID during registration."""
    lookup = {key(e["path"]): i for i, e in db["entries"].items() if e.get("path")}
    a = db["adaptive"]
    for old in before.keys() - db["entries"].keys():
        uid = lookup.get(before[old])
        if not uid:
            continue
        for model in [a["model"]] + [h["model"] for h in a["history"]]:
            for field in ("moves", "tools", "reviewed_at"):
                if old in model.get(field, {}):
                    value = model[field].pop(old)
                    model[field].setdefault(uid, value)
        for event in a["events"]:
            for field in ("id", "instead"):
                if event.get(field) == old:
                    event[field] = uid


def weights(model, scope, uid, category):
    user = model["user"].get(category, 0)
    project = model["projects"].get(scope, {}).get(category, 0)
    tool = model["tools"].get(uid, 0)
    return dict(user=user, project=project, tool=tool,
                factor=round(1 + max(-.12, min(.12, user + project + tool)), 5))


def events(a):
    return [e for e in a["events"] if e["n"] > a["epoch"]]


def evidence(db, args, scope):
    a, items = db["adaptive"], db["entries"]
    uid = args.id
    if uid not in items or items[uid]["state"] == "停用":
        raise ValueError("反馈必须指向在用条目")
    if a["paused"]:
        raise ValueError("已回退，自动学习暂停。确认继续时运行 resume")
    if args.instead_of and (args.outcome != "corrected" or args.instead_of not in items
                            or args.instead_of == uid):
        raise ValueError("纠正时填写另一个实际误选的编号")
    if args.category and args.outcome not in ("success", "corrected"):
        raise ValueError("只对使用成功或用户明确纠正的结果标注目标大类")
    if args.signal and (len(args.signal) > 80 or args.signal not in items[uid]["tags"] + items[uid]["aliases"]):
        raise ValueError("回放词必须是条目已有的短标签或别名")
    if args.event:
        marker = digest(scope + "\n" + uid + "\n" + args.event)
        if any(ev.get("key") == marker for ev in a["events"]):
            return False
    a["serial"] += 1
    ev = {"n": a["serial"], "id": uid, "scope": scope, "result": args.outcome}
    if args.event:
        ev["key"] = marker
    if args.instead_of:
        ev["instead"] = args.instead_of
    if args.category:
        ev["category"] = short(args.category)
    if args.signal:
        ev["signal"] = args.signal[:80]
    a["events"] = (a["events"] + [ev])[-WINDOW:]
    if a["serial"] - a["reviewed"] >= 12 or args.outcome == "corrected":
        a["review_due"] = True
    return True


def rates(values, bound):
    # Shrink sparse observations toward neutral. Ordinary outcomes need three votes.
    return {k: round(bound * sum(samples) / (4 + sum(abs(x) for x in samples)), 5)
            for k, samples in values.items()
            if sum(abs(x) for x in samples) >= BATCH and sum(samples)}


def tune(db, model):
    user, projects, tools = defaultdict(list), defaultdict(lambda: defaultdict(list)), defaultdict(list)
    active = {i: e for i, e in view(db, model)["entries"].items() if e["state"] != "停用"}
    recent = events(db["adaptive"])
    for ev in recent:
        primary = ev["id"]
        result = ev["result"]
        for uid, value in ((primary, {"success": 1, "rejected": -1, "failure": -1,
                                      "corrected": 3}[result]), (ev.get("instead"), -3)):
            if uid not in active:
                continue
            category = active[uid]["category"]
            tools[uid].append(value)
            # An execution failure is evidence about a tool, not its entire domain.
            if result != "failure":
                projects[ev["scope"]][category].append(value)
                user[category].append(value)
    model["user"] = rates(user, .04)
    model["projects"] = {s: r for s, values in projects.items() if (r := rates(values, .08))}
    model["tools"] = rates(tools, .05)


def propose(db):
    a = db["adaptive"]
    model = deepcopy(a["model"])
    votes = defaultdict(list)
    for ev in events(a):
        if ("category" in ev and ev["id"] in db["entries"]
                and ev["n"] > model.get("reviewed_at", {}).get(ev["id"], 0)):
            votes[ev["id"]].append((ev["category"], ev["result"]))
    for uid, labels in votes.items():
        winner, kind = labels[-1]
        if db["entries"][uid]["state"] == "停用":
            continue
        if kind == "corrected" or (len(labels) >= 2 and labels[-2][0] == winner):
            model["moves"][uid] = winner
    if events(a):
        tune(db, model)
    return model


def plan(db, spec):
    """Apply a host-provided classification plan to a copy, without executing it."""
    if (not isinstance(spec, dict) or set(spec) - {"categories", "remove_groups"}
            or not isinstance(spec.get("categories"), list)):
        raise ValueError("需要 categories 数组")
    model = deepcopy(db["adaptive"]["model"])
    used, names = set(), set()
    removals = spec.get("remove_groups", [])
    if not isinstance(removals, list):
        raise ValueError("remove_groups 必须是数组")
    for name in removals:
        if short(name) not in model["groups"]:
            raise ValueError("要移除的分组规则不存在")
        del model["groups"][name]
    for group in spec["categories"]:
        if not isinstance(group, dict) or not set(group) <= {"name", "tags", "ids"}:
            raise ValueError("每组只允许 name、tags、ids")
        name = short(group.get("name"))
        if norm(name) in names or name in removals:
            raise ValueError("一次方案中不能出现重复类别")
        names.add(norm(name))
        if "tags" in group:
            if not isinstance(group["tags"], list):
                raise ValueError("tags 必须是数组")
            model["groups"][name] = list(dict.fromkeys(short(t) for t in group["tags"]))
        if not isinstance(group.get("ids", []), list):
            raise ValueError("ids 必须是数组")
        for uid in group.get("ids", []):
            if uid in used or uid not in db["entries"] or db["entries"][uid]["state"] == "停用":
                raise ValueError("条目编号无效、停用或重复")
            used.add(uid)
            model["moves"][uid] = name
            if db["adaptive"]["serial"]:
                model["reviewed_at"][uid] = db["adaptive"]["serial"]
    if removals and any(e["category"] in removals and e["state"] != "停用"
                        for e in view(db, model)["entries"].values()):
        raise ValueError("仍有在用条目，请在同一方案中给出迁移目标")
    if events(db["adaptive"]):
        tune(db, model)
    return model


def replay(before, after, search):
    """Replay stored, verified labels and a bounded set of stable lookup probes."""
    a = before["adaptive"]
    signals = {}
    for ev in events(a):
        if ev.get("signal") and ev["result"] in ("success", "corrected"):
            signals[(ev["scope"], ev["signal"])] = ev["id"]
    cases = [(scope, tag, uid) for (scope, tag), uid in list(signals.items())[-24:]]
    moved = []
    for uid, entry in before["entries"].items():
        if entry["state"] != "停用" and entry["category"] != after["entries"][uid]["category"]:
            moved.append(dict(id=uid, old=entry["category"], new=after["entries"][uid]["category"]))
    # Never let guided edits erase the searchability of previous group names.
    for row in moved[:16]:
        uid = row["id"]
        entry = before["entries"][uid]
        cases.append(("", next(iter(entry.get("aliases", [])), entry["name"]), uid))
    failures = []
    for scope, tag, uid in cases:
        if uid not in before["entries"] or before["entries"][uid]["state"] == "停用":
            continue
        def positions(snapshot):
            return [u for u, _ in search(snapshot, tag, 3, scope=scope)]
        old, new = positions(before), positions(after)
        if uid in old and uid not in new:
            failures.append(uid)
    return dict(moves=moved, probes=len(cases), lost=sorted(set(failures)))


def commit(a, model, why, report):
    if a["model"] == model:
        return False
    record = dict(revision=a["revision"], model=a["model"], reason=why,
                  time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  observations=a["serial"], moved=len(report.get("moves", [])),
                  probes=report.get("probes", 0))
    a["history"] = (a["history"] + [record])[-VERSIONS:]
    a["model"] = model
    a["revision"] += 1
    return True


def review(db, model, why, search, apply):
    a = db["adaptive"]
    was, next_view = view(db), view(db, model)
    check = replay(was, next_view, search)
    check["changed"] = a["model"] != model
    check["applied"] = False
    if apply and not a["paused"]:
        if check["lost"]:
            a["review_due"] = True
        else:
            check["applied"] = commit(a, model, why, check)
            if why == "organize":
                a.update(review_due=False, reviewed=a["serial"])
            a["last_audit"] = a["serial"]
    check.update(revision=a["revision"], paused=a["paused"])
    return check


def rollback(db, target):
    a = db["adaptive"]
    chosen = next((row for row in reversed(a["history"])
                   if target is None or row["revision"] == target), None)
    if chosen is None:
        raise ValueError("没有该历史版本，先查看 history")
    commit(a, deepcopy(chosen["model"]), "rollback", {})
    a.update(paused=True, epoch=a["serial"], last_audit=a["serial"], review_due=False,
             reviewed=a["serial"])
    return dict(restored=chosen["revision"], revision=a["revision"], paused=True)


def project_hints(db):
    """Coarse project signals. Do not read documents or save individual filenames."""
    hints = []
    labels = project_labels(db)
    for src in db["sources"]:
        if src["mode"] != "project":
            continue
        counts = Counter()
        try:
            for item, is_dir in children(Path(src["path"])):
                if not is_dir and re.fullmatch(r"\.[A-Za-z0-9]{1,10}", item.suffix):
                    counts[item.suffix.casefold()] += 1
        except (ValueError, OSError):
            continue
        title = labels.get(Path(src["path"]), (None, src["project"]))[1]
        hints.append({"project": title, "extensions": dict(counts.most_common(12))})
    return hints


def status(db, scope, inventory=False):
    a = db["adaptive"]
    model = a["model"]
    active = {u: e for u, e in view(db)["entries"].items() if e["state"] != "停用"}
    counts = Counter(e["category"] for e in active.values())
    activity, by_id, bad, missed = Counter(), Counter(), Counter(), Counter()
    labels = defaultdict(set)
    for ev in events(a):
        uid = ev["id"]
        if uid not in active:
            continue
        if ev["result"] in ("success", "corrected"):
            activity[active[uid]["category"]] += 1
            by_id[uid] += 1
        if ev["result"] in ("failure", "rejected"):
            bad[uid] += 1
        if ev.get("instead"):
            missed[ev["instead"]] += 1
    tag_groups = defaultdict(set)
    for uid, e in active.items():
        labels[norm(e["name"])].add(uid)
        for t in e["tags"]:
            tag_groups[norm(t)].add(e["category"])
    groups = {name: dict(count=counts[name], adopted=activity[name],
                         user=model["user"].get(name, 0),
                         project=model["projects"].get(scope, {}).get(name, 0))
              for name in sorted(set(counts) | set(model["groups"]))}
    report = dict(revision=a["revision"], paused=a["paused"], observations=a["serial"],
                  active_window=len(events(a)), review_due=a["review_due"], categories=groups,
                  tool_weights=model["tools"], accepted=dict(by_id), problems=dict(bad),
                  corrected_away=dict(missed),
                  large_groups=[k for k, n in counts.items() if n >= 24],
                  similar_names=[sorted(s) for s in labels.values() if len(s) > 1][:12],
                  broad_tags=sorted(k for k, names in tag_groups.items() if k and len(names) >= 3)[:20])
    if inventory:
        report["project_hints"] = project_hints(db)
        report["rules"] = model["groups"]
        report["inventory"] = [
            dict(id=uid, name=e["name"], category=e["category"], project=e.get("project", ""),
                 tags=e["tags"][:10], purpose=e.get("purpose", "")[:100])
            for uid, e in sorted(active.items())]
    return report


def configure(sub, action):
    if action in ("search", "feedback", "audit", "organize"):
        sub.add_argument("--project", dest="context", help="项目路径，默认按当前工作目录匹配")
    if action == "init":
        sub.add_argument("--project", dest="roots", action="append", help="允许重复提供项目目录")
    if action in ("init", "audit"):
        sub.add_argument("--inventory", action="store_true")
    if action == "search":
        sub.add_argument("--explain", action="store_true")
        sub.add_argument("--neutral", action="store_true", help="保留分类，暂不使用偏好权重")
    if action in ("audit", "organize"):
        sub.add_argument("--apply", action="store_true")
    if action == "feedback":
        sub.add_argument("id")
        sub.add_argument("outcome", choices=EVENTS)
        sub.add_argument("--category", help="只在有纠正或独立分类依据时提供目标大类")
        sub.add_argument("--instead-of", help="被用户明确纠正的旧编号")
        sub.add_argument("--signal", help="条目中已有的一个短标签，用于本地回放")
        sub.add_argument("--event", help="本次实际使用的短编号，相同范围及工具内去重")
    if action == "rollback":
        sub.add_argument("revision", nargs="?", type=int)


def dispatch(db, args, scope, search):
    a, cmd = db["adaptive"], args.cmd
    if cmd == "init":
        return status(db, scope, args.inventory)
    if cmd == "feedback":
        recorded = evidence(db, args, scope)
        report = dict(recorded=recorded, observations=a["serial"])
        if recorded and (a["serial"] - a["last_audit"] >= BATCH or args.outcome == "corrected"):
            report["audit"] = review(db, propose(db), "feedback", search, True)
        report.update(revision=a["revision"], review_due=a["review_due"])
        return report
    if cmd == "organize":
        if a["paused"] and args.apply:
            raise ValueError("分类学习暂停，先明确恢复再提交方案")
        payload = sys.stdin.buffer.read(512 * 1024 + 1)
        if len(payload) > 512 * 1024:
            raise ValueError("请分批提交分类方案")
        model = plan(db, json.loads(payload.decode("utf-8-sig")))
        result = review(db, model, "organize", search, args.apply)
        if not args.apply:
            result["proposed_groups"] = model["groups"]
        return result
    if cmd == "audit":
        model = propose(db)
        check = review(db, model, "audit", search, args.apply)
        result = status(db, scope, args.inventory)
        result.update(proposal=check)
        if not args.apply:
            result["proposed_weights"] = {k: model[k] for k in ("user", "tools")}
            result["proposed_weights"]["project"] = model["projects"].get(scope, {})
        return result
    if cmd == "history":
        return dict(revision=a["revision"], paused=a["paused"],
                    revisions=[{k: v for k, v in h.items() if k != "model"} for h in a["history"]])
    if cmd == "rollback":
        return rollback(db, args.revision)
    if cmd == "resume":
        a["paused"] = False
        return dict(revision=a["revision"], paused=False)
    raise ValueError("未知维护命令")
