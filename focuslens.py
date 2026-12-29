#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
focuslens 0.1.0 — 聚焦索引考古镜（Spotlight Index Archaeology Lens）

一次只读盘点 macOS Spotlight 的四层账本：
  1. 开关层   mdutil -sa 逐卷索引/搜索开关（含 OrbStack 式整域拉黑）
  2. 账本层   mdfind 可见性三神谕：近修改文件隐身 / 大户 App 安静区 / 孤儿路径
  3. 仓房层   .Spotlight-V100 存储逐卷大小 + 超限告警 + 关索引后残留
  4. 停尸房   幽灵挂载（已附加未挂载的 dmg 残骸）+ 永不退场安装卷
另盘 mds / mds_stores / corespotlightd 守护进程内存。

设计约束：
  - 纯 stdlib、零依赖、只读（不调 mdutil -d / mdimport -r / hdiutil detach）
  - 需要 root 才能读的账本（VolumeConfiguration.plist / store 实测大小）诚实降级标注
  - 退出码即结论: 0=卫生>=80, 1=观察(50-79), 2=脏(<50)
  - 阈值类参数可手动兜底（--store-max-mb / --mds-max-mb），选项放子命令前后都生效
"""
import argparse
import json
import os
import plistlib
import re
import subprocess
import sys
import time

VERSION = "0.1.0"
DEFAULT_STORE_MAX_MB = 2048   # .Spotlight-V100 单卷超限线
DEFAULT_MDS_MAX_MB = 1024     # mds_stores 内存压力线
APP_KIND_QUERY = "kMDItemContentTypeTree == 'com.apple.application'"
VERDICT_DOC = {
    "FL-01": ("索引关闭卷", "P2", "整卷不被索引：删过文件、重命名过，搜索都当没发生"),
    "FL-02": ("搜索关闭卷", "P1", "文件在盘上但 Spotlight 拒搜：只能手动翻目录"),
    "FL-03": ("幽灵挂载（已附加未挂载 dmg）", "P1", "dmg 附加未卸干净，占设备号还留内核引用"),
    "FL-04": ("永不退场安装卷", "P3", "安装 dmg 挂载后从未 eject：卷一直躺在 /Volumes"),
    "FL-05": ("存储超限", "P2", "单卷 .Spotlight-V100 超过阈值线"),
    "FL-06": ("近修改文件隐身", "P2", "刚动过的文件 mdfind 搜不到：索引落后于现实"),
    "FL-07": ("大户 App 安静区", "P3", "应用目录前排 App，Spotlight 搜不到：索引有洞"),
    "FL-08": ("孤儿应用路径", "P3", "索引说它存在，盘上已没有：账本翻旧账"),
    "FL-09": ("索引守护进程内存压力", "P2", "mds_stores RSS 超阈值线"),
    "FL-10": ("逐卷开关不一致", "P3", "有的卷开有的卷关：策略漂移无人认领"),
    "FL-11": ("关索引后存储残留", "P3", "索引关了，.Spotlight-V100 还押着旧账占空间"),
}
SCORE_RULES = {  # 判决 -> (单条扣分, 上限扣分)
    "FL-01": (2, 10), "FL-02": (6, 18), "FL-03": (4, 12), "FL-04": (3, 9),
    "FL-05": (8, 8), "FL-06": (2, 8), "FL-07": (3, 9), "FL-08": (2, 6),
    "FL-09": (5, 5), "FL-10": (5, 5), "FL-11": (4, 8),
}


# ────────────────────────── 基础设施 ──────────────────────────
def run_cmd(argv, timeout=20):
    """子进程封装：返回 (rc, stdout)；找不到命令/超时返回 (None, '')。"""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "")
    except (FileNotFoundError, subprocess.TimeoutExpired, PermissionError):
        return None, ""


def hsize(n):
    if n is None:
        return "未知"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return "%.1f%s" % (n, unit) if unit != "B" else "%dB" % n
        n /= 1024.0
    return "%.1fTB" % n


def line(char="─", n=64):
    return char * n


# ────────────────────────── 第 1 层：mdutil 开关解析 ──────────────────────────
MDUTIL_VOL_RE = re.compile(r"^(/.+):$")
MDUTIL_IDX_RE = re.compile(r"(?<!and\s)Indexing\s+(enabled|disabled)")
MDUTIL_COMBINED_RE = re.compile(r"Indexing\s+and\s+searching\s+(enabled|disabled)")
MDUTIL_SEARCH_RE = re.compile(r"(?<!and )Searching\s+(enabled|disabled)")


def parse_mdutil_sa(text):
    """mdutil -sa 输出 -> {volume: {"indexing": bool|None, "searching": bool|None}}
    规则：卷头行 = 行首 '/' 结尾 ':'；缩进行里找 Indexing/Searching 状态。
    'Indexing and searching disabled' 同时关闭两开关。
    """
    vols, cur = {}, None
    for raw in text.splitlines():
        if not raw.strip():
            continue
        m = MDUTIL_VOL_RE.match(raw.strip()) if raw.startswith("/") else None
        if raw.startswith("/") and raw.rstrip().endswith(":"):
            cur = raw.rstrip()[:-1]
            vols[cur] = {"indexing": None, "searching": None}
            continue
        if cur is None:
            continue
        im = MDUTIL_COMBINED_RE.search(raw)
        if im:
            vols[cur]["indexing"] = (im.group(1) == "enabled")
            vols[cur]["searching"] = (im.group(1) == "enabled")
        else:
            im2 = MDUTIL_IDX_RE.search(raw)
            sm = MDUTIL_SEARCH_RE.search(raw)
            if im2:
                vols[cur]["indexing"] = (im2.group(1) == "enabled")
            if sm:
                vols[cur]["searching"] = (sm.group(1) == "enabled")
    # searching 未显式出现时跟随 indexing（mdutil 惯例）
    for v in vols.values():
        if v["searching"] is None:
            v["searching"] = v["indexing"]
        if v["indexing"] is None:
            v["indexing"] = None
    return vols


def collect_volume_states():
    rc, out = run_cmd(["mdutil", "-sa"])
    if rc is None:
        return {}, "mdutil 不可用（非 macOS？）"
    if rc != 0 and not out.strip():
        return {}, "mdutil -sa 失败 rc=%s" % rc
    return parse_mdutil_sa(out), ""


# ────────────────────────── 第 4 层：dmg 停尸房 ──────────────────────────
SKIP_VOL_PAT = re.compile(r"(Macintosh|Preboot|Recovery|VM |Backup|Time Machine)", re.I)


def classify_installer_volume(root):
    """卷根像个安装盘吗？(a)名字 Install 前缀 (b)根目录一个 .app + Applications 链接。
    返回 'installer' / 'app-dmg' / 'data' / 'unknown'（读不了）。"""
    base = os.path.basename(root.rstrip("/"))
    if base.lower().startswith("install"):
        return "installer"
    try:
        entries = list(os.scandir(root))
    except OSError:
        return "unknown"
    apps = [e for e in entries if e.name.endswith(".app") and e.is_dir()]
    links = [e for e in entries if e.name == "Applications" and e.is_symlink()]
    if apps and links:
        return "app-dmg"
    if apps and not any(not e.name.endswith((".app", ".DS_Store")) or e.is_dir()
                        for e in entries if e.name not in
                        [a.name for a in apps] + ["Applications", ".DS_Store"]):
        return "app-dmg"
    return "data"


def collect_dmg_room():
    """返回 (ghosts, installer_vols)
    ghosts: hdiutil info -plist 里「已附加但实体无挂载点」的镜像
    installer_vols: /Volumes/* 里 classify 命中 installer/app-dmg 的卷
    """
    ghosts, installers = [], []
    rc, out = run_cmd(["hdiutil", "info", "-plist"], timeout=30)
    if rc == 0 and out.strip():
        try:
            data = plistlib.loads(out.encode("utf-8") if isinstance(out, str) else out)
            for img in data.get("images", []):
                ents = img.get("system-entities") or []
                mounted = [e.get("mount-point") for e in ents if e.get("mount-point")]
                if not mounted:
                    ghosts.append({
                        "path": img.get("image-path") or "?",
                        "entry": ",".join(str(e.get("entry-id")) for e in ents) or "-",
                    })
        except Exception:
            pass
    try:
        for e in os.scandir("/Volumes"):
            if SKIP_VOL_PAT.search(e.name):
                continue
            kind = classify_installer_volume(e.path)
            if kind in ("installer", "app-dmg"):
                installers.append({"name": e.name, "kind": kind, "path": e.path})
    except OSError:
        pass
    return ghosts, installers


# ────────────────────────── 第 3 层：store 仓房 ──────────────────────────
def du_size_mb(path):
    """du -sk 实测；权限不足返回 None（诚实降级）。"""
    rc, out = run_cmd(["du", "-sk", path], timeout=60)
    if rc == 0 and out.strip():
        try:
            return int(out.split()[0])
        except (ValueError, IndexError):
            return None
    return None


def collect_stores(volume_states, store_max_mb):
    """逐卷找 .Spotlight-V100：Data 卷 + 每个 /Volumes/* 挂载点。"""
    roots = ["/System/Volumes/Data"]
    try:
        roots += [e.path for e in os.scandir("/Volumes") if e.is_dir()]
    except OSError:
        pass
    stores = []
    for root in roots:
        sp = os.path.join(root, ".Spotlight-V100")
        exists = os.path.isdir(sp) or os.path.islink(sp)
        size_kb = du_size_mb(sp) if exists else None
        vol_state = volume_states.get(root)
        if vol_state is None and root != "/System/Volumes/Data":
            # mdutil 输出可能带尾部斜杠差异，宽松再配一次
            for k in volume_states:
                if os.path.normpath(k) == os.path.normpath(root):
                    vol_state = volume_states[k]
                    break
        idx_off = bool(vol_state and vol_state.get("indexing") is False)
        stores.append({
            "volume": root, "store": sp, "exists": exists,
            "size_kb": size_kb, "size_readable": size_kb is None and exists,
            "indexing_off": idx_off,
        })
    return stores


# ────────────────────────── 守护进程内存 ──────────────────────────
DAEMON_NAMES = ("mds_stores", "mds", "corespotlightd")


def parse_ps_daemons(text):
    """ps -axo rss=,pid=,comm= -> {name: {"rss_kb": int, "pid": int}}（同名取最大 RSS）"""
    out = {}
    for raw in text.splitlines():
        parts = raw.strip().split(None, 2)
        if len(parts) != 3:
            continue
        try:
            rss_kb, pid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        base = os.path.basename(parts[2].strip())
        if base in DAEMON_NAMES:
            cur = out.get(base)
            if cur is None or rss_kb > cur["rss_kb"]:
                out[base] = {"rss_kb": rss_kb, "pid": pid}
    return out


def collect_daemons():
    rc, out = run_cmd(["ps", "-axo", "rss=,pid=,comm="])
    if rc is None:
        return {}
    return parse_ps_daemons(out)


# ────────────────────────── 第 2 层：mdfind 三神谕 ──────────────────────────
def recent_files_invisible(home=None, top_n=4):
    """神谕一：~/Downloads 最近修改的文本/普通文件，mdfind -name 还认得它吗。"""
    home = home or os.path.expanduser("~")
    scan_dir = os.path.join(home, "Downloads")
    cand = []
    try:
        with os.scandir(scan_dir) as it:
            for e in it:
                if e.is_file() and not e.name.startswith("."):
                    try:
                        cand.append((e.stat().st_mtime, e.name, e.path))
                    except OSError:
                        continue
    except OSError:
        return [], "扫不了 %s" % scan_dir
    cand.sort(reverse=True)
    missed, checked = [], []
    for _, name, path in cand[:top_n]:
        rc, out = run_cmd(["mdfind", "-name", name], timeout=15)
        if rc is None:
            return [], "mdfind 不可用"
        hit = name in out and any(
            line.strip() == path for line in out.splitlines() if line.strip())
        checked.append(name)
        if not hit:
            missed.append(name)
    return missed, ""


def top_apps_quiet(top_n=4):
    """神谕二：/Applications 前排大户 App，mdfind kMDItemDisplayName 认得吗。"""
    apps = []
    try:
        with os.scandir("/Applications") as it:
            for e in it:
                if e.name.endswith(".app") and e.is_dir():
                    try:
                        st = e.stat()
                        size = st.st_size if st.st_size else 0
                        apps.append((size, e.name, e.path))
                    except OSError:
                        continue
    except OSError:
        return [], "扫不了 /Applications"
    apps.sort(reverse=True)
    quiet, checked = [], []
    for _, name, path in apps[:top_n]:
        # kMDItemFSName = 文件系统名(带 .app)——kMDItemDisplayName 是展示名(bilibili)，
        # 用展示名查询会把所有 .app 后缀 App 全判成「安静区」假阳性
        q = "kMDItemFSName == '%s'" % name.replace("'", "")
        rc, out = run_cmd(["mdfind", q, "-0"], timeout=15)
        if rc is None:
            return [], "mdfind 不可用"
        paths = [p for p in out.split("\0") if p.strip()] if rc == 0 else []
        if not any(p.strip() == path for p in paths):
            quiet.append(name)
        checked.append(name)
    return quiet, ""


def orphan_apps(cap=4000):
    """神谕三：索引里的 Application 路径，盘上还在吗。返回 (orphans[:10], total, missing_n)"""
    rc, out = run_cmd(["mdfind", APP_KIND_QUERY], timeout=60)
    if rc is None or rc != 0:
        return [], 0, 0
    paths = [p.strip() for p in out.splitlines() if p.strip()][:cap]
    missing = [p for p in paths if not os.path.exists(p)]
    return missing[:10], len(paths), len(missing)


# ────────────────────────── 隐私排除账本（root 限定） ──────────────────────────
def read_exclusions():
    p = "/System/Volumes/Data/.Spotlight-V100/VolumeConfiguration.plist"
    try:
        with open(p, "rb") as f:
            data = plistlib.load(f)
        return data.get("Exclusions") or [], ""
    except PermissionError:
        return [], "root 限定（sudo 重跑可读）"
    except FileNotFoundError:
        return [], "账本文件不存在（索引从未初始化？）"
    except Exception as e:
        return [], "读取失败 %s" % type(e).__name__


# ────────────────────────── 判决引擎 ──────────────────────────
def make_verdicts(vol_states, stores, daemons, ghosts, installers,
                  invis, quiet, orphan_list, orphan_total, orphan_missing,
                  store_max_mb, mds_max_mb):
    v = []  # [(code, detail-str)]

    off_idx = [k for k, s in vol_states.items() if s.get("indexing") is False]
    off_search = [k for k, s in vol_states.items()
                  if s.get("indexing") and s.get("searching") is False]
    for k in off_idx:
        v.append(("FL-01", "索引关闭 %s" % k))
    for k in off_search:
        v.append(("FL-02", "搜索关闭 %s" % k))
    for g in ghosts:
        v.append(("FL-03", "已附加未挂载 %s" % g["path"]))
    for iv in installers:
        v.append(("FL-04", "%s 卷 %s 挂着没退" % (iv["kind"], iv["name"])))
    for st in stores:
        if st["exists"] and st["size_kb"] is not None:
            mb = st["size_kb"]
            if mb >= store_max_mb * 1024:
                v.append(("FL-05", "store %s = %s (阈值 %dMB)"
                          % (st["volume"], hsize(mb * 1024), store_max_mb)))
        if st["exists"] and st["indexing_off"] and st["size_kb"]:
            v.append(("FL-11", "索引已关但 store 残留 %s (%s)"
                      % (st["volume"], hsize(st["size_kb"] * 1024))))
    for name in invis:
        v.append(("FL-06", "近修改文件隐身 %s" % name))
    for name in quiet:
        v.append(("FL-07", "大户 App 安静区 %s" % name))
    if orphan_missing:
        v.append(("FL-08", "孤儿路径 %d/%d（示例 %s）"
                  % (orphan_missing, orphan_total,
                     orphan_list[0] if orphan_list else "?")))
    mds = daemons.get("mds_stores")
    if mds and mds["rss_kb"] >= mds_max_mb * 1024:
        v.append(("FL-09", "mds_stores RSS %s (pid %d, 阈值 %dMB)"
                  % (hsize(mds["rss_kb"] * 1024), mds["pid"], mds_max_mb)))
    n_on = sum(1 for s in vol_states.values() if s.get("indexing"))
    n_off = sum(1 for s in vol_states.values() if s.get("indexing") is False)
    if n_on and n_off:
        v.append(("FL-10", "索引开 %d 卷 / 关 %d 卷：策略漂移" % (n_on, n_off)))
    return v


def score_of(verdicts):
    """卫生分 = 100 - Σ min(条数×单条扣分, 上限)。clamp [0,100]。"""
    cnt = {}
    for code, _ in verdicts:
        cnt[code] = cnt.get(code, 0) + 1
    score = 100
    for code, n in cnt.items():
        per, cap = SCORE_RULES.get(code, (0, 0))
        score -= min(n * per, cap)
    return max(0, min(100, score)), cnt


EXIT_BANDS = ((80, 0, "尚可"), (50, 1, "观察"), (-1, 2, "脏"))


def exit_code_for(score):
    for floor, code, label in EXIT_BANDS:
        if score >= floor:
            return code, label
    return 2, "脏"


# ────────────────────────── 基线 ──────────────────────────
def baseline_payload(ctx):
    return {
        "version": VERSION,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "volumes": {k: dict(v) for k, v in ctx["vol_states"].items()},
        "stores": [{"volume": s["volume"], "exists": s["exists"],
                    "size_kb": s["size_kb"]} for s in ctx["stores"]],
        "daemons": {k: dict(v) for k, v in ctx["daemons"].items()},
        "ghosts": len(ctx["ghosts"]),
        "installers": len(ctx["installers"]),
        "score": ctx["score"],
        "verdict_counts": ctx["cnt"],
    }


def diff_baseline(base, cur):
    lines = []
    bvol, cvol = base.get("volumes", {}), cur["volumes"]
    for k in sorted(set(cvol) | set(bvol)):
        b, c = bvol.get(k, {}).get("indexing"), cvol.get(k, {}).get("indexing")
        if b != c:
            lines.append("开关漂移 %s: %s -> %s" % (k, _fmt_bool(b), _fmt_bool(c)))
    bstore = {s["volume"]: s.get("size_kb") for s in base.get("stores", [])}
    for s in cur["stores"]:
        b = bstore.get(s["volume"])
        c = s.get("size_kb")
        if b is not None and c is not None and c > b:
            lines.append("store 增长 %s: %s -> %s (+%s)" % (
                s["volume"], hsize(b * 1024), hsize(c * 1024),
                hsize((c - b) * 1024)))
    bd = base.get("daemons", {}).get("mds_stores", {}).get("rss_kb")
    cd = cur["daemons"].get("mds_stores", {}).get("rss_kb")
    if bd is not None and cd is not None and cd != bd:  # 无变化不出行 (ST-09)
        lines.append("mds_stores RSS: %s -> %s (%+d KB, pid %d -> %d)" % (
            hsize(bd * 1024), hsize(cd * 1024), cd - bd,
            base.get("daemons", {}).get("mds_stores", {}).get("pid", -1),
            cur["daemons"].get("mds_stores", {}).get("pid", -1)))
    bsc, csc = base.get("score"), cur["score"]
    if bsc is not None and bsc != csc:
        lines.append("卫生分: %s -> %s (%+d)" % (bsc, csc, csc - bsc))
    for code in sorted(set(base.get("verdict_counts", {})) |
                       set(cur["verdict_counts"])):
        b = base.get("verdict_counts", {}).get(code, 0)
        c = cur["verdict_counts"].get(code, 0)
        if b != c:
            lines.append("%s 条数: %d -> %d" % (code, b, c))
    return lines


def _fmt_bool(b):
    return {True: "开", False: "关", None: "?"}.get(b, "?")


# ────────────────────────── 报告渲染 ──────────────────────────
def render_report(ctx, verbose=False):
    o = []
    o.append("focuslens %s · 聚焦索引考古镜" % VERSION)
    o.append(line())
    o.append("[开关层]   mdutil 逐卷: 开 %d / 关 %d / 未知 %d" % (
        sum(1 for s in ctx["vol_states"].values() if s.get("indexing")),
        sum(1 for s in ctx["vol_states"].values() if s.get("indexing") is False),
        sum(1 for s in ctx["vol_states"].values() if s.get("indexing") is None)))
    for k in sorted(ctx["vol_states"]):
        s = ctx["vol_states"][k]
        o.append("  %-42s 索引:%s 搜索:%s" % (
            k[:42], _fmt_bool(s.get("indexing")), _fmt_bool(s.get("searching"))))
    o.append("[仓房层]   .Spotlight-V100 逐卷:")
    tot_kb = 0
    for st in ctx["stores"]:
        if not st["exists"]:
            continue
        kb = st["size_kb"]
        tot_kb += kb or 0
        note = "root 实测需 sudo" if st["size_readable"] else hsize((kb or 0) * 1024)
        o.append("  %-42s %s%s" % (st["volume"][:42], note,
                                   "  [索引已关·残留]" if st["indexing_off"] else ""))
    o.append("  合计可测: %s" % hsize(tot_kb * 1024))
    o.append("[守护进程] " + "  ".join(
        "%s %s (pid %d)" % (k, hsize(v["rss_kb"] * 1024), v["pid"])
        for k, v in sorted(ctx["daemons"].items())) or "[守护进程] 无")
    o.append("[停尸房]   幽灵挂载 %d 个 · 安装卷 %d 个:" % (
        len(ctx["ghosts"]), len(ctx["installers"])))
    for g in ctx["ghosts"]:
        o.append("  幽灵: %s" % os.path.basename(g["path"]))
    for iv in ctx["installers"]:
        o.append("  安装卷: %-32s (%s)" % (iv["name"][:32], iv["kind"]))
    o.append("[神谕]     隐身文件 %d · 安静区 App %d · 孤儿路径 %d/%d" % (
        len(ctx["invis"]), len(ctx["quiet"]), ctx["orphan_missing"],
        ctx["orphan_total"]))
    o.append(line())
    if ctx["verdicts"]:
        for code, detail in ctx["verdicts"]:
            name, sev, _doc = VERDICT_DOC[code]
            o.append("%s [%s] %s — %s" % (code, sev, name, detail))
    else:
        o.append("无判决：这台机器的聚焦账本干净。")
    o.append(line())
    score_ded = "；".join("%d×%s" % (n, c) for c, n in
                          sorted(ctx["cnt"].items(), key=lambda kv: -kv[1]))
    o.append("卫生分: %d/100  (扣分 %s)" % (ctx["score"], score_ded or "0"))
    o.append("隐私排除账本: %s" % (("%d 条" % len(ctx["exclusions"]))
                                   if ctx["exclusions"] else ctx["excl_note"]))
    if verbose:
        for code, _n in sorted(ctx["cnt"].items()):
            name, sev, doc = VERDICT_DOC[code]
            o.append("  %s [%s] %s: %s" % (code, sev, name, doc))
    code, label = exit_code_for(ctx["score"])
    o.append("退出码 %d (%s)" % (code, label))
    return "\n".join(o)


# ────────────────────────── 收集入口 ──────────────────────────
def collect_all(store_max_mb, mds_max_mb, top_n=4, deep_oracle=True):
    vol_states, note = collect_volume_states()
    ghosts, installers = collect_dmg_room()
    stores = collect_stores(vol_states, store_max_mb)
    daemons = collect_daemons()
    invis, invis_note = recent_files_invisible(top_n=top_n) if deep_oracle else ([], "")
    quiet, quiet_note = top_apps_quiet(top_n=top_n) if deep_oracle else ([], "")
    orphan_list, orphan_total, orphan_missing = orphan_apps() if deep_oracle else ([], 0, 0)
    exclusions, excl_note = read_exclusions()
    verdicts = make_verdicts(vol_states, stores, daemons, ghosts, installers,
                             invis, quiet, orphan_list, orphan_total, orphan_missing,
                             store_max_mb, mds_max_mb)
    score, cnt = score_of(verdicts)
    return {
        "vol_states": vol_states, "vol_note": note,
        "ghosts": ghosts, "installers": installers,
        "stores": stores, "daemons": daemons,
        "invis": invis, "invis_note": invis_note,
        "quiet": quiet, "quiet_note": quiet_note,
        "orphan_list": orphan_list, "orphan_total": orphan_total,
        "orphan_missing": orphan_missing,
        "exclusions": exclusions, "excl_note": excl_note,
        "verdicts": verdicts, "score": score, "cnt": cnt,
    }


# ────────────────────────── CLI ──────────────────────────
def add_threshold_args(p):
    p.add_argument("--store-max-mb", type=int, default=argparse.SUPPRESS,
                   help="store 超限线 MB（默认 %d）" % DEFAULT_STORE_MAX_MB)
    p.add_argument("--mds-max-mb", type=int, default=argparse.SUPPRESS,
                   help="mds_stores 内存压力线 MB（默认 %d）" % DEFAULT_MDS_MAX_MB)
    p.add_argument("--top-n", type=int, default=argparse.SUPPRESS,
                   help="神谕抽查条数（默认 4）")


def resolve_thresholds(args):
    smm = getattr(args, "store_max_mb", None)
    mmm = getattr(args, "mds_max_mb", None)
    tn = getattr(args, "top_n", None)
    return (smm if smm is not None else DEFAULT_STORE_MAX_MB,
            mmm if mmm is not None else DEFAULT_MDS_MAX_MB,
            tn if tn is not None else 4)


def build_parser():
    ap = argparse.ArgumentParser(
        prog="focuslens", description="聚焦索引考古镜：Spotlight 四层只读盘点")
    ap.add_argument("--version", action="version", version="focuslens " + VERSION)
    add_threshold_args(ap)  # 主 parser 也挂阈值: 选项在子命令前也生效 (battlens 教训)
    sub = ap.add_subparsers(dest="cmd")

    for name, help_ in (("status", "概览+卫生分"),
                        ("report", "全部判决+明细")):
        p = sub.add_parser(name, help=help_)
        add_threshold_args(p)
    sub.choices["report"].add_argument("-v", "--verbose", action="store_true")
    sub.add_parser("volumes", help="逐卷索引/搜索开关").add_argument("--json", action="store_true")
    p = sub.add_parser("stores", help="store 仓房盘点"); add_threshold_args(p)
    p = sub.add_parser("ghosts", help="幽灵挂载+安装卷停尸房")
    p = sub.add_parser("oracles", help="mdfind 三神谕"); add_threshold_args(p)
    p = sub.add_parser("baseline", help="保存基线 JSON"); p.add_argument("path")
    p = sub.add_parser("diff", help="对比基线"); p.add_argument("path"); add_threshold_args(p)
    sub.add_parser("selftest", help="不变量自测")
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.cmd is None:
        ap.print_help()
        return 0
    if args.cmd == "selftest":
        import focuslens_selftest
        return focuslens_selftest.run()
    smm, mmm, tn = resolve_thresholds(args)
    if args.cmd == "volumes":
        vs, note = collect_volume_states()
        if note:
            print("!! " + note)
        if getattr(args, "json", False):
            print(json.dumps(vs, ensure_ascii=False, indent=1))
            return 0
        for k in sorted(vs):
            s = vs[k]
            print("%-46s 索引:%s 搜索:%s" % (k, _fmt_bool(s.get("indexing")),
                                             _fmt_bool(s.get("searching"))))
        return 0
    if args.cmd == "ghosts":
        g, iv = collect_dmg_room()
        print("幽灵挂载 %d:" % len(g))
        for x in g:
            print("  %s (entry %s)" % (x["path"], x["entry"]))
        print("安装卷 %d:" % len(iv))
        for x in iv:
            print("  %-36s %s" % (x["name"], x["kind"]))
        return 0
    if args.cmd == "oracles":
        invis, n1 = recent_files_invisible(top_n=tn)
        quiet, n2 = top_apps_quiet(top_n=tn)
        ol, ot, om = orphan_apps()
        if n1:
            print("!! " + n1)
        if n2:
            print("!! " + n2)
        print("神谕一 近修改隐身: %s" % (invis or "无"))
        print("神谕二 大户安静区: %s" % (quiet or "无"))
        print("神谕三 孤儿路径: %d/%d" % (om, ot))
        for p in ol:
            print("  missing: %s" % p)
        return 0
    if args.cmd == "stores":
        vs, _ = collect_volume_states()
        stores = collect_stores(vs, smm)
        for st in stores:
            if not st["exists"]:
                print("%-46s 无 store" % st["volume"])
            elif st["size_readable"]:
                print("%-46s 需 sudo 实测" % st["volume"])
            else:
                print("%-46s %s%s" % (st["volume"], hsize((st["size_kb"] or 0) * 1024),
                                      "  [索引已关·残留]" if st["indexing_off"] else ""))
        return 0
    if args.cmd == "baseline":
        ctx = collect_all(smm, mmm, top_n=tn)
        payload = baseline_payload(ctx)
        with open(args.path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print("基线已存 %s (卫生分 %d)" % (args.path, ctx["score"]))
        return 0
    if args.cmd == "diff":
        try:
            with open(args.path, encoding="utf-8") as f:
                base = json.load(f)
        except (OSError, ValueError) as e:
            print("!! 基线读不了: %s" % e)
            return 2
        ctx = collect_all(smm, mmm, top_n=tn)
        cur = baseline_payload(ctx)
        lines = diff_baseline(base, cur)
        print("focuslens diff vs %s" % args.path)
        print(line())
        if lines:
            for x in lines:
                print("· " + x)
        else:
            print("无漂移。")
        return 0
    # status / report
    ctx = collect_all(smm, mmm, top_n=tn)
    print(render_report(ctx, verbose=(args.cmd == "report")))
    code, _label = exit_code_for(ctx["score"])
    if ctx["vol_note"]:
        print("!! " + ctx["vol_note"])
    return code


if __name__ == "__main__":
    sys.exit(main())
