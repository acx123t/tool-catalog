#!/usr/bin/env python3
"""Local tool discovery and search. Python 3.10+, stdlib only. Never runs a tool."""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import adaptive
from registry import (MODES, STATES, STATUS, add_source, canonical, load, locked,
                      refresh, register, save, validate, words, key)

# Generic vocabulary. Names of personal projects belong in the private registry.
GROUPS = [
    "查找 查重 discover lookup search 搜索 检索", "去重 deduplicate dedup 重复项",
    "转码 转格式 transcode convert 格式转换", "对照 对比 比较 compare comparison ab",
    "录音 录制声音 recording", "语音合成 文字转语音 文本转语音 tts 朗读",
    "转写 语音识别 asr 转录 听写 语音转文字", "换声 变声 音色转换 声线转换 voice-conversion",
    "唱歌 演唱 歌声 歌唱 singing vocals 唱首歌 唱一首歌", "音乐 配乐 music bgm", "音频 声音 audio",
    "图像 图片 image 图像处理", "缩略图 thumbnail thumb", "批量 批处理 batch",
    "视频 video 影片", "动画 动效 animation", "动图 gif", "截图 截屏 screenshot",
    "翻译 translate translation", "缩放 resize rescale 缩图 图片大小 调整尺寸", "压缩 compress compression", "归档 archive",
    "降噪 denoise 去噪", "循环 loop 接缝", "测试 验证 验收 verify check test",
    "调试 debug 排障", "游戏 game", "平衡 balance", "角色 人物 character",
    "表格 spreadsheet excel", "导出 export", "剪辑 editing 剪片", "字幕 captions subtitle",
    "整理 清洗 clean", "分析 analyze analysis", "抽帧 提帧 提取帧", "录屏 屏幕录制",
    "预览 预演 preview", "压制 编码 encode", "人声分离 分离人声 提取人声",
    "卡顿 掉帧 停顿 卡帧", "文档 document", "仿真 模拟 simulation simulate",
]
STOP = {"the", "with", "and", "for", "to", "of", "tool", "tools", "skill", "skills",
        "ai", "py", "js", "生成", "制作", "目录", "之前", "工具", "项目", "那个", "以前", "现有", "帮我", "能否"}
WEIGHTS = dict(id=60, name=50, aliases=40, tags=28, project=18, category=12, kind=6,
               category_keywords=8, registered_category=7)


def norm(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s).casefold())


def tokens(s):
    return re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", unicodedata.normalize("NFKC", s).casefold())


def meaningful(word):
    return len(word) >= 2 and word not in STOP and not word.isdigit()


def contains(word, query, terms):
    if not meaningful(word):
        return False
    if word.isascii() and len(word) <= 4:
        return word in terms or word == query
    return word in query


def features(uid, e):
    bag = {}
    for field, strength in WEIGHTS.items():
        raw = uid if field == "id" else e.get(field, "")
        for label in (raw if isinstance(raw, list) else [raw]):
            items = [(norm(label), strength)] + [(p, strength * .5) for p in tokens(label)]
            for value, factor in items:
                if meaningful(value) and (value not in bag or factor > bag[value][0]):
                    bag[value] = (factor, label, field)
    return bag


def search(db, text, limit=5, where=None, scope="", neutral=False, explain=None):
    query, terms = norm(text), set(tokens(text))
    if not query:
        return []
    aliases = {}
    for group in GROUPS:
        items = list(map(norm, group.split()))
        hits = [it for it in items if contains(it, query, terms)]
        if hits:
            for it in items:
                aliases[it] = hits[0]
    pool = [(uid, e, features(uid, e)) for uid, e in db["entries"].items()
            if e["state"] != "停用" and (not where or norm(where) in norm(e["category"]))]
    df = collections.Counter(k for _, _, bag in pool for k in bag)
    matches = []
    model = db.get("adaptive", {}).get("model", {})
    for uid, e, bag in pool:
        reasons = {}
        if e.get("auto") and e["kind"] == "Skill":
            # Descriptions are data. A matched span is enough to choose what to inspect.
            desc = norm(e.get("purpose", ""))
            for size in range(min(10, len(query)), 2, -1):
                span = next((query[i:i+size] for i in range(len(query) - size + 1)
                             if not query[i:i+size].isascii() and query[i:i+size] in desc), "")
                if span:
                    reasons[span] = (12 * size, "说明含" + span)
                    break
        for word, (strength, label, field) in bag.items():
            direct = contains(word, query, terms)
            matched, factor = word, 1
            if not direct:
                if word in aliases:
                    matched, factor = aliases[word], .43
                elif meaningful(query) and query in word and (not query.isascii() or len(query) >= 4):
                    matched, factor = query, .44
                else:
                    continue
            rarity = 1 + .28 * math.log((len(pool) + 1) / (df[word] + 1))
            points = strength * rarity * factor * (1 + .11 * min(len(matched), 9))
            if direct and query == word:
                points += 160 if field in {"id", "name", "aliases"} else 50
            detail = label if direct else f"{matched}→{label}"
            if matched not in reasons or points > reasons[matched][0]:
                reasons[matched] = (points, detail)
        kept = {}
        for hit, row in sorted(reasons.items(), key=lambda pair: -pair[1][0]):
            if not any(hit in prior or prior in hit for prior in kept):
                kept[hit] = row
        points = sum(v[0] / (1 + i * .36) for i, v in enumerate(list(kept.values())[:5]))
        if not points:
            desc = norm(e.get("purpose", ""))
            fragments = {t for t in terms if meaningful(t)} | set(aliases)
            hit = next((s for s in sorted(fragments, key=lambda t: (-len(t), t))
                        if len(s) >= 2 and s in desc), None)
            if hit:
                kept[hit] = (4, "用途含" + hit)
                points = 4
            elif len(query) >= 4 and any(query in norm(Path(p).name) for p in e.get("members", [])):
                kept[query] = (9, "配套脚本")
                points = 9
        if points:
            points *= {"missing": .14, "blocked": .08, "changed": .82}.get(e["availability"], 1)
            points *= {"待核验": .77, "仅参考": .76, "需适配": .94}.get(e["state"], 1)
            matches.append((points, uid, [row[1] for row in kept.values()][:4]))
    # Determine eligibility before applying any personalized tie-breaks.
    floor = min(14, max((row[0] for row in matches), default=0) * .12)
    ranked = []
    for points, uid, reasons in matches:
        if points < floor:
            continue
        e = db["entries"][uid]
        exact = query in {norm(uid), norm(e["name"]), *(norm(x) for x in e["aliases"])}
        if model and not neutral:
            parts = adaptive.weights(model, scope, uid, e["category"])
        else:
            parts = dict(user=0, project=0, tool=0, factor=1)
        if exact:
            parts["factor"] = 1
        score = points * parts["factor"]
        if explain is not None:
            explain[uid] = dict(base=round(points, 3), final=round(score, 3), exact=exact, **parts)
        ranked.append((exact, score, uid, reasons))
    ranked.sort(key=lambda row: (-row[0], -row[1], row[2]))
    return [(uid, reasons) for _, _, uid, reasons in ranked[:limit]]


def brief(uid, e, why=None):
    result = {k: e.get(k, "") for k in
              ("name", "category", "kind", "purpose", "state", "availability", "project")}
    return dict(id=uid, **result, match=why or [])


def compact(row):
    why = " · 命中 " + "、".join(row["match"]) if row.get("match") else ""
    detail = row['purpose'][:84] or row['category']
    return (f"[{row['id']}] {row['name']} · {row['state']}/{STATUS[row['availability']]} · "
            f"{detail}{why}")


def overview(db):
    counts = collections.Counter(e["category"] for e in db["entries"].values() if e["state"] != "停用")
    return " / ".join(f"{k} {v}" for k, v in sorted(counts.items()))


def render(db):
    def clean(s):
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(
            "|", "｜").replace("\n", " ").replace("[", "［").replace("]", "］").replace(chr(96), "'")
    lines = ["# 本机工具目录", "", "此文件随检索自动生成。通过 register 维护条目，通过 learn 补充检索词。",
             "", "“入口在”仅表示文件或目录存在。使用前按当前项目核对环境和权限。", "", overview(db), ""]
    if "adaptive" in db:
        a = db["adaptive"]
        lines.extend([f"分类与权重版本 {a['revision']} · 有效窗口内 {len(adaptive.events(a))} 条结果 · "
                      + ("学习已暂停" if a["paused"] else "学习已开启"), "",
                      "使用结果只在本机维护。点击目录或重复检索不会提高权重。", ""])
        if a["model"]["user"]:
            lines.extend(["用户大类偏好（中性为 0）", ""])
            lines.extend(f"- {clean(c)} {v:+.1%}" for c,v in sorted(a["model"]["user"].items()))
    rows = sorted(db["entries"].items(), key=lambda it: (it[1]["category"], it[1]["name"], it[0]))
    last = None
    for uid, e in rows:
        if e["state"] == "停用":
            continue
        if e["category"] != last:
            last = e["category"]
            lines += ["", "## " + clean(last), "", "| 名称及编号 | 用途及标签 | 来源及入口 | 使用条件 |",
                      "|---|---|---|---|"]
        title = f"**{clean(e['name'])}**<br>{uid}"
        tags = " ".join("#" + clean(t) for t in dict.fromkeys(e.get("tags", []) + e.get("aliases", [])))
        what = clean(e.get("purpose", "")) + "<br>" + tags
        loc = clean(e.get("project", "")) + "<br>"
        if e.get("path"):
            loc += f"[{clean(Path(e['path']).name)}](<{Path(e['path']).as_uri()}>)"
        else:
            loc += clean(e["via"])
        info = e["state"] + " · " + STATUS[e["availability"]]
        for k in ("note", "proof"):
            if e.get(k):
                info += "<br>" + clean(e[k])
        lines.append(f"| {title} | {what} | {loc} | {info} |")
    return "\n".join(lines) + "\n"


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", help="单独的私有数据目录，放在代码目录之外")
    commands = p.add_subparsers(dest="cmd", required=True)
    for action in ("search", "list", "show", "sync", "check", "register", "source", "learn", "retire", *adaptive.COMMANDS):
        sub = commands.add_parser(action)
        sub.add_argument("--json", action="store_true")
        adaptive.configure(sub, action)
        if action in ("list", "search"):
            sub.add_argument("--category")
            sub.add_argument("--limit", type=int, default=5 if action == "search" else 10000)
        if action == "show":
            sub.add_argument("--all", action="store_true", help="列出全部配套入口")
        if action == "search":
            sub.add_argument("query", nargs="+")
        if action == "list":
            sub.add_argument("--pending", action="store_true")
        if action in ("learn", "show", "register", "retire"):
            sub.add_argument("id")
        if action == "learn":
            sub.add_argument("aliases", help="仅填写可复用的短别名，逗号分隔")
        if action == "register":
            for option in ("name", "kind", "path", "via", "purpose", "note", "proof"):
                sub.add_argument("--" + option)
            sub.add_argument("--aliases", type=words)
            sub.add_argument("--related", type=words)
            sub.add_argument("--state", choices=STATES)
        if action in ("register", "source"):
            sub.add_argument("--project")
            sub.add_argument("--category")
            sub.add_argument("--tags", type=words)
        if action == "source":
            sub.add_argument("mode", choices=MODES)
            sub.add_argument("root")
    return p


def run(args):
    home = os.environ.get("CODEX_HOME") or Path.home() / ".codex"
    folder = canonical(args.data or Path(home) / "tool-catalog")
    skill = Path(__file__).resolve().parents[1]
    project = skill.parent if (skill.parent / "tests" / "test_catalog.py").is_file() else skill
    if folder == project or project in folder.parents:
        raise ValueError("请将数据目录放到 Skill 之外")
    with locked(folder):
        fresh = not (folder / "registry.json").exists()
        db = load(folder, defaults=not args.data)
        a = adaptive.setup(db)
        entries = db["entries"]
        cmd = args.cmd
        if cmd == "init":
            adaptive.bootstrap(db, args.roots)
        elif fresh and not args.data and cmd in ("sync", "search", "list"):
            adaptive.bootstrap(db, None, implicit=True)
        if cmd == "source":
            add_source(db, args.root, args.mode, args.project, args.category, args.tags)
        if cmd == "register":
            before = {uid: key(e["path"]) for uid, e in entries.items() if e.get("path") and e.get("auto")}
            register(db, args.id, vars(args))
            adaptive.remap(db, before)
            if args.category:
                # A direct correction to the registered category supersedes a learned one.
                a["model"]["moves"].pop(args.id, None)
                if a["serial"]:
                    a["model"]["reviewed_at"][args.id] = a["serial"]
            elif entries[args.id]["category"] in adaptive.GENERIC:
                a["review_due"] = True
        if cmd in {"learn", "retire"}:
            e = entries[args.id]
            if cmd == "learn":
                terms = words(args.aliases)
                if not terms or any(len(t) > 50 for t in terms):
                    raise ValueError("每个检索别名用 1 至 50 个字符")
                e["aliases"] = list(dict.fromkeys(e.get("aliases", []) + terms))
            else:
                e["state"] = "停用"
        new, issues = refresh(db)
        if new:
            a["review_due"] = True
        scope = adaptive.scope_of(db, getattr(args, "context", None)) if cmd in (
            "search", "feedback", "audit", "organize", "init") else ""
        custom = adaptive.dispatch(db, args, scope, search) if cmd in adaptive.COMMANDS else None
        validate(db)
        snapshot = adaptive.view(db)
        save(folder, db, render(snapshot))
    entries = snapshot["entries"]
    report = dict(count=len(entries), sources=len(db["sources"]), added=len(new),
                  states=dict(collections.Counter(e["state"] for e in entries.values())),
                  availability=dict(collections.Counter(e["availability"] for e in entries.values())),
                  issues=issues)
    if custom is not None:
        result = custom
        lines = [json.dumps(result, ensure_ascii=False, indent=2)]
    elif cmd == "search":
        explain = {} if args.explain else None
        hits = search(snapshot, " ".join(args.query), max(1, min(args.limit, 50)), args.category,
                      scope, args.neutral, explain)
        result = dict(matches=[brief(uid, entries[uid], why) for uid, why in hits],
                      review_due=bool(a["review_due"] and not a["paused"]), revision=a["revision"])
        if not hits:
            result["fallback"] = overview(snapshot)
        if explain is not None:
            for row in result["matches"]:
                row["ranking"] = explain[row["id"]]
        lines = [compact(row) + (" " + json.dumps(row["ranking"]) if explain is not None else "")
                 for row in result["matches"]] or ["未命中。可按领域换词检索。", overview(snapshot)]
        if result["review_due"]:
            lines.append("目录待整理。按 Skill 的首次建类或例行复查说明运行 audit --inventory。")
    elif cmd == "list":
        result = [brief(uid, e) for uid, e in sorted(entries.items()) if e["state"] != "停用"
                  and (not args.category or norm(args.category) in norm(e["category"]))
                  and (not args.pending or e["state"] == "待核验")][:max(1, args.limit)]
        lines = [compact(row) for row in result]
    elif cmd in {"register", "retire", "learn", "show"}:
        entry = entries[args.id]
        related = [brief(uid, entries[uid]) for uid in entry.get("related", [])
                   if entries[uid]["state"] != "停用"]
        result = dict(id=args.id, **entry, suggestions=related)
        if not getattr(args, "all", False) and len(result.get("members", [])) > 5:
            result["member_count"] = len(result["members"])
            result["members"] = result["members"][:5]
        lines = [json.dumps(result, ensure_ascii=False, indent=2)]
    else:
        result = report
        if cmd == "check":
            result["review"] = {uid: e["availability"] for uid, e in entries.items()
                                if e["state"] != "停用" and e["availability"] in ("missing", "changed", "blocked")}
        lines = [json.dumps(result, ensure_ascii=False, indent=2)]
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print("\n".join(lines))
    if issues and cmd not in {"sync", "source", "check"}:
        print(f"有 {len(issues)} 个来源异常，请运行 check", file=sys.stderr)
    if cmd == "check" and (issues or result["review"]):
        return 1
    if cmd in ("audit", "organize") and args.apply and result.get("proposal", result).get("lost"):
        return 2
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(run(parser().parse_args()))
    except (OSError, KeyError, ValueError, TypeError) as error:
        sys.exit(f"目录操作失败 · {error}")
