# focuslens — 聚焦索引考古镜

**「我桌面上那个文件怎么搜不到？」的第一嫌疑人不是搜索框，是账本本身。**

Spotlight 的搜索结果不是「现场扫描」，是查一本叫 `.Spotlight-V100` 的索引账本。
账本记性不好时会发生三件事：刚动过的文件查不到（**账没记上**）、盘上已删的 App
还能搜出来（**翻旧账**）、整个盘干脆消失在搜索里（**账本被拉黑**）。focuslens
一次只读盘点这四层账本：

1. **开关层** `mdutil -sa` 逐卷解析——谁被索引拉黑了（OrbStack 默认拉黑自己、
   安装卷天生免检）
2. **神谕层** mdfind 三道测谎：近修改文件隐身了吗 / 应用目录前排大户搜得到吗 /
   索引里的路径有多少盘上已经不存在
3. **仓房层** 每卷 `.Spotlight-V100` 实测大小 + 索引关了还押着旧账不还的残留
4. **停尸房** hdiutil 里的**幽灵挂载**（dmg 附加了但没挂载点）+ /Volumes 里
   挂了不知多少天的**安装卷**

```console
$ python3 focuslens.py status
focuslens 0.1.0 · 聚焦索引考古镜
────────────────────────────────────────────────────────────────
[开关层]   mdutil 逐卷: 开 3 / 关 9 / 未知 0
  /                                             索引:开 搜索:开
  /Users/xxx/OrbStack                           索引:关 搜索:关
  /Volumes/Install ChatGPT                      索引:关 搜索:关
  ...（安装卷 8 个全部天生免检）
[停尸房]   幽灵挂载 0 个 · 安装卷 8 个
  安装卷: Install ChatGPT                      (installer)
  安装卷: Install ChatGPT 1                    (installer)
  安装卷: Install ChatGPT 2                    (installer)
[神谕]     隐身文件 1 · 安静区 App 0 · 孤儿路径 0/522
────────────────────────────────────────────────────────────────
FL-04 [P3] 永不退场安装卷 — installer 卷 Install ChatGPT 1 挂着没退
FL-06 [P2] 近修改文件隐身 — 近修改文件隐身 报表-20261225-终稿.zip
FL-10 [P3] 逐卷开关不一致 — 索引开 3 卷 / 关 9 卷：策略漂移
────────────────────────────────────────────────────────────────
卫生分: 74/100  (扣分 9×FL-01；8×FL-04；1×FL-06；1×FL-10)
退出码 1 (观察)
```

## 实测发现（本机 27"，真机只读盘点）

| 发现 | 数值 | 说明 |
|---|---|---|
| 安装卷挂了没退 | **8 个** | 含 Install ChatGPT 三胞胎（同名卷挂三次，macOS 自动加 1/2 后缀） |
| 整卷被拉黑 | 9 卷 | OrbStack 整域禁搜是官方行为；其余全是挂载时的安装卷 |
| 近修改文件隐身 | 1 个 | Downloads 最新文件 mdfind 当没看见——索引落后于现实 |
| 索引账本孤儿 | 0/522 | 索引里的 App 路径 522 个全部在盘上，账本没翻旧账 |
| mds_stores 内存 | ~135MB | 索引守护进程活得好好的；一分钟内 RSS 漂过 +24MB（diff 实测） |
| 卫生分 | 74/100 | 观察级——病灶全在安装卷不退场 |

## 为什么「隐身文件」值得单独立案

`mdfind -name` 查不到刚下载的文件，绝大多数情况不是 Spotlight 坏了，是：

- 文件躺在**被拉黑的卷**上（FL-01：OrbStack、安装卷天生免检）
- 索引还在**追赶**这次修改（FL-06：mds_stores 忙别的去了）
- 文件被**隐私排除列表**点名（root 才能读的 `VolumeConfiguration.plist`，
  focuslens 会标注 sudo 可读）

三种病因三种药。focuslens 给的是判决（FL-01/06/07/08 各对一种），不是「重启
Spotlight 试试」这种玄学。

## 11 类判决

- **FL-01** 索引关闭卷（P2）——删过文件、重命名过，搜索都当没发生
- **FL-02** 搜索关闭卷（P1）——文件在盘上但 Spotlight 拒搜
- **FL-03** 幽灵挂载（P1）——dmg 附加未卸干净，占设备号还留内核引用
- **FL-04** 永不退场安装卷（P3）——安装 dmg 挂载后从未 eject
- **FL-05** 存储超限（P2）——单卷 .Spotlight-V100 超过阈值线（默认 2GB）
- **FL-06** 近修改文件隐身（P2）——刚动过的文件 mdfind 搜不到
- **FL-07** 大户 App 安静区（P3）——应用目录前排 App，Spotlight 搜不到
- **FL-08** 孤儿应用路径（P3）——索引说它存在，盘上已没有
- **FL-09** 索引守护进程内存压力（P2）——mds_stores RSS 超阈值（默认 1GB）
- **FL-10** 逐卷开关不一致（P3）——策略漂移无人认领
- **FL-11** 关索引后存储残留（P3）——索引关了，旧账还押着占空间

## 用法

```console
$ python3 focuslens.py volumes            # 逐卷开关（--json 出机器可读）
$ python3 focuslens.py ghosts             # 停尸房：幽灵挂载 + 安装卷
$ python3 focuslens.py oracles            # mdfind 三神谕
$ python3 focuslens.py stores             # store 仓房盘点
$ python3 focuslens.py baseline base.json # 存基线
$ python3 focuslens.py diff base.json     # 漂移对账（人类可读字节）
$ python3 focuslens.py report -v          # 全判决 + 逐条说明
```

阈值可手动兜底，选项放在子命令前后都生效：
`--store-max-mb 2048 --mds-max-mb 1024 --top-n 4`

退出码即结论：`0` 卫生分 ≥80 尚可 / `1` 50-79 观察 / `2` <50 脏——
cron 和 CI 直接消费。

```console
$ python3 focuslens.py diff base.json
focuslens diff vs base.json
────────────────────────────────────────────────────────────────
· mds_stores RSS: 110.8MB -> 134.6MB (+23.8MB, pid 510 -> 510)
```

## 设计约束

- **纯 stdlib、零依赖**：Python 3.8+，拷走就能跑，只 macOS
- **只读**：不碰 `mdutil -d`、不碰 `mdimport -r`、不碰 `hdiutil detach`——
  只出判决和修复命令，动不动手由你
- **诚实降级**：root 才能读的隐私排除账本、权限不足的 store 实测，
  都明确标注而不是装作不存在
- **16 条不变量自测**：`python3 focuslens.py selftest`，含 mdutil 混合行
  解析、argparse 双顺序回归（阈值选项放前放后必须一个价）、判决引擎
  11 类全触发、基线 diff 无漂移零行

## 套件咬合

- [wherelens](https://github.com/tomlen045/wherelens) 管文件自己的来历账
  （quarantine/WhereFroms），focuslens 管账本记没记它——一个文件的
  「搜不到」两边各查各的
- [snaplens](https://github.com/tomlen045/snaplens) 管 APFS 快照占的空间，
  focuslens 的 FL-11 管 .Spotlight-V100 残留占的空间
- [defaultlens](https://github.com/tomlen045/defaultlens) 管双击行为绑定，
  focuslens 管搜索可见性——macOS 找文件的另外两条路

## LICENSE

MIT
