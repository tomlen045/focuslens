# Changelog

## 0.1.0 — 2026-12-29

首发。四层只读盘点：mdutil 开关层 / mdfind 三神谕 / .Spotlight-V100 仓房层 /
dmg 停尸房（幽灵挂载 + 安装卷）。11 类判决（FL-01..FL-11）+ 卫生分 + 退出码
即结论 + 基线 diff（人类可读字节）。

自测 16/16 全绿（含 argparse 阈值选项双顺序回归、mdutil「Indexing and
searching disabled」组合行解析、判决引擎 11 类全触发、基线 diff 无漂移零行）。

真机首跑即修掉一个假阳性：神谕二最初用 kMDItemDisplayName（展示名，无
.app 后缀）查询，把所有 App 判成「安静区」——改 kMDItemFSName 精确匹配
文件系统名后归零。狗粮是甜的。
