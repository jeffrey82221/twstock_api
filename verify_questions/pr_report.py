"""產生 PR 描述裡的資料品質報告（README 指令 8 第 7 步）。

三節，用標記包起來，每輪 push 後整段重產、不要手改：
  ## 資料品質維度的變化（圖）  DATA_QUALITY_DIMENSIONS.md §4.1 在 PR 每個 commit 的值（斷言數、表覆蓋、通過率、未結負擔）
  ## 已修復的 issue            LEDGER Issues 表：head 是 closed、base 不是（或還沒有）的
  ## 未結 issue                LEDGER Issues 表：head 不是 closed 的

全部從 git 讀（`git show <ref>:<path>`），不讀工作目錄，所以驗證 agent（主目錄）與修復 agent（worktree）
在 push 之後跑出來的結果相同。

  python verify_questions/pr_report.py --pr 82 --update     # 重產並寫回 PR 描述（標記外的內容不動）
  python verify_questions/pr_report.py --pr 82              # 只印出三節
  python verify_questions/pr_report.py --branch enhance/x --new-body > body.md   # 第一次開 PR 用的描述
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DOC = "verify_questions/DATA_QUALITY_DIMENSIONS.md"
LEDGER = "verify_questions/LEDGER.md"
ORDER = ["完整性", "一致性", "準確性", "時點正確性", "唯一性", "有效性", "合理性", "可取得性", "及時性", "精確性"]
MARK_START = "<!-- dq-report:start（verify_questions/pr_report.py 產生；每輪 push 後重產，不要手改這段） -->"
MARK_END = "<!-- dq-report:end -->"
LEGACY_HEADINGS = ("## 資料品質維度的變化", "## 已修復的 issue", "## 未結 issue")
# 這些 commit 之前，§4.1 的欄位口徑不同（表覆蓋把 N/A 算進分母、最近結果含 draft 試跑），畫圖從這裡開始。
DEFINITION_CHANGES = {"coverage": "9be0fca", "results": "9be0fca"}
MAX_POINTS = 18
SEVERITY_ORDER = {"S1": 1, "S2": 2, "S3": 3, "S4": 4}


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], capture_output=True, text=True, check=True).stdout


def git_show(ref, path):
    try:
        return git("show", f"{ref}:{path}")
    except subprocess.CalledProcessError:
        return None


def _num(cell):
    return re.sub(r"[*\s]", "", cell)


def parse_dimensions(text):
    """§4.1 表 → {維度: {assertions, cov, cov_total, passed, failed, fixed, open, burden}}；找不到表回 {}。"""
    if not text or "## 4." not in text:
        return {}
    lines = text.split("## 4.", 1)[1].splitlines()
    header = None
    for i, line in enumerate(lines):
        if line.startswith("|") and "維度" in line and "斷言數" in line:
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            start = i + 2
            break
    if header is None:
        return {}

    def col(prefix):
        return next((j for j, c in enumerate(header) if c.startswith(prefix)), None)

    i_assert, i_cov, i_res, i_issue, i_burden = col("斷言數"), col("表覆蓋"), col("最近結果"), col("Issue"), col("未結負擔")
    dims = {}
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        name = _num(cells[0])
        if name not in ORDER:
            continue
        row = {}
        if i_assert is not None and re.fullmatch(r"\d+", _num(cells[i_assert])):
            row["assertions"] = int(_num(cells[i_assert]))
        if i_cov is not None:
            m = re.match(r"(\d+)[／/](\d+)", _num(cells[i_cov]))
            if m:
                row["cov"], row["cov_total"] = int(m.group(1)), int(m.group(2))
        if i_res is not None:
            m = re.match(r"(\d+)[／/](\d+)", _num(cells[i_res]))
            if m:
                row["passed"], row["failed"] = int(m.group(1)), int(m.group(2))
        if i_issue is not None:
            m = re.match(r"(\d+)(?:[（(](\d+)[／/](\d+)[）)])?", _num(cells[i_issue]))
            if m:
                row["issues"] = int(m.group(1))
                row["fixed"] = int(m.group(2)) if m.group(2) else 0
                row["open"] = int(m.group(3)) if m.group(3) else 0
        if i_burden is not None and re.fullmatch(r"\d+", _num(cells[i_burden])):
            row["burden"] = int(_num(cells[i_burden]))
        dims[name] = row
    return dims


def round_of(subject):
    m = re.search(r"第\s*(\d+)\s*輪", subject)
    return int(m.group(1)) if m else None


def collect_points(base, head):
    """PR 範圍內改到 DOC 的 commit，每輪取最後一個 → [(label, sha, dims)]，最多 MAX_POINTS 點（保留頭尾）。"""
    log = git("log", "--reverse", "--format=%H%x09%s", f"{base}..{head}", "--", DOC).splitlines()
    points, current = [], None
    base_dims = parse_dimensions(git_show(base, DOC))
    if base_dims:
        points.append(("base", git("rev-parse", base).strip(), base_dims))
    for entry in log:
        sha, subject = entry.split("\t", 1)
        current = round_of(subject) or current
        dims = parse_dimensions(git_show(sha, DOC))
        if not dims:
            continue
        label = f"r{current}" if current is not None else "起點"
        if points and points[-1][0] == label:
            points[-1] = (label, sha, dims)
        else:
            points.append((label, sha, dims))
    return downsample(points, MAX_POINTS)


def downsample(points, limit):
    if len(points) <= limit:
        return points
    step = (len(points) - 1) / (limit - 1)
    keep = sorted({round(i * step) for i in range(limit)})
    return [points[i] for i in keep]


def since(points, key):
    """口徑改變的 commit 在範圍內時，從它（或它之後的第一個點）開始。"""
    marker = DEFINITION_CHANGES.get(key)
    if not marker:
        return points
    try:
        marker_sha = git("rev-parse", marker).strip()
    except subprocess.CalledProcessError:
        return points
    shas = [sha for _, sha, _ in points]
    for i, sha in enumerate(shas):
        if sha == marker_sha or is_ancestor(marker_sha, sha):
            return points[i:]
    return points


def is_ancestor(a, b):
    return subprocess.run(["git", "-C", REPO, "merge-base", "--is-ancestor", a, b]).returncode == 0


def series(points, fn):
    """[(label, value)]，去掉開頭沒有值的點，中間缺值沿用前一個。"""
    out, last = [], None
    for label, _, dims in points:
        try:
            value = fn(dims)
        except (KeyError, ZeroDivisionError, TypeError):
            value = None
        if value is None:
            if last is None:
                continue
            value = last
        out.append((label, value))
        last = value
    return out


def fmt(v):
    return f"{v:.1f}" if isinstance(v, float) else str(v)


def chart(title, data, ymin, ymax, unit):
    # 類別一律加引號：GitHub 的 mermaid 不接受未加引號的非 ASCII（例如「起點」），整張圖會 Lexical error
    labels = ", ".join(f'"{l}"' for l, _ in data)
    values = ", ".join(fmt(v) for _, v in data)
    return (
        "```mermaid\nxychart-beta\n"
        f'    title "{title}"\n    x-axis [{labels}]\n    y-axis "{unit}" {ymin} --> {ymax}\n'
        f"    line [{values}]\n```\n"
    )


def total(dims, key):
    return sum(d[key] for d in dims.values())


def pass_rate(d):
    n = d["passed"] + d["failed"]
    return round(100 * d["passed"] / n, 1)


def figures(points, base, head):
    if len(points) < 2:
        return "## 資料品質維度的變化（圖）\n\n本 PR 還沒有改到 `DATA_QUALITY_DIMENSIONS.md` §4.1 的 commit，沒有可畫的變化。\n"
    first, last = points[0], points[-1]
    out = ["## 資料品質維度的變化（圖）", ""]
    out.append(
        f"資料來源：本 PR 改到 `{DOC}` 的 commit（`{first[1][:7]}` {first[0]} → `{last[1][:7]}` {last[0]}），逐一讀 §4.1 的"
        "「斷言數」「表覆蓋」「最近結果 ✓／✗」「未結負擔」欄。x 軸是驗證輪次（commit 訊息的「第 N 輪」），每輪取最後一個改到此檔的 commit"
        f"；點數多於 {MAX_POINTS} 時等距取樣（保留頭尾）。由 `verify_questions/pr_report.py` 產生。\n"
    )

    # 圖 1
    tot = series(points, lambda d: total(d, "assertions"))
    ymax = max(v for _, v in tot)
    out.append("### 圖 1：斷言數\n")
    out.append(chart(f"全部維度：斷言數 {tot[0][1]} → {tot[-1][1]}", tot, 0, (ymax // 100 + 1) * 100, "條"))
    per = {k: series(points, lambda d, k=k: d[k]["assertions"]) for k in ORDER}
    per = {k: s for k, s in per.items() if s}
    cap = max(v for s in per.values() for _, v in s)
    cap = (cap // 10 + 1) * 10
    out.append(f"<details><summary>各維度斷言數（{len(per)} 張小圖，y 軸都是 0–{cap} 條）</summary>\n")
    for k, s in per.items():
        out.append(chart(f"{k}：斷言數 {s[0][1]} → {s[-1][1]}", s, 0, cap, "條"))
    out.append("</details>\n")
    growth = sorted(per.items(), key=lambda kv: kv[1][-1][1] - kv[1][0][1], reverse=True)[:3]
    ratio = tot[-1][1] / tot[0][1] if tot[0][1] else 0
    out.append(
        f"> **圖 1 說明**：斷言數 {tot[0][1]} → {tot[-1][1]} 條（{ratio:.1f} 倍）。增加最多："
        + "、".join(f"{k} {s[0][1]} → {s[-1][1]}" for k, s in growth)
        + "。維度晚於起點才出現時，小圖從它出現的那一輪畫起。\n"
    )

    # 圖 2
    cov_points = since(points, "coverage")
    out.append("### 圖 2：表覆蓋率（驗證 coverage）\n")
    cov = {k: series(cov_points, lambda d, k=k: round(100 * d[k]["cov"] / d[k]["cov_total"])) for k in ORDER}
    cov = {k: s for k, s in cov.items() if s}
    raw = {k: (cov_points[0][2].get(k, {}), cov_points[-1][2].get(k, {})) for k in cov}
    out.append(f"<details open><summary>各維度表覆蓋率（{len(cov)} 張小圖，y 軸 0–100%）</summary>\n")
    for k, s in cov.items():
        a, b = raw[k]
        label = f"{a.get('cov', '?')}/{a.get('cov_total', '?')} → {b.get('cov', '?')}/{b.get('cov_total', '?')}"
        out.append(chart(f"{k}：表覆蓋 {label}", s, 0, 100, "%"))
    out.append("</details>\n")
    avg = lambda i: round(sum(s[i][1] for s in cov.values()) / len(cov))
    full = [k for k, s in cov.items() if s[-1][1] == 100]
    gains = sorted(cov.items(), key=lambda kv: kv[1][-1][1] - kv[1][0][1], reverse=True)[:3]
    note = f"> **圖 2 說明**：各維度平均表覆蓋 {avg(0)}% → {avg(-1)}%（有斷言的表 ÷ 適用的表；`N/A` 格不算適用）。"
    if full:
        note += "已滿格：" + "、".join(full) + "。"
    note += "提高最多：" + "、".join(f"{k} {s[0][1]}% → {s[-1][1]}%" for k, s in gains) + "。"
    if cov_points is not points:
        note += f"圖 2、圖 3 從 `{cov_points[0][1][:7]}` 畫起：更早的版本口徑不同（表覆蓋把 N/A 算進分母、最近結果含 draft 試跑）。"
    out.append(note + "\n")

    # 圖 3
    res_points = since(points, "results")
    out.append("### 圖 3：斷言通過率\n")
    rate = series(res_points, lambda d: round(100 * total(d, "passed") / (total(d, "passed") + total(d, "failed")), 1))
    low = min(v for _, v in rate)
    ymin = max(0, int(low // 10 * 10))
    out.append(chart(f"全部維度：斷言通過率 {fmt(rate[0][1])}% → {fmt(rate[-1][1])}%（y 軸從 {ymin}% 起）", rate, ymin, 100, "%"))
    failing = [k for k in ORDER if any(d.get(k, {}).get("failed") for _, _, d in res_points)]
    if failing:
        out.append(f"<details open><summary>出現過 FAIL 的維度（{len(failing)} 張小圖）</summary>\n")
        for k in failing:
            s = series(res_points, lambda d, k=k: pass_rate(d[k]))
            a, b = res_points[0][2][k], res_points[-1][2][k]
            title = f"{k}：通過率 {a['passed']}/{a['passed'] + a['failed']} → {b['passed']}/{b['passed'] + b['failed']}"
            out.append(chart(title, s, max(0, int(min(v for _, v in s) // 10 * 10)), 100, "%"))
        out.append("</details>\n")
    end = res_points[-1][2]
    always = [k for k in ORDER if k in end and not any(d.get(k, {}).get("failed") for _, _, d in res_points)]
    out.append(
        f"> **圖 3 說明**：最近結果 {total(end, 'passed')} PASS、{total(end, 'failed')} FAIL。"
        "斷言 FAIL 後的流程是開 issue → 修 → 重跑（README §7.3），通過率會一直被拉回接近 100%，**只看這張不能證明品質提升**；看圖 4。"
        + ("一直 100% 的維度：" + "、".join(always) + "（代表目前的斷言沒抓到問題，不代表沒有問題）。" if always else "")
        + "\n"
    )

    # 圖 4
    out.append("### 圖 4：未結 issue 負擔（品質是否真的提升，主要看這張）\n")
    out.append("未結負擔 = 未結 issue 的嚴重度加權和（S1=8、S2=4、S3=2、S4=1，PM 指定），取自 §4.1。斷言的作用是找出缺陷，找到的缺陷有沒有修掉才代表品質變好。\n")
    burden = series(points, lambda d: total(d, "burden"))
    opened = series(points, lambda d: total(d, "open"))
    top = max(v for _, v in burden)
    out.append(chart(f"全部維度：未結負擔 {burden[0][1]} → {burden[-1][1]}", burden, 0, max(10, (top // 10 + 1) * 10), "加權分"))
    out.append(chart(f"全部維度：未結 issue 數 {opened[0][1]} → {opened[-1][1]}", opened, 0, max(5, max(v for _, v in opened) + 2), "個"))
    a, b = points[0], points[-1]
    out.append(f"| 維度 | {a[0]} 未結負擔 | {b[0]} 未結負擔 | {a[0]} issue（已修＋未結） | {b[0]} issue（已修＋未結） |")
    out.append("| --- | ---: | ---: | --- | --- |")
    for k in ORDER:
        x, y = a[2].get(k), b[2].get(k)
        if not y:
            continue
        cell = lambda r, key: str(r[key]) if r and key in r else "—"
        issue = lambda r: f"{r['fixed']}＋{r['open']}" if r and "fixed" in r else "—"
        out.append(f"| {k} | {cell(x, 'burden')} | {cell(y, 'burden')} | {issue(x)} | {issue(y)} |")
    peak = max(burden, key=lambda lv: lv[1])
    out.append("")
    out.append(
        f"> **圖 4 說明**：未結負擔 {burden[0][1]} → {burden[-1][1]}，期間最高 {peak[1]}（{peak[0]}）；未結 issue {opened[0][1]} → {opened[-1][1]} 個。"
        "負擔回升通常是新斷言找到既有缺陷，不是品質退步；要看的是之後有沒有降回來。\n"
    )
    out.append(
        "> **怎麼合起來看**：圖 1、圖 2 是「檢查得更多、更廣」，圖 3 是「已知的檢查幾乎都過」，圖 4 是「找到的缺陷修掉了」。四張合起來才能說資料品質有提升。\n"
    )
    return "\n".join(out)


def parse_issues(text):
    """LEDGER Issues 表 → {ID: {cells…}}。"""
    m = re.search(r"^## Issues\b", text or "", re.M)
    if not m:
        return {}
    sec = text[m.end():].split("\n## ", 1)[0]
    rows = {}
    for line in sec.splitlines():
        if not line.startswith("| [I"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if len(cells) < 6:
            continue
        m = re.match(r"\[(I\d+)\]", cells[0])
        if not m:
            continue
        rows[m.group(1)] = {
            "link": cells[0], "severity": cells[1], "dimension": cells[2], "title": cells[4],
            "status": cells[5], "commit": cells[7] if len(cells) > 7 else "",
        }
    return rows


def absolute_links(cell, repo, branch):
    return re.sub(r"\]\((issues|questions|fixes|runs)/", rf"](https://github.com/{repo}/blob/{branch}/verify_questions/\1/", cell)


def is_closed(status):
    return status.startswith("closed")


def severity_key(item):
    iid, row = item
    return (SEVERITY_ORDER.get(row["severity"][:2], 9), int(iid[1:]))


def short(text, limit=160):
    """截到 limit 字；截點落在 markdown 連結裡時，退到連結開頭，不留半個連結。"""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = limit - 1
    for m in re.finditer(r"\[[^\]]*\]\([^)]*\)", text):
        if m.start() < cut < m.end():
            cut = m.start()
            break
    return text[:cut].rstrip() + "…"


def issue_sections(base_ledger, head_ledger, repo, branch):
    before, after = parse_issues(base_ledger), parse_issues(head_ledger)
    fixed = {i: r for i, r in after.items() if is_closed(r["status"]) and not (i in before and is_closed(before[i]["status"]))}
    still = {i: r for i, r in after.items() if not is_closed(r["status"])}
    out = [f"## 已修復的 issue（本 PR 內關閉，{len(fixed)} 個）", ""]
    if fixed:
        out.append("| Issue | 嚴重度 | 維度 | 問題 | 結案 | 修復 commit |")
        out.append("| --- | --- | --- | --- | --- | --- |")
        for iid, r in sorted(fixed.items(), key=severity_key):
            note = re.sub(r"^closed[（(]?|[）)]$", "", r["status"]).strip() or "—"
            out.append(
                f"| {absolute_links(r['link'], repo, branch)} | {r['severity']} | {r['dimension']} | {absolute_links(short(r['title']), repo, branch)} | "
                f"{absolute_links(short(note), repo, branch)} | {r['commit'] or '—'} |"
            )
    else:
        out.append("本 PR 還沒有關閉的 issue。")
    out += ["", f"## 未結 issue（{len(still)} 個）", ""]
    if still:
        out.append("| Issue | 嚴重度 | 維度 | 問題 | 狀態 |")
        out.append("| --- | --- | --- | --- | --- |")
        for iid, r in sorted(still.items(), key=severity_key):
            out.append(
                f"| {absolute_links(r['link'], repo, branch)} | {r['severity']} | {r['dimension']} | {absolute_links(short(r['title']), repo, branch)} | "
                f"{absolute_links(short(r['status'], 200), repo, branch)} |"
            )
    else:
        out.append("無。")
    return "\n".join(out) + "\n"


def report(base, head, repo, branch):
    points = collect_points(base, head)
    body = figures(points, base, head) + "\n" + issue_sections(git_show(base, LEDGER), git_show(head, LEDGER), repo, branch)
    return f"{MARK_START}\n\n{body}\n{MARK_END}"


def replace_block(body, block):
    """有標記就換掉標記之間；沒有就移除舊的三節（手寫版）並放在第一節的位置；都沒有就放在署名行之前。"""
    if MARK_START.split("（")[0] in body and MARK_END in body:
        start = body.index(MARK_START.split("（")[0])
        end = body.index(MARK_END) + len(MARK_END)
        return body[:start] + block + body[end:]
    lines = body.split("\n")
    keep, insert_at, skipping = [], None, False
    for line in lines:
        if line.startswith("## "):
            skipping = line.startswith(LEGACY_HEADINGS)
            if skipping and insert_at is None:
                insert_at = len(keep)
        if not skipping:
            keep.append(line)
    if insert_at is not None:
        keep[insert_at:insert_at] = [block, ""]
        return "\n".join(keep)
    sign = next((i for i, l in enumerate(keep) if l.startswith("🤖 Generated")), None)
    if sign is None:
        return body.rstrip("\n") + "\n\n" + block + "\n"
    keep[sign:sign] = [block, ""]
    return "\n".join(keep)


def gh_json(*args):
    return json.loads(subprocess.run(["gh", *args], capture_output=True, text=True, check=True, cwd=REPO).stdout)


def repo_name():
    url = git("remote", "get-url", "origin").strip()
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    return m.group(1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pr", type=int, help="PR 編號；省略時用 --branch 找 open 的 PR")
    ap.add_argument("--branch", help="PR 的 head 分支（共用分支，例：enhance/data_quality）")
    ap.add_argument("--base", default="main", help="base 分支（預設 main；有 --pr 時用 PR 的 base）")
    ap.add_argument("--update", action="store_true", help="寫回 PR 描述（只換標記之間）")
    ap.add_argument("--new-body", action="store_true", help="印出第一次開 PR 用的完整描述")
    args = ap.parse_args(argv)

    pr = None
    if args.pr:
        pr = gh_json("pr", "view", str(args.pr), "--json", "number,headRefName,baseRefName,body")
        branch, base = pr["headRefName"], pr["baseRefName"]
    else:
        branch = args.branch or git("rev-parse", "--abbrev-ref", "HEAD").strip()
        base = args.base
        if args.update:
            found = gh_json("pr", "list", "--head", branch, "--state", "open", "--json", "number")
            if not found:
                sys.exit(f"{branch} 沒有 open 的 PR；第一次請用 --new-body 產生描述再 gh pr create（README 指令 8 第 3 步）")
            pr = gh_json("pr", "view", str(found[0]["number"]), "--json", "number,headRefName,baseRefName,body")
            base = pr["baseRefName"]
    git("fetch", "-q", "origin", branch, base)
    block = report(f"origin/{base}", f"origin/{branch}", repo_name(), branch)

    if args.new_body:
        print(
            f"依 [`verify_questions/README.md`](https://github.com/{repo_name()}/blob/{branch}/verify_questions/README.md) "
            "指令 7（驗證 agent）與指令 5（修復 agent）的資料品質驗證與修復。下面三節由 `verify_questions/pr_report.py` 產生，每輪 push 後更新。\n"
        )
        print(block)
        print("\n🤖 Generated with [Claude Code](https://claude.com/claude-code)")
        return
    if not args.update:
        print(block)
        return
    new = replace_block(pr["body"], block)
    if new == pr["body"]:
        print(f"PR #{pr['number']}：資料品質報告沒有變化")
        return
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(new)
    try:
        subprocess.run(["gh", "pr", "edit", str(pr["number"]), "--body-file", f.name], check=True, cwd=REPO, capture_output=True)
    finally:
        os.unlink(f.name)
    print(f"PR #{pr['number']}：已更新資料品質報告（{len(block)} 字元）")


if __name__ == "__main__":
    main()
