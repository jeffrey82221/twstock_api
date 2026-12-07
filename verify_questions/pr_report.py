"""產生 PR 描述裡的資料品質報告（README 指令 8 第 7 步）。

三節，用標記包起來，每輪 push 後整段重產、不要手改：
  ## 資料品質維度的變化（圖）  r1 起每輪最後一個 commit，用 quality_summary.py 的算法重算（斷言數、表覆蓋、通過率、未結負擔）
  ## 已修復的 issue            LEDGER Issues 表：head 是 closed、base 不是（或還沒有）的
  ## 未結 issue                LEDGER Issues 表：head 不是 closed 的

全部從 git 讀（`git show <ref>:<path>`），不讀工作目錄，所以驗證 agent（主目錄）與修復 agent（worktree）
在 push 之後跑出來的結果相同。

  python verify_questions/pr_report.py --pr 82 --update     # 重產並寫回 PR 描述（標記外的內容不動）
  python verify_questions/pr_report.py --pr 82              # 只印出三節
  python verify_questions/pr_report.py --branch enhance/x --new-body > body.md   # 第一次開 PR 用的描述
"""
import argparse
import glob
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile

try:
    from verify_questions import quality_summary as qs
except ImportError:  # 直接執行 python verify_questions/pr_report.py
    import quality_summary as qs

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LEDGER = "verify_questions/LEDGER.md"
ORDER = ["完整性", "一致性", "準確性", "時點正確性", "唯一性", "有效性", "合理性", "可取得性", "及時性", "精確性"]
MARK_START = "<!-- dq-report:start（verify_questions/pr_report.py 產生；每輪 push 後重產，不要手改這段） -->"
MARK_END = "<!-- dq-report:end -->"
LEGACY_HEADINGS = ("## 資料品質維度的變化", "## 已修復的 issue", "## 未結 issue")
SEVERITY_ORDER = {"S1": 1, "S2": 2, "S3": 3, "S4": 4}


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], capture_output=True, text=True, check=True).stdout


def git_show(ref, path):
    try:
        return git("show", f"{ref}:{path}")
    except subprocess.CalledProcessError:
        return None


def round_of(subject):
    m = re.search(r"第\s*(\d+)\s*輪", subject)
    return int(m.group(1)) if m else None


def rounds_from_log(entries):
    """[(sha, subject)]（舊到新）→ {輪次: 該輪最後一個 commit}。

    沒有「第 N 輪」的 commit（修復 agent、工具）算進當時的輪次；訊息裡提到較早的輪次（「補第 7 輪漏掉的」）不倒退。
    """
    rounds, current = {}, None
    for sha, subject in entries:
        r = round_of(subject)
        if r is not None and (current is None or r >= current):
            current = r
        if current is not None:
            rounds[current] = sha
    return rounds


def _section(text, title):
    m = re.search(rf"^## {title}.*$", text or "", re.M)
    return text[m.end():].split("\n## ", 1)[0] if m else ""


def _cells(line):
    return [c.strip() for c in line.split("|")]


def reference(root):
    """head 的分類，套用到每一輪，讓 r1 到最新同一口徑：

    pit         時點正確 2026-12-03 才從及時性拆出；head 標 point-in-time 的斷言，舊版的 timeliness 也算時點正確
    na          head 維度矩陣的 N/A 格（N/A 2026-11-28 才引入，之前寫 —），舊版同一格不算適用
    issue_dims  issue 的維度用 head 的寫法（I002 等原本記在及時性）
    """
    pit = set()
    for f in glob.glob(os.path.join(root, "questions", "Q*.md")):
        q = os.path.basename(f)[:4]
        for c, tag in re.findall(r"^### (C\d+) ([\w-]+)", open(f, encoding="utf-8").read(), re.M):
            if tag == "point-in-time":
                pit.add((q, c))
    ledger = open(os.path.join(root, "LEDGER.md"), encoding="utf-8").read()
    na, header = set(), None
    for line in _section(ledger, "維度矩陣").splitlines():
        if line.startswith("| pop 表"):
            header = _cells(line)
        elif header and line.startswith("| `"):
            c = _cells(line)
            na |= {(c[1], h) for i, h in enumerate(header) if h in qs.DIMS and i < len(c) and c[i] == "N/A"}
    issue_dims = {}
    for line in _section(ledger, "Issues").splitlines():
        m = re.match(r"\| \[(I\d+)\]", line)
        if m:
            issue_dims[m.group(1)] = _cells(line)[3]
    return {"pit": pit, "na": na, "issue_dims": issue_dims}


def measure(root, ref):
    """一個版本的 verify_questions/ → {維度: {assertions, passed, failed, fixed, open, burden[, cov, cov_total]}}。

    算法同 quality_summary.py（DATA_QUALITY_DIMENSIONS.md §4.1），另外容許舊版格式：不認得的標籤略過、矩陣欄位依表頭對應。
    """
    dims = {qs.FULL[d]: dict.fromkeys(("assertions", "passed", "failed", "fixed", "open", "burden"), 0) for d in qs.DIMS}
    for f in sorted(glob.glob(os.path.join(root, "questions", "Q*.md"))):
        q = os.path.basename(f)[:4]
        card = open(f, encoding="utf-8").read()
        card_tags = {}
        for c, tag in re.findall(r"^### (C\d+) ([\w-]+)", card, re.M):
            card_tags[c] = "point-in-time" if tag in ("timeliness", "freshness") and (q, c) in ref["pit"] else tag
        for tag in card_tags.values():
            if tag in qs.TAG_TO_DIM:
                dims[qs.FULL[qs.TAG_TO_DIM[tag]]]["assertions"] += 1
        for c, result in qs.latest_results(card, card_tags, root).items():
            if card_tags[c] in qs.TAG_TO_DIM:
                dims[qs.FULL[qs.TAG_TO_DIM[card_tags[c]]]]["passed" if result == "PASS" else "failed"] += 1

    path = os.path.join(root, "LEDGER.md")
    ledger = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    for line in _section(ledger, "Issues").splitlines():
        m = re.match(r"\| \[(I\d+)\]", line)
        if not m:
            continue
        c = _cells(line)
        if len(c) < 7:
            continue
        closed = c[6].startswith("closed")
        for d in qs.DIMS:
            if d in ref["issue_dims"].get(m.group(1), c[3]):
                row = dims[qs.FULL[d]]
                row["fixed" if closed else "open"] += 1
                if not closed:
                    row["burden"] += qs.SEV_BURDEN.get(c[2][:2], 0)

    header = None
    for line in _section(ledger, "維度矩陣").splitlines():
        if line.startswith("| pop 表"):
            header = _cells(line)
            for h in header:
                if h in qs.DIMS:
                    dims[qs.FULL[h]].update(cov=0, cov_total=0)
        elif header and line.startswith("| `"):
            c = _cells(line)
            for i, h in enumerate(header):
                if h not in qs.DIMS or i >= len(c) or c[i] == "N/A" or (c[1], h) in ref["na"]:
                    continue
                dims[qs.FULL[h]]["cov_total"] += 1
                if re.search(r"Q\d+-C", c[i]):
                    dims[qs.FULL[h]]["cov"] += 1
    for row in dims.values():
        if row.get("cov_total") == 0:
            del row["cov"], row["cov_total"]
    return dims


def extract(sha, dest):
    """把 sha 的 LEDGER、questions/、runs/ 解到 dest，回傳 dest 下的 verify_questions/。"""
    names = git("ls-tree", "--name-only", sha, "verify_questions/").split()
    want = [n for n in names if n.rsplit("/", 1)[-1] in ("LEDGER.md", "questions", "runs")]
    data = subprocess.run(["git", "-C", REPO, "archive", sha, *want], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="data")
    return os.path.join(dest, "verify_questions")


def collect_points(head):
    """r1 到最新一輪，每輪最後一個 commit 的維度數字 → [(輪次, sha, dims)]；缺的輪次沿用前一輪。"""
    log = [e.split("\t", 1) for e in git("log", "--reverse", "--format=%H%x09%s", head, "--", "verify_questions/").splitlines()]
    rounds = rounds_from_log(log)
    if not rounds:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        ref = reference(extract(git("rev-parse", head).strip(), os.path.join(tmp, "head")))
        cache, points, sha = {}, [], None
        for n in range(min(rounds), max(rounds) + 1):
            sha = rounds.get(n, sha)
            if sha not in cache:
                cache[sha] = measure(extract(sha, os.path.join(tmp, sha)), ref)
            points.append((n, sha, cache[sha]))
    return points


def series(points, fn):
    """[(輪次, value)]，去掉開頭沒有值的點，中間缺值沿用前一個。"""
    out, last = [], None
    for n, _, dims in points:
        try:
            value = fn(dims)
        except (KeyError, ZeroDivisionError, TypeError):
            value = None
        if value is None:
            if last is None:
                continue
            value = last
        out.append((n, value))
        last = value
    return out


def fmt(v):
    return f"{v:.1f}" if isinstance(v, float) else str(v)


BLUE, RED = "#1f6feb", "#cf222e"  # 淺色、深色模式都看得清楚（GitHub 的強調色）
BIG = (680, 250)
SMALL = (290, 180)


def chart(title, data, ymin, ymax, unit, color=BLUE, size=BIG):
    """x 軸是輪次（數值軸）：data 每一輪一個值、輪次連續，所以點會落在正確的輪次上。"""
    width, height = size
    init = {
        # mermaid 的折線固定 2px，縮小後很細：用 themeCSS 加粗到 3.5px（只套到折線，不動座標軸）
        "themeCSS": "[class^=line-plot] path{stroke-width:3.5px}",
        "themeVariables": {"xyChart": {"plotColorPalette": color}},
        "xyChart": {"width": width, "height": height, "titleFontSize": 14 if size == SMALL else 16,
                    "xAxis": {"labelFontSize": 11}, "yAxis": {"labelFontSize": 11}},
    }
    values = ", ".join(fmt(v) for _, v in data)
    return (
        f"```mermaid\n%%{{init: {json.dumps(init, ensure_ascii=False)}}}%%\nxychart-beta\n"
        f'    title "{title}"\n    x-axis "輪" {data[0][0]} --> {data[-1][0]}\n    y-axis "{unit}" {ymin} --> {ymax}\n'
        f"    line [{values}]\n```\n"
    )


def grid(charts, cols=2):
    """小圖兩張一列（HTML 表格裡的 mermaid 區塊前後要空一行才會渲染）。"""
    rows = []
    for i in range(0, len(charts), cols):
        cells = "".join(f"<td>\n\n{c}\n</td>" for c in charts[i:i + cols])
        rows.append(f"<tr>{cells}</tr>")
    return "<table>" + "".join(rows) + "</table>\n"


def ceil_to(v, step):
    return (int(v) // step + 1) * step


def total(dims, key):
    return sum(d[key] for d in dims.values() if key in d)


def pass_rate(d):
    n = d["passed"] + d["failed"]
    return round(100 * d["passed"] / n, 1)


def figures(points):
    if len(points) < 2:
        return "## 資料品質維度的變化（圖）\n\n還沒有兩輪以上的驗證，沒有可畫的變化。\n"
    first, last = points[0], points[-1]
    r0, r1 = f"r{first[0]}", f"r{last[0]}"
    out = ["## 資料品質維度的變化（圖）", ""]
    out.append(
        f"x 軸是驗證輪次（{r0}–{r1}，每輪取該輪最後一個 commit，`{last[1][:7]}` 為最新）。每一輪的數字都用 `quality_summary.py`（§4.1）的算法"
        "從當時的題卡、`runs/`、LEDGER 重算；維度分類與 N/A 格用最新版本的（時點正確性 12-03 才從及時性拆出），所以前後同一口徑。"
        "由 `verify_questions/pr_report.py` 產生。\n"
    )

    # 圖 1
    tot = series(points, lambda d: total(d, "assertions"))
    out.append("### 圖 1：斷言數\n")
    out.append(chart(f"斷言數 {tot[0][1]} → {tot[-1][1]}", tot, 0, ceil_to(max(v for _, v in tot), 100), "條"))
    per = {k: series(points, lambda d, k=k: d[k]["assertions"] or None) for k in ORDER}
    per = {k: s for k, s in per.items() if s}
    cap = ceil_to(max(v for s in per.values() for _, v in s), 10)
    growth = sorted(per.items(), key=lambda kv: kv[1][-1][1] - kv[1][0][1], reverse=True)[:3]
    out.append(
        f"> 斷言數 {tot[0][1]} → {tot[-1][1]} 條（{tot[-1][1] / tot[0][1]:.1f} 倍）；增加最多："
        + "、".join(f"{k} {s[0][1]} → {s[-1][1]}" for k, s in growth) + "。\n"
    )
    out.append(f"<details><summary>各維度斷言數（{len(per)} 張，y 軸 0–{cap}；從該維度第一條斷言那輪畫起）</summary>\n")
    out.append(grid([chart(f"{k} {s[0][1]} → {s[-1][1]}", s, 0, cap, "條", size=SMALL) for k, s in per.items()]))
    out.append("</details>\n")

    # 圖 2
    out.append("### 圖 2：表覆蓋率\n")
    allcov = series(points, lambda d: round(100 * total(d, "cov") / total(d, "cov_total")))
    out.append(chart(f"全部維度表覆蓋 {allcov[0][1]}% → {allcov[-1][1]}%", allcov, 0, 100, "%"))
    cov = {k: series(points, lambda d, k=k: round(100 * d[k]["cov"] / d[k]["cov_total"])) for k in ORDER}
    cov = {k: s for k, s in cov.items() if s}
    full = [k for k, s in cov.items() if s[-1][1] == 100]
    gains = sorted(cov.items(), key=lambda kv: kv[1][-1][1] - kv[1][0][1], reverse=True)[:3]
    note = f"> 有斷言的表 ÷ 適用的表（`N/A` 格不算），全部維度合計 {allcov[0][1]}% → {allcov[-1][1]}%。"
    note += "提高最多：" + "、".join(f"{k} {s[0][1]}% → {s[-1][1]}%" for k, s in gains) + "。"
    if full:
        note += "已滿格：" + "、".join(full) + "。"
    late = [(k, s[0][0]) for k, s in cov.items() if s[0][0] > first[0]]
    if late:
        note += "、".join(f"r{n} 起矩陣才有{k}欄" for k, n in late) + "，合計的分母從那輪變大（曲線往下一階）。"
    out.append(note + "\n")

    def cov_title(k, s):
        a = next(p[2][k] for p in points if p[0] == s[0][0])
        b = last[2][k]
        return f"{k} {a['cov']}/{a['cov_total']} → {b['cov']}/{b['cov_total']}"

    out.append(f"<details><summary>各維度表覆蓋率（{len(cov)} 張，y 軸 0–100%）</summary>\n")
    out.append(grid([chart(cov_title(k, s), s, 0, 100, "%", size=SMALL) for k, s in cov.items()]))
    out.append("</details>\n")

    # 圖 3
    out.append("### 圖 3：斷言通過率\n")
    rate = series(points, lambda d: round(100 * total(d, "passed") / (total(d, "passed") + total(d, "failed")), 1))
    ymin = max(0, int(min(v for _, v in rate) // 10 * 10))
    out.append(chart(f"通過率 {fmt(rate[0][1])}% → {fmt(rate[-1][1])}%（y 軸從 {ymin}% 起）", rate, ymin, 100, "%"))
    failing = [k for k in ORDER if any(d.get(k, {}).get("failed") for _, _, d in points)]
    end = last[2]
    always = [k for k in ORDER if end[k]["assertions"] and k not in failing]
    out.append(
        f"> 最近結果 {total(end, 'passed')} PASS、{total(end, 'failed')} FAIL。斷言 FAIL 後會開 issue → 修 → 重跑（README §7.3），"
        "通過率一直被拉回接近 100%，**只看這張不能證明品質提升**，要看圖 4。"
        + ("一直 100%：" + "、".join(always) + "（目前的斷言沒抓到問題，不代表沒有問題）。" if always else "") + "\n"
    )
    if failing:
        small = []
        for k in failing:
            s = series(points, lambda d, k=k: pass_rate(d[k]))
            lo = max(0, int(min(v for _, v in s) // 10 * 10))
            b = end[k]
            small.append(chart(f"{k} 最新 {b['passed']}/{b['passed'] + b['failed']}", s, lo, 100, "%", size=SMALL))
        out.append(f"<details><summary>出現過 FAIL 的維度（{len(failing)} 張）</summary>\n")
        out.append(grid(small))
        out.append("</details>\n")

    # 圖 4
    out.append("### 圖 4：未結 issue 負擔（品質是否真的提升，主要看這張）\n")
    burden = series(points, lambda d: total(d, "burden"))
    opened = series(points, lambda d: total(d, "open"))
    out.append(grid([
        chart(f"未結負擔 {burden[0][1]} → {burden[-1][1]}", burden, 0, max(10, ceil_to(max(v for _, v in burden), 10)), "加權分", RED, SMALL),
        chart(f"未結 issue {opened[0][1]} → {opened[-1][1]} 個", opened, 0, max(5, max(v for _, v in opened) + 2), "個", RED, SMALL),
    ]))
    peak = max(burden, key=lambda nv: nv[1])
    out.append(
        f"> 未結負擔 = 未結 issue 的嚴重度加權和（S1=8、S2=4、S3=2、S4=1，PM 指定）。{burden[0][1]} → {burden[-1][1]}，最高 {peak[1]}（r{peak[0]}）；"
        f"未結 issue {opened[0][1]} → {opened[-1][1]} 個。回升通常是新斷言找到既有缺陷，要看之後有沒有降回來。\n"
    )
    a, b = first[2], last[2]
    out.append(f"| 維度 | 未結負擔 {r0} → {r1} | issue 已修＋未結 {r0} → {r1} |")
    out.append("| --- | --- | --- |")
    for k in ORDER:
        x, y = a.get(k, {}), b.get(k, {})
        if not (y.get("fixed") or y.get("open") or x.get("fixed") or x.get("open")):
            continue
        out.append(f"| {k} | {x.get('burden', 0)} → {y.get('burden', 0)} | {x.get('fixed', 0)}＋{x.get('open', 0)} → {y.get('fixed', 0)}＋{y.get('open', 0)} |")
    out.append("")
    out.append("> **合起來看**：圖 1、2 是檢查得更多、更廣，圖 3 是已知的檢查幾乎都過，圖 4 是找到的缺陷修掉了；四張合起來才能說品質有提升。\n")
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
    points = collect_points(head)
    body = figures(points) + "\n" + issue_sections(git_show(base, LEDGER), git_show(head, LEDGER), repo, branch)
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
