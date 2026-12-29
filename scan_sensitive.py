#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""focuslens 交付前敏感扫描(自检四件套之三)。
扫描对象: README/CHANGELOG/shots 图内文字来源。
规则: 公司网段 172.16/172.18、10.92 门牌、公司专名、token 形态、网桥 ID。
git SHA 锚/jsDelivr URL 是公开信息——先剥 URL 再扫 32hex。"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATHS = sys.argv[1:] or [
    os.path.join(HERE, "README.md"),
    os.path.join(HERE, "CHANGELOG.md"),
]
PATTERNS = [
    (r"172\.16[.\d\s]*", "公司网段 172.16.x.x"),
    (r"172\.18[.\d\s]*", "公司网段 172.18.x.x"),
    (r"10\.92[.\d\s]*", "门牌 10.92"),
    (r"Aixdr#2026|Appmobsf#2026", "密码串"),
    (r"ghp_[A-Za-z0-9]{20,}", "GitHub token"),
    (r"[0-9a-f]{32}", "32hex token 形态"),
    (r"br-[0-9a-f]{12}", "docker 网桥 ID"),
    (r"192\.168\.(?!0\.1\b)\d+\.\d+", "私网地址(非网关示例)"),
    (r"广汽|五羊|本田", "公司专名"),
    (r"考核指标", "内部考核资料名"),
    (r"鎺|鍙|缂栫|涓€", "GBK 乱码残留"),
    (r"/Users/len", "真实用户名路径"),
]

issues = []
for p in PATHS:
    try:
        text = open(p, encoding="utf-8").read()
    except OSError as e:
        issues.append((p, "READ-FAIL", str(e)))
        continue
    text2 = re.sub(r"https?://\S+", "", text)
    for pat, label in PATTERNS:
        for m in re.finditer(pat, text2):
            s = max(0, m.start() - 25)
            ctx = text2[s:m.end() + 25].replace("\n", " ")
            issues.append((os.path.basename(p), label, ctx))

print("SCANNED:", len(PATHS), "files")
if issues:
    for f, label, ctx in issues:
        print("HIT [%s] %s ...%s..." % (label, f, ctx))
print("TOTAL ISSUES:", len(issues))
sys.exit(1 if issues else 0)
