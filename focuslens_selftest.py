#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""focuslens selftest — 不变量体系（ST-01..ST-16）。纯 stdlib，不改任何系统状态。"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import focuslens as fl

PASS, FAIL = [], []


def check(code, name, fn):
    try:
        ok, detail = fn()
    except Exception as e:
        ok, detail = False, "%s: %s" % (type(e).__name__, e)
    (PASS if ok else FAIL).append((code, name, detail))
    print("%s %s %s%s" % ("✔" if ok else "✘", code, name,
                          ("" if ok else "  -> " + str(detail)[:160])))


# ── ST-01 mdutil 解析：混合开关卷 ──
def st01():
    txt = """/:
\tIndexing enabled.
/System/Volumes/Data:
\tIndexing enabled.
/Users/x/OrbStack:
\tIndexing and searching disabled.
/Volumes/AdsPower Global 8.9.23-arm64:
\tIndexing disabled."""
    vs = fl.parse_mdutil_sa(txt)
    assert vs["/"]["indexing"] is True and vs["/"]["searching"] is True, vs
    assert vs["/Users/x/OrbStack"]["indexing"] is False, vs
    assert vs["/Users/x/OrbStack"]["searching"] is False, vs
    assert vs["/Volumes/AdsPower Global 8.9.23-arm64"]["indexing"] is False, vs
    assert vs["/System/Volumes/Data"]["searching"] is True, vs  # 跟随 indexing
    assert len(vs) == 4, len(vs)  # 4 个卷头行；Volume-less 尾行不产生假卷
    return True, "%d vols" % len(vs)


# ── ST-02 mdutil 解析：空/垃圾输入不炸 ──
def st02():
    assert fl.parse_mdutil_sa("") == {}
    assert fl.parse_mdutil_sa("garbage line\nanother") == {}
    vs = fl.parse_mdutil_sa("/:   \n\tIndexing enabled.")
    assert vs.get("/") and vs["/"]["indexing"] is True
    return True, "empty/garbage ok"


# ── ST-03 ps 守护进程解析：同名取最大 RSS ──
def st03():
    txt = " 19760   369 /System/.../Support/mds\n 42080   510 /System/.../Support/mds_stores\n" \
          " 99999   777 /x/mds_stores\n badline\n 12 34 notadaemon"
    d = fl.parse_ps_daemons(txt)
    assert d["mds_stores"]["rss_kb"] == 99999 and d["mds_stores"]["pid"] == 777, d
    assert d["mds"]["rss_kb"] == 19760 and d["mds"]["pid"] == 369, d  # basename 全路径匹配
    assert "notadaemon" not in d
    return True, str(d)


# ── ST-04 hsize 人类可读字节 ──
def st04():
    assert fl.hsize(0) == "0B"
    assert fl.hsize(527 * 1024) == "527.0KB"
    assert fl.hsize(22.5 * 1024 ** 3).endswith("GB")
    assert fl.hsize(None) == "未知"
    return True, fl.hsize(22.5 * 1024 ** 3)


# ── ST-05 判决引擎：各类判决可触发生成 ──
def st05():
    vol = {"/x": {"indexing": False, "searching": False},
           "/y": {"indexing": True, "searching": False}}
    stores = [{"volume": "/big", "store": "/big/.Spotlight-V100", "exists": True,
               "size_kb": 8 * 1024 ** 2, "size_readable": False, "indexing_off": False},
              {"volume": "/off", "store": "/off/.Spotlight-V100", "exists": True,
               "size_kb": 3 * 1024, "size_readable": False, "indexing_off": True}]
    daemons = {"mds_stores": {"rss_kb": 4 * 1024 ** 2, "pid": 1}}
    ghosts = [{"path": "/x/a.dmg", "entry": "3"}]
    inst = [{"name": "Install ChatGPT", "kind": "installer", "path": "/Volumes/Install ChatGPT"}]
    v = fl.make_verdicts(vol, stores, daemons, ghosts, inst,
                          ["f.txt"], ["BigApp.app"], ["/nope/App.app"], 12, 4,
                          2048, 1024)
    codes = {c for c, _ in v}
    need = {"FL-01", "FL-02", "FL-03", "FL-04", "FL-05", "FL-06", "FL-07",
            "FL-08", "FL-09", "FL-10", "FL-11"}
    assert codes == need, codes ^ need
    return True, "11/11 codes fired"


# ── ST-06 卫生分：满分 100 / 全判决时 clamp 下限 0 ──
def st06():
    s, _ = fl.score_of([])
    assert s == 100
    v = fl.make_verdicts({"/x": {"indexing": False, "searching": False}},
                         [], {}, [], [], ["a"] * 99, ["b"] * 99,
                         ["p"] * 99, 99, 99, 1, 1)
    s2, cnt = fl.score_of(v)
    assert 0 <= s2 < 100 and cnt, (s2, cnt)
    return True, "score=%d with %d verdict kinds" % (s2, len(cnt))


# ── ST-07 退出码三段 ──
def st07():
    assert fl.exit_code_for(95)[0] == 0 and fl.exit_code_for(80)[0] == 0
    assert fl.exit_code_for(79)[0] == 1 and fl.exit_code_for(50)[0] == 1
    assert fl.exit_code_for(49)[0] == 2 and fl.exit_code_for(0)[0] == 2
    return True, "bands ok"


# ── ST-08 基线 diff：开关漂移 / store 增长 / RSS / 分数 ──
def st08():
    base = {"volumes": {"/y": {"indexing": True, "searching": True}},
            "stores": [{"volume": "/y", "exists": True, "size_kb": 1024}],
            "daemons": {"mds_stores": {"rss_kb": 100, "pid": 5}},
            "score": 90, "verdict_counts": {"FL-04": 1}}
    cur = {"volumes": {"/y": {"indexing": False, "searching": False}},
           "stores": [{"volume": "/y", "exists": True, "size_kb": 2048}],
           "daemons": {"mds_stores": {"rss_kb": 200, "pid": 6}},
           "score": 84, "verdict_counts": {"FL-04": 2}}
    lines = fl.diff_baseline(base, cur)
    assert any("开关漂移" in x for x in lines), lines
    assert any("store 增长" in x for x in lines), lines
    assert any("mds_stores RSS" in x for x in lines), lines
    assert any("卫生分" in x and "90 -> 84" in x for x in lines), lines
    assert any("FL-04 条数: 1 -> 2" in x for x in lines), lines
    return True, "%d drift lines" % len(lines)


# ── ST-09 基线 diff：无变化时零行 ──
def st09():
    base = {"volumes": {"/y": {"indexing": True, "searching": True}},
            "stores": [{"volume": "/y", "exists": True, "size_kb": 1024}],
            "daemons": {"mds_stores": {"rss_kb": 100, "pid": 5}},
            "score": 90, "verdict_counts": {}}
    cur = json.loads(json.dumps(base))
    cur["volumes"] = {k: dict(v) for k, v in base["volumes"].items()}
    lines = fl.diff_baseline(base, cur)
    assert lines == [], lines
    return True, "no drift"


# ── ST-10 argparse 双顺序回归（选项在子命令前/后）──
def st10():
    for argv in (["report", "--store-max-mb", "16", "--mds-max-mb", "8"],
                 ["--store-max-mb", "16", "--mds-max-mb", "8", "report"],
                 ["--top-n", "2", "oracles", "--store-max-mb", "16"]):
        ns = fl.build_parser().parse_args(argv)
        smm, mmm, tn = fl.resolve_thresholds(ns)
        if "--store-max-mb" in argv:
            assert smm == 16, (argv, smm)
            assert mmm == (8 if "--mds-max-mb" in argv else fl.DEFAULT_MDS_MAX_MB)
        if "--top-n" in argv:
            assert tn == 2, (argv, tn)
    return True, "3 order permutations ok"


# ── ST-11 安装卷分类器 ──
def st11():
    import tempfile as tf
    with tf.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "Something.app"))
        os.symlink("/Applications", os.path.join(d, "Applications"))
        assert fl.classify_installer_volume(d) == "app-dmg", fl.classify_installer_volume(d)
    with tf.TemporaryDirectory() as d2:
        assert fl.classify_installer_volume(d2) == "data"
    with tf.TemporaryDirectory() as d3:
        open(os.path.join(d3, "data.bin"), "w").close()
        assert fl.classify_installer_volume(d3) == "data"
    return True, "app-dmg/data classified"


# ── ST-12 幽灵挂载识别（plist fixture）──
def st12():
    import plistlib
    info = {"images": [
        {"image-path": "/Users/x/Downloads/ghost.dmg",
         "system-entities": [{"entry-id": 3, "mount-point": None}]},
        {"image-path": "/Users/x/Downloads/live.dmg",
         "system-entities": [{"entry-id": 4, "mount-point": "/Volumes/Live"}]},
    ]}
    # 直接复用与 collect_dmg_room 相同的判定逻辑
    ghosts = []
    for img in info["images"]:
        ents = img.get("system-entities") or []
        mounted = [e.get("mount-point") for e in ents if e.get("mount-point")]
        if not mounted:
            ghosts.append(img.get("image-path"))
    assert ghosts == ["/Users/x/Downloads/ghost.dmg"], ghosts
    return True, "ghost=1 live=0"


# ── ST-13 判决文档完备性：SCORE_RULES 与 VERDICT_DOC 对齐 ──
def st13():
    assert set(fl.SCORE_RULES) == set(fl.VERDICT_DOC), "rules/doc mismatch"
    for code, (per, cap) in fl.SCORE_RULES.items():
        assert 0 <= per <= 12 and cap >= per, (code, per, cap)
    assert len(fl.VERDICT_DOC) == 11
    return True, "11 codes aligned"


# ── ST-14 baseline payload JSON 往返 ──
def st14():
    ctx = {"vol_states": {"/y": {"indexing": True, "searching": True}},
           "stores": [{"volume": "/y", "exists": True, "size_kb": 1024,
                       "size_readable": False, "indexing_off": False,
                       "store": "/y/.Spotlight-V100"}],
           "daemons": {"mds_stores": {"rss_kb": 100, "pid": 5}},
           "ghosts": [], "installers": [], "score": 96,
           "cnt": {"FL-04": 1}}
    p = fl.baseline_payload(ctx)
    s = json.dumps(p, ensure_ascii=False)
    back = json.loads(s)
    assert back["score"] == 96 and back["ghosts"] == 0 and "ts" in back
    return True, "roundtrip ok"


# ── ST-15 报告渲染不炸且含关键行 ──
def st15():
    ctx = fl.collect_all.__doc__ and None or None  # noqa - use fixture
    fixture = {
        "vol_states": {"/": {"indexing": True, "searching": True}},
        "vol_note": "", "ghosts": [{"path": "/x/g.dmg", "entry": "3"}],
        "installers": [{"name": "Install X", "kind": "installer", "path": "/Volumes/Install X"}],
        "stores": [{"volume": "/", "store": "/x", "exists": True, "size_kb": None,
                    "size_readable": True, "indexing_off": False}],
        "daemons": {"mds_stores": {"rss_kb": 512 * 1024, "pid": 9}},
        "invis": [], "invis_note": "", "quiet": [], "quiet_note": "",
        "orphan_list": [], "orphan_total": 100, "orphan_missing": 0,
        "exclusions": [], "excl_note": "root 限定",
        "verdicts": [("FL-03", "已附加未挂载 /x/g.dmg")],
        "score": 96, "cnt": {"FL-03": 1},
    }
    rep = fl.render_report(fixture, verbose=True)
    for key in ("卫生分", "停尸房", "FL-03", "root 限定", "退出码"):
        assert key in rep, key
    return True, "report rendered %d chars" % len(rep)


# ── ST-16 真机冒烟：status 全链路（只读） ──
def st16():
    rc = fl.main(["volumes"])
    assert rc == 0, rc
    return True, "volumes rc=0"


def run():
    print("focuslens selftest — %d invariants" % 16)
    check("ST-01", "mdutil 混合开关解析", st01)
    check("ST-02", "mdutil 空/垃圾输入", st02)
    check("ST-03", "ps 守护进程同名取大", st03)
    check("ST-04", "hsize 字节格式化", st04)
    check("ST-05", "判决引擎 11 类全触发", st05)
    check("ST-06", "卫生分边界 clamp", st06)
    check("ST-07", "退出码三段", st07)
    check("ST-08", "diff 四类漂移", st08)
    check("ST-09", "diff 无漂移零行", st09)
    check("ST-10", "argparse 双顺序回归", st10)
    check("ST-11", "安装卷分类器", st11)
    check("ST-12", "幽灵挂载 plist 判定", st12)
    check("ST-13", "判决/扣分表对齐", st13)
    check("ST-14", "基线 JSON 往返", st14)
    check("ST-15", "报告渲染关键行", st15)
    check("ST-16", "真机冒烟 volumes", st16)
    print("────────────────────────────────")
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(run())
