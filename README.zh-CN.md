<div align="center">

# 🎬 kino-sleuth

**发一张剧照，找到机位，拿到打卡卡。给一个地标，跟着电影去散步。基于 [geo-sleuth](https://github.com/Oldcircle/geo-sleuth) 构建。**

<p align="center">
  <a href="README.md"><img alt="English" src="https://img.shields.io/badge/English-dbeafe?style=flat-square"></a>
  <a href="README.zh-CN.md"><img alt="简体中文" src="https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-1f6feb?style=flat-square"></a>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-yellow.svg"></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue.svg"></a>
  <a href="https://agentskills.io"><img alt="Agent Skill: SKILL.md" src="https://img.shields.io/badge/Agent%20Skill-SKILL.md-8A2BE2.svg"></a>
  <a href="https://github.com/Oldcircle/geo-sleuth"><img alt="Built on: geo-sleuth" src="https://img.shields.io/badge/Built%20on-Oldcircle%2Fgeo--sleuth-f29441.svg"></a>
  <a href="CONTRIBUTING.md"><img alt="PRs welcome" src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg"></a>
</p>

<p align="center">
  <b>适用于</b><br>
  <a href="https://code.claude.com/docs/en/skills"><img alt="Claude Code" src="https://img.shields.io/badge/Claude%20Code-D97757?style=for-the-badge&logo=claude&logoColor=white"></a>
  <a href="https://developers.openai.com/codex/skills"><img alt="Codex" src="https://img.shields.io/badge/Codex-000000?style=for-the-badge"></a>
  <a href="https://cursor.com/docs/skills"><img alt="Cursor" src="https://img.shields.io/badge/Cursor-000000?style=for-the-badge&logo=cursor&logoColor=white"></a>
  <a href="https://geminicli.com/docs/cli/skills/"><img alt="Gemini CLI" src="https://img.shields.io/badge/Gemini%20CLI-1A73E8?style=for-the-badge&logo=googlegemini&logoColor=white"></a>
  <a href="https://opencode.ai/docs/skills/"><img alt="OpenCode" src="https://img.shields.io/badge/OpenCode-211E1E?style=for-the-badge&logo=opencode&logoColor=white"></a>
  <a href="https://docs.github.com/en/copilot/concepts/agents/about-agent-skills"><img alt="GitHub Copilot" src="https://img.shields.io/badge/GitHub%20Copilot-000000?style=for-the-badge&logo=githubcopilot&logoColor=white"></a>
  <br><sub>……以及 MiniMax Code、DeepSeek Harness 等任何能读取 <code>SKILL.md</code> 并运行命令行脚本的 Agent。</sub>
</p>

<img src="docs/hero.png" width="880" alt="从《海街日记》(2015) 剧照到匹配街景机位与卫星视野扇形">

*清洗剧照 · 查证影片拍摄史实 · 本地重投影 Google/百度全景瓦片（RootSIFT + 按需 DINOv2）或天台三维控点反解 · 双语 Bento 打卡卡 · 零 API Key。*

</div>

---

## 快速开始

```bash
npx skills add DonkeyKing01/kino-sleuth
```

按提示选择目标 Agent（支持 Codex、Claude Code、Cursor、Gemini CLI、OpenCode、GitHub Copilot，手动与 Windows PowerShell 安装见[安装](#安装)）。若克隆了源码仓库，可先跑一次自检与测试：

```bash
uv run skills/kino-sleuth/scripts/doctor.py --network     # 检查本地工具、tzdata、浏览器及各公网端点连通性
uv run skills/kino-sleuth/tests/test_kino_sleuth.py       # 88 项离线测试（无需联网）
```

### 从剧照或地点开始

| 你可以这样说 | 你会拿到什么 |
|---|---|
| 发剧照，问「这幕在哪儿拍的？我想去打卡。」 | 先交付拍摄地点、定位精度和打卡卡。能对齐街景时，附上机位朝向、今昔对比和拍摄光线建议。 |
| 拿到卡后说「好，按推荐来」 | [镜头之外](#explore)用同一张全景展示电影方向、身后、左右和超广角。 |
| 直接说「在香港中环站，想用一小时走一趟王家卫的取景地。」 | [反向圣地巡礼](#nearby)直接给出已核实的地点、出处、停留顺序和步行导航。 |

公开且已核实的地点，交卡后只问一次。匹配到街景时优先推荐转身看，只有场址或三维机位时推荐搜附近。回复「附近」可直接切换，「都要」会先看再走。「只要卡片」、受限地点、棚拍或证据不足时，交付结果即结束。

等你回复后才加载额外街景或搜索附近。详见[交互与命令](skills/kino-sleuth/references/explore.md)。

`card.py` 和 `thennow.py` 默认使用标准压缩保存无损 PNG。加上 `--compact-png` 可用更长的编码时间换取更小的文件，像素保持一致。

## 为什么做 kino-sleuth

- **一张剧照，一张经得起核对的打卡卡。** 给出站位建议、朝向罗盘、35 mm 等效焦段、历史 vs 最新街景对照、黄金时刻与扫码导航。
- **站在 [`Oldcircle/geo-sleuth`](https://github.com/Oldcircle/geo-sleuth) 的肩膀上。** 内置原版 `geo-sleuth` 完整运行核心（`scripts/`、`data/`、`regions/`、`references/` 与 MIT 协议保存在 `skills/kino-sleuth/vendor/geo-sleuth/`，省略其 `SKILL.md` 以确保各宿主只显示单个 `kino-sleuth` 技能），直接继承其证据盘、OSM 路网走廊、DEM 山脊天际线、三维控点反解（`pose.py`）、卫星瓦片和地区包能力。
- **先过实景/棚拍闸门，再谈打卡。** `setgate.py` 综合影片制作记录、画面线索与今日几何，区分实景、棚拍、特效与混合镜头，避免把影迷导去摄影棚或已被拆除的片场。
- **跨越年代、调色、涂鸦与国内外双街景体系。** Google 街景（自动裁剪 2008–2013 老式相机黑边并降级空层级）与百度全景（`qt=pdata` 本地瓦片拼接 + 过滤地下隧道）均本地重投影；常规场景靠 RootSIFT + 闭式单应性秒级锁定，跨年代、黄昏、雪景或涂鸦改造场景自动拉起按需 DINOv2 稠密 Patch 几何对齐。
- **走出马路，覆盖天台与观景台。** 街景车上不去的 25 楼天台、步道阶梯与山海远景，无缝衔接内置 `pose.py` 三维控点反解与 `terrain.py` 山脊天际线叠图，或使用 `thennow.py --now-photo` 与现代实拍图对照。
- **每个数字都指向具体文件。** 零 API key、零账号、零付费服务；支持原生中英双语 Bento 打卡卡（`--lang auto|en|zh`），中国大陆自动出高德 + Google 双二维码，海外出 Google 二维码。

## 案例展示

前三个案例演示如何定位剧照。也可以直接试试[在极乐寺站转身](#explore)和[从中环站开始的电影散步](#nearby)。

<table>
<tr>
<td width="33%" align="center"><a href="#1-黑暗骑士2008美国芝加哥"><img src="docs/cases/01-dark-knight-thumb.png" alt="《黑暗骑士》(2008) 芝加哥街头剧照"></a></td>
<td width="33%" align="center"><a href="#2-无间道2002香港北角政府合署天台"><img src="docs/cases/02-infernal-affairs-thumb.png" alt="《无间道》(2002) 北角政府合署天台对峙剧照"></a></td>
<td width="33%" align="center"><a href="#3-海街日记2015日本镰仓极乐寺站"><img src="docs/cases/03-our-little-sister-thumb.png" alt="《海街日记》(2015) 镰仓极乐寺站剧照"></a></td>
</tr>
<tr>
<td><b>1 · 《黑暗骑士》(2008)</b><br><sub>24 s RootSIFT 解算 + 2008→2026 今昔对比与 19% 变化热图。</sub></td>
<td><b>2 · 《无间道》(2002)</b><br><sub>天台无街景 → 7 控点 <code>pose.py</code> 三维反解 + 维港 DEM 山脊叠图。</sub></td>
<td><b>3 · 《海街日记》(2015)</b><br><sub>±1 m 三重 SIFT 锁定 + 2015→2024 对比与 19% 樱花树冠变化图。</sub></td>
</tr>
<tr>
<td align="center"><b>80° E · 40 mm · ±10 m</b><br><sub>美国芝加哥 Loop</sub></td>
<td align="center"><b>334° NW · 29 mm · H 100 m</b><br><sub>中国香港北角</sub></td>
<td align="center"><b>286° W · 37 mm · ±1 m</b><br><sub>日本神奈川镰仓</sub></td>
</tr>
</table>

### 1. 《黑暗骑士》(2008)：美国芝加哥

《黑暗骑士》开场银行劫案前的芝加哥街角（W Van Buren St & S Franklin St）：前景人物过街、绿色停车牌、石材玻璃立面与远处高架轨道。

**剧照 → `still.py` → `film.py`（52 条拍摄句）→ `reframe.py`（24.0 s，27–33 内点）→ `thennow.py`（2008-05 vs 2026-10）→ `card.py`**

| 步骤 | 执行内容 | 结果 |
|---|---|---|
| **影片史实** | `film.py id --title "黑暗骑士" --title "The Dark Knight" --year 2008` | `Q163872`、导演克里斯托弗·诺兰、IMDb `tt0468569`、**52 条**拍摄句 |
| **机位求解** | `reframe.py align` 扫描 W Van Buren & S Franklin 周边 12 个全景 | **24.0 s**、**27 RootSIFT 内点**（今昔复精修 **33 内点**），`41.876838, -87.635190`，**80° E**、俯仰 **+4°**、等效 **40 mm**、离散度 **±10 m** |
| **今昔对比** | `thennow.py --film-year 2008`（自动裁剪 2008 老街景黑边 + DINOv2 对齐） | **2008-05（上映当年 +0y！）** vs **2026-10（+18y）**，**19%** 画面边缘发生变化 |
| **闸门与卡片** | `setgate.py --access public` + `lightmatch.py` + `card.py` | 实景 · 可打卡，三联 Bento 打卡卡 + Google Maps 扫码导航 |

<div align="center">
<img src="docs/cases/01-dark-knight-thennow.png" width="860" alt="《黑暗骑士》2008 剧照 vs 2008-05 vs 2026-10 街景与 19% 变化热图"><br>
<sub>今昔对比拼图（<code>thennow.png</code>）：2008 剧照、2008-05 历史街景（+0y）、2026-10 最新街景（+18y）、50/50 叠图与 19% 变化热图。</sub><br><br>
<img src="docs/cases/01-dark-knight-card-zh.png" width="760" alt="《黑暗骑士》中文 Bento 打卡卡"><br>
<sub>中文 Bento 打卡卡（<code>card.png</code>）：三联对照画廊、卫星视野扇形、矢量罗盘仪、24 小时日光条、置信度徽章与扫码导航。</sub>
</div>

### 2. 《无间道》(2002)：香港北角政府合署天台

港片影史最具辨识度的 2.39:1 宽银幕天台对峙（陈永仁与刘健明），背景横跨维多利亚港与九龙群山。街景车无法登上 25 楼天台，`kino-sleuth` 直接衔接内置 `geo-sleuth` 的 `terrain.py` 与 `pose.py` 完成三维求解。

**剧照 → `still.py`（2.39 变形宽银幕）→ `film.py`（维基确认北角政府合署天台）→ `terrain.py` 山脊叠图 + `pose.py` 7 控点三维反解 → `card.py`**

| 步骤 | 执行内容 | 结果 |
|---|---|---|
| **影片史实** | `film.py id --title "无间道" --title "Infernal Affairs" --year 2002` | `Q714057`、导演刘伟强/麦兆辉，跨语种维基直接摘出「真正的天台会面场景位于北角政府合署天台」 |
| **山脊与三维反解** | `terrain.py view --overlay` + `pose.py solve` 联合锁定维港对岸 7 处地标（海名轩顶/裙楼、海逸豪园、毕架山、狮子山、慈云山） | `22.291529, 114.208150`（距大楼中心 **89.7 m**，落于 **±130 m** 95% 误差半径内），**334° NW**、等效 **29 mm**、机位高程 **100 m**、**RMS 8.9 px**、横滚 **+2.0°** |
| **闸门与卡片** | `setgate.py --align pose.json --access restricted` + `card.py` | 实景 · 受限可访（清晰提示政府合署天台非开放区，建议去旁边的北角海滨花园看同款狮子山天际线） |

<div align="center">
<img src="docs/cases/02-infernal-affairs-skyline.png" width="860" alt="《无间道》(2002) 天台剧照 7 控点三维反解重投影图"><br>
<sub>7 控点三维反解重投影（<code>pose.py solve</code>，RMS 8.9 px）：绿色 <code>+</code> 为剧照标注点，红色 <code>o</code> 为海名轩、海逸豪园、毕架山、狮子山与慈云山的重投影位置。</sub><br><br>
<img src="docs/cases/02-infernal-affairs-card-zh.png" width="760" alt="《无间道》(2002) 三维控点反解中文 Bento 打卡卡"><br>
<sub><code>card.py</code> 原生直读 <code>pose.py</code> 解算结果，完整标注「三维控点反解（pose.py）」、95% 误差半径与重投影残差。</sub>
</div>

### 3. 《海街日记》(2015)：日本镰仓极乐寺站

是枝裕和《海街日记》1.85 宽银幕经典外景：日本神奈川县镰仓市江之电「极乐寺站」木造小站、老式电话亭与红色圆邮筒。

**剧照 → `still.py` → `film.py` → `reframe.py --film-year 2015`（29 内点，±1 m）→ `thennow.py`（2015-09 vs 2024-07，19% SIFT 变化图）→ `card.py`**

| 步骤 | 执行内容 | 结果 |
|---|---|---|
| **影片史实** | `film.py id --title "海街日记" --title "Our Little Sister" --year 2015` | `Q19806501`、导演是枝裕和、IMDb `tt3756788`、故事发生地镰仓市 |
| **机位求解** | `reframe.py align --film-year 2015`（自动检索拍摄同期历史街景） | 在 `2014-02` 抓拍上拿下 **29 RootSIFT 内点**，`35.309175, 139.528891`，**286° W**、等效 **37 mm**、机位离散度仅 **±1 m** |
| **今昔对比** | `thennow.py --film-year 2015` | **2015-09（上映当年 +0y，17 内点）** vs **2024-07（+9y，20 内点）**，纯 SIFT 两期对齐（**24 内点**）给出 **19%** 变化热图，精准圈出九年间繁茂生长的樱花树冠 |
| **闸门与卡片** | `setgate.py --access public` + `lightmatch.py` + `card.py` | 实景 · 可打卡，三联 Bento 打卡卡 + Google Maps 扫码导航 |

<div align="center">
<img src="docs/cases/03-our-little-sister-thennow.png" width="860" alt="《海街日记》2015 剧照 vs 2015-09 vs 2024-07 极乐寺站与 19% 变化热图"><br>
<sub>今昔对比拼图（<code>thennow.png</code>）：2015 剧照、2015-09（+0y）、2024-07（+9y）、50/50 融合叠图与 19% 变化热图。</sub><br><br>
<img src="docs/cases/03-our-little-sister-card-zh.png" width="760" alt="《海街日记》极乐寺站中文 Bento 打卡卡"><br>
<sub>《海街日记》极乐寺站中文 Bento 打卡卡（±1 m 离散度、286° W 罗盘仪、镰仓黄金时刻条与扫码导航）。</sub>
</div>

<a id="explore"></a>

### 4. 镜头之外 · 《海街日记》的摄影机背后有什么？

> **你**　这张《海街日记》剧照在哪儿拍的？<br>
> **Kino**　镰仓，江之电极乐寺站。打卡卡和今昔对比见上。**想原地转 180°，看看车站对面吗？** 也可以说「附近」找其他取景地。<br>
> **你**　好，按推荐来。<br>
> **Kino**　站名牌和红邮筒在镜头前。转过身，矮墙上贴了一排彩色告示，蓝牌和黄牌上的箭头指向相反的方向。

[电影方向](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=280.9&pitch=4.2&fov=48.8)　·　[转身 180°](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=100.9&pitch=0&fov=90)　·　[左转](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=190.9&pitch=0&fov=90)　·　[右转](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=10.9&pitch=0&fov=90)　·　[超广角](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=280.9&pitch=4.2&fov=100)

![极乐寺站五个视角的方位和可见细节](docs/cases/04-gokurakuji-zh.svg)

点上面的链接可以直接看街景。五个角度来自 **2015 年 4 月**同一张 Google 全景。本次用案例 3 的缩略图和已知站址重新匹配，朝向 280.9°，背后 100.9°。这里展示方位图，实际交付的是本地五视角拼图。街景记录的是采集当天，原全景失效时地图可能切换日期。

再试一次《黑暗骑士》的芝加哥街角，分别从 [2009 年 5 月](https://www.google.com/maps/@?api=1&map_action=pano&pano=O2EaosImAf-LAiNyXZc3kA&viewpoint=41.876814%2C-87.635212&heading=261.3&pitch=0&fov=90) 和 [2026 年 10 月](https://www.google.com/maps/@?api=1&map_action=pano&pano=zP1gznr319x7bjAB8ZBJJA&viewpoint=41.876838%2C-87.635190&heading=259.2&pitch=0&fov=90) 的匹配点回头看。

<a id="nearby"></a>

### 5. 反向圣地巡礼 · 从中环站走进《重庆森林》

> **你**　我在香港中环站，下午三点出发，想花一小时逛王家卫的取景地。<br>
> **Kino**　从中环站走到[兰桂坊](https://en.wikipedia.org/wiki/Chungking_Express#Production)，去[半山扶梯](https://www.discoverhongkong.com/eng/place-to-go/travel.guide-central-mid-levels-escalator.html)，再到[嘉咸街市集](https://www.discoverhongkong.com/tc/themed-travel/hong-kong-good-take/love.html)。三个地点都拍过《重庆森林》。每站留十分钟，预计 15:52 逛完。

[打开三站步行导航](https://www.google.com/maps/dir/?api=1&travelmode=walking&origin=22.281600%2C114.159000&destination=22.283306%2C114.153833&waypoints=22.280861%2C114.155706%7C22.281010%2C114.152510) · 本次打开地图时显示 1.3 公里、步行 22 分钟，含停留约 **52 分钟**，单程。下图是脚本按直线距离算出的初稿，路口、坡道和绕行让实际路程更长。

![中环站出发的三站路线，直线估算 967 米，含停留约 44 分钟](docs/cases/05-central-zh.svg)

三站都定位到公共场址。去掉导演筛选，还会在半山扶梯看到《黑暗骑士》，同一地点只停一次。可按导演、演员、年代筛选，也可以把核实过的机位存进本地片单。在线检索会单列待查线索，路线只用[已核实的公开地点](skills/kino-sleuth/data/public-scenes.json)和你指定的本地记录。

<details>
<summary>在仓库根目录离线复现路线图</summary>

```bash
uv run skills/kino-sleuth/scripts/nearby.py search --at 22.2816,114.159 --director "王家卫" --minutes 60 --start 2026-12-13T15:00+08:00 --lang zh --offline --map walk.svg --out nearby.json
```

</details>

---

## 安装

`kino-sleuth` 采用标准单技能目录 `skills/kino-sleuth/` 组织（内置 Codex 所需的 `agents/openai.yaml`，仓库全目录仅保留唯一 `SKILL.md`），各 Agent 宿主中均只显示一个干净的 **Kino Sleuth** 条目。

### 一键安装（推荐）

```bash
# 一键安装到六大主流 Agent：
npx skills add DonkeyKing01/kino-sleuth -g -a claude-code -a codex -a cursor -a gemini-cli -a opencode -a github-copilot -y

# 仅安装到 Codex（macOS / Linux / Windows PowerShell 通用）：
npx skills add DonkeyKing01/kino-sleuth -g -a codex -y
```

### Claude Code 插件市场

```text
/plugin marketplace add DonkeyKing01/kino-sleuth
/plugin install kino-sleuth@kino-sleuth
```

### DeepSeek Harness

```bash
npx skills add DonkeyKing01/kino-sleuth --skill kino-sleuth --agent universal --yes
```

加 `--global` 可全局安装到 `~/.agents/skills/kino-sleuth/`。

### 手动安装（仅复制 `skills/kino-sleuth/` 子目录）

> 请将仓库内的 `skills/kino-sleuth/` 子目录复制到技能目录，不要把包含 `plugin.json` 的外层仓库根目录直接放进技能目录，否则 Codex 等宿主会显示重复前缀。

**macOS / Linux：**

```bash
git clone https://github.com/DonkeyKing01/kino-sleuth /tmp/kino-sleuth-repo
mkdir -p ~/.agents/skills ~/.claude/skills
rm -rf ~/.agents/skills/kino-sleuth
cp -r /tmp/kino-sleuth-repo/skills/kino-sleuth ~/.agents/skills/kino-sleuth
ln -sfn ~/.agents/skills/kino-sleuth ~/.claude/skills/kino-sleuth    # Claude Code
```

**Windows（PowerShell）：**

```powershell
git clone https://github.com/DonkeyKing01/kino-sleuth "$env:TEMP\kino-sleuth-repo"
New-Item -ItemType Directory -Force "$HOME\.agents\skills" | Out-Null
Remove-Item -Recurse -Force "$HOME\.agents\skills\kino-sleuth" -ErrorAction SilentlyContinue
Copy-Item -Recurse "$env:TEMP\kino-sleuth-repo\skills\kino-sleuth" "$HOME\.agents\skills\kino-sleuth"
# 若本机 Codex 读取 ~/.codex/skills：
# Remove-Item -Recurse -Force "$HOME\.codex\skills\kino-sleuth" -ErrorAction SilentlyContinue
# Copy-Item -Recurse "$env:TEMP\kino-sleuth-repo\skills\kino-sleuth" "$HOME\.codex\skills\kino-sleuth"
```

| Agent | 用户级技能目录 | 项目级技能目录 |
|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/` | `.claude/skills/` |
| [Codex](https://developers.openai.com/codex/skills) | `~/.agents/skills/`（或 `~/.codex/skills/`） | `.agents/skills/` |
| [Cursor](https://cursor.com/docs/skills) | `~/.cursor/skills/` 或 `~/.agents/skills/` | `.cursor/skills/` 或 `.agents/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `~/.gemini/skills/` 或 `~/.agents/skills/` | `.gemini/skills/` 或 `.agents/skills/` |
| [OpenCode](https://opencode.ai/docs/skills/) | `~/.config/opencode/skills/` 或 `~/.agents/skills/` | `.opencode/skills/` 或 `.agents/skills/` |
| [GitHub Copilot](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills) | `~/.copilot/skills/` 或 `~/.agents/skills/` | `.github/skills/` 或 `.agents/skills/` |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) | `~/.dsh/skills/` 或 `~/.agents/skills/` | `.dsh/skills/` 或 `.agents/skills/` |
| MiniMax Code | `~/.minimax/skills/` | — |

## 它怎么工作

`kino-sleuth` 在 `geo-sleuth` 的三层分工之上增加了电影剧照专属层：脚本负责清洗、取证、重投影与排序，模型负责读图、核对前几名拼图并作出最终判断。

```mermaid
flowchart LR
  A["电影剧照"] --> B["still.py<br/>裁黑/白边 · 字幕水印掩码 · 画幅颗粒"]
  B --> C["intake.py (geo-sleuth) + film.py<br/>反搜 · OCR · Wikipedia &amp; Wikidata"]
  C --> D["geo-sleuth 核心<br/>board.py · poi.py · osm.py · tiles.py · sat_scan.py"]
  D --> E{"街景是否覆盖？"}
  E -->|是| F["reframe.py (+ 按需 _dino.py)<br/>Google / 百度本地瓦片 · RootSIFT + DINOv2"]
  E -->|远景地标| G["pose.py / terrain.py (geo-sleuth)<br/>三维控点反解 · DEM 山脊天际线"]
  E -->|已改建/无街景| S["site.py<br/>场址确认级坐标 · ±半径 · 概略视向"]
  F --> H["setgate.py<br/>实景 · 混合 · 棚拍 · 特效"]
  G --> H
  S --> H
  H --> I["thennow.py<br/>历史 vs 最新街景 · 或 --now-photo 实拍对比"]
  I --> J["lightmatch.py · card.py · route.py<br/>黄金时刻 · 双语 Bento 打卡卡 · 步行行程"]
  J -.-> K["交卡后按条件问一次"]
  K -.-> L["around.py · 镜头之外"]
  K -.-> M["nearby.py · 取景地与散步路线"]
  N["地标或地图坐标"] --> M
```

| 层 | 谁做 | 工具 |
|---|---|---|
| **读帧清洗**：黑/白边裁切、字幕与台标掩码、画幅与胶片颗粒 | 脚本测量，模型读图 | `still.py` |
| **影片史实**：消歧直查、Wikidata 外部 ID 与 P915/P840、跨语种拍摄句补全 | 脚本 | `film.py` |
| **候选定位**：证据盘、OCR、反搜、OSM、卫星 CLIP 扫描、DEM 天际线 | vendored `geo-sleuth` 排序，模型判断 | `vendor/geo-sleuth/scripts/*` |
| **三层定位阶梯**：街景重投影（`reframe.py`）、三维反解（`pose.py`）或实址确认（`site.py`） | 脚本解析，模型目视复核 | `reframe.py`、`_dino.py`、`vendor/.../pose.py`、`site.py` |
| **实景/棚拍闸门**：综合影片记录、画面线索与街景覆盖度 | 脚本加权，模型填线索 | `setgate.py` |
| **今昔对比与交付**：历史街景对比、光照时间窗、双语 Bento 打卡卡、多剧照行程 | 脚本 | `thennow.py`、`lightmatch.py`、`card.py`、`route.py` |

## 工具箱

### 电影层脚本（`scripts/`）

| 能做什么 | 脚本 |
|---|---|
| 本地与全端点健康自检（工具、浏览器、Wikipedia、Wikidata、GSV、百度、Esri、DINOv2 缓存） | `doctor.py` |
| 裁黑/白截图边、字幕带检测与关闭（`--no-sub`）、画幅/色彩/颗粒读数、整步长像素网格 | `still.py` |
| 影片消歧识别、Wikidata 结构化事实、跨语种维基拍摄句自动补全、`films-at` 周边电影检索 | `film.py` |
| Google 与百度全景本地瓦片重投影（含老街景黑边裁剪、百度隧道过滤）、RootSIFT + 单应性闭式反解、`--focus`、`--film-year` | `reframe.py` |
| 按需加载的 DINOv2（`facebook/dinov2-small`）全局检索 + 稠密 Patch RANSAC 对齐 | `_dino.py` |
| 第三层场址确认工具：全球 OSM Nominatim 检索（`resolve`，不劫持港澳台）与实址落点（`pin`，支持 `--look-toward` 计算概略视向） | `site.py` |
| 实景 / 棚拍 / 特效 / 混合闸门（按 `nearest_pano_dist_m` 区分无覆盖与矛盾，输出 `visitable_status`） | `setgate.py` |
| 历史 vs 最新街景同机位对比与变化热图（含 DINOv2 对齐兜底）+ 步行区 `--now-photo` 模式 | `thennow.py` |
| 复现光线的日期窗口、日出日落、清晨与傍晚黄金时刻（支持直读 `align.json`、`pose.py` JSON 或无朝向 `site.json`） | `lightmatch.py` |
| 双栏杂志 Bento 中英双语打卡卡（`--lang auto|en|zh`）：3× 矢量罗盘仪、24 小时日光条、色阶置信度徽章、已核实的公开地点提供扫码导航（中国大陆支持高德 + Google 双码，海外支持 Google） | `card.py` |
| 镜头之外，复用同一张已匹配街景生成五个视角和方向链接 | `around.py` |
| 反向圣地巡礼，筛选附近影片、保存取景地、规划限时路线和 SVG 路线图 | `nearby.py` |
| 多剧照步行行程规划（过滤未验证位姿、自适应视野扇形、谷歌 + 高德导航链接） | `route.py` |
| 一键串跑脚本（`tools/run_case.sh`）与种子随机抽帧验证工具（`tools/random_stills.py`） | `tools/` |

### 内置上游 `geo-sleuth` 核心（`skills/kino-sleuth/vendor/geo-sleuth/`）

内置 [`Oldcircle/geo-sleuth`](https://github.com/Oldcircle/geo-sleuth)（`commit 4f62919`，MIT）的完整运行核心（移除其 `SKILL.md` 以确保宿主只注册单个 `kino-sleuth` 技能），提供 20 余个通用地理定位脚本：`intake.py`、`ocr.py`、`revimg.py`、`board.py`、`clues.py`、`regions.py`、`poi.py`、`gazetteer.py`、`osm.py`、`tiles.py`、`sat_scan.py`、`gsv.py`、`baidu_pano.py`、`match.py`、`sun.py`、`terrain.py`、`pose.py`、`geo.py`、`evidence.py`。

## 基准测试

### 1. 12 部真实电影跨洲压测

引入按需 DINOv2 语义几何融合、老式 GSV 黑边裁剪、百度地下隧道过滤与 `pose.py` 三维反解桥接后，全部可解场景精准锁定，所有负样本与遮挡场景保持 **0 误报**（详录见 [`VALIDATION.md`](VALIDATION.md)）：

| # | 真实电影剧照 | 核心挑战 | 纯 RootSIFT | 当前 `kino-sleuth` |
|---|---|---|---|---|
| 1 | 《黑暗骑士》(2008) 芝加哥 | 18 年跨度、2008 老街景、前景人物 | 222 s，无 2008 今昔图 | **24 s（9.3× 提速）**，SIFT 锁定 + **2008→2026 变化热图（19%）** |
| 2 | 《无间道》(2002) 香港北角 | 25 楼天台无街景车 | 无街景覆盖 | **`pose.py` + `terrain.py` 7 控点反解（RMS 8.9 px，334° NW）** |
| 3 | 《海街日记》(2015) 镰仓极乐寺站 | 10 年跨度、四季植被变化 | — | **解出（±1 m，29 SIFT 内点）+ 2015→2024 SIFT 变化图（19%）** |
| 4 | 《阿甘正传》(1994) 纪念碑谷 | 31 年跨度、双语字幕、白边、荒漠地形 | 13 内点（被拒） | 白边裁切；**解出（`232°`，sim 0.84 / 43 块）+ 2008→2025 变化热图（8%）** |
| 5 | 《爱在黎明破晓前》(1995) 维也纳 | 30 年跨度、双人前景遮挡 | 6 内点（错大楼） | **解出（`130° / 0°`，精准对齐 Zollamtssteg 绿铁桥与石狮，sim 0.69 / 20 块）** |
| 6 | 《小丑》(2019) 布朗克斯阶梯 | +28° 大仰角、**阶梯新绘彩虹涂鸦** | 4 内点（错砖墙） | **解出（`278° / +28° / 89°`，穿透涂鸦锁定 Trekker 阶梯，sim 0.70 / 36 块）** |
| 7 | 《盗梦空间》(2010) 巴黎折叠街 | 上半幅 55% 为折叠特效天空 | 7 内点，204 s | **准确将 Rue Bouchut 排第 1**（`--focus` 52 s）；因奥斯曼街区高重复性保守标为未锁定 |
| 8 | 《罗马假日》(1953) `--now-photo` | 71 年跨度、上色颗粒 vs 2024 游客照 | 0 内点 | **确认同一地标（sim 0.75 / 44 块）**；视差保护保持无畸变并排对照 |
| 9 | 《罗马假日》(1953) GSV*（负样本）* | 步行阶梯无街景车覆盖 | 未锁定 | **未锁定（`semantic_locked=False`）—— 零误报** |
| 10 | 《爱乐之城》(2016) 帕萨迪纳大桥 | 黄昏弱光 + 2016 后加装铁丝护网 | 未锁定 | **如实判未锁定（sim 0.43）** |
| 11 | 上海外白渡桥*（百度引擎）* | 百度全景、滨江步道偏移 | 7 内点 + 混入隧道 | **过滤地下隧道，精准将外白渡桥排第 1**，因视差如实判未锁定 |
| 12 | 《疯狂的石头》(2006)*（百度，重庆）* | 百度全景、重庆地下环道隧道 | 6/6 全落入地下隧道 | **6/6 均为罗汉寺外地面街道**，因非该街道如实判未锁定 |

### 2. 算子与回归验证

| 验证项 | 范围 | 结果 |
|---|---|---|
| 百度本地瓦片求解（`qt=pdata`） | 上海北苏州路真值 `100°/0°/60°` 与 `250°/+5°/45°` | 恢复 **`100°/0°/60°`**（1,347 内点，28.7 s）与 **`251°/+4°/45°`**（1,432 内点，30.8 s） |
| 老式 2008 GSV 黑边裁剪 | 2008-05 芝加哥全景 `240w8twzjMypFFbNHBIYUQ`（`3328×1664` 填于 `4096×2048`） | 正北校准内点 **242 → 1,646**（6.8×），彻底消除 `zoom=4` 黑图 |
| 离线单元测试 | `uv run skills/kino-sleuth/tests/test_kino_sleuth.py` | **88 / 88 通过**，含推荐条件、街景方向、筛选、去重和限时路线 |
| 跨半球与港澳台路由 | 悉尼 `-33.8568,151.2153`、香港走 GSV + Google 单码、上海走百度 + 高德/Google 双码 | 全部通过 |

## 环境要求

- **Python 3.10+**、[`uv`](https://docs.astral.sh/uv/) 与 **`curl`**。各脚本在 PEP 723 头声明最小依赖（`film.py` 与 `setgate.py` 零三方依赖秒开；`lightmatch.py`、`doctor.py` 与 `tests/test_kino_sleuth.py` 跨平台自带 `tzdata`；`still.py` 内置 `pillow-heif` 支持手机 HEIC/AVIF 截图；`card.py` 使用纯 Python `segno` 生成二维码）。
- **以图搜图**：优先使用本机 Google Chrome，失败自动回退 Playwright Chromium（`uvx playwright install chromium`；Linux 加 `--with-deps`）。
- **DINOv2 兜底（`_dino.py`）**：自动选用 CUDA → MPS → CPU（`GEO_DEVICE=cpu|cuda|mps` 可指定）。仅在 RootSIFT 低于 15 内点时按需加载，传 `--matcher sift` 可全程零 PyTorch 运行；权重与 vendored `match.py` 共用 `~/.cache/huggingface`。

在仓库根目录运行自检与测试（安装后则对应技能目录下的 `scripts/doctor.py`）：

```bash
uv run skills/kino-sleuth/scripts/doctor.py
uv run skills/kino-sleuth/scripts/doctor.py --network
uv run skills/kino-sleuth/tests/test_kino_sleuth.py
```

### 常见排错

| 现象 | 处理方式 |
|---|---|
| 提示找不到 `uv` 或 `curl` | 安装缺失工具，重开终端后再跑 `scripts/doctor.py`。 |
| Wikipedia / Wikidata 限流 | 响应默认缓存 7 天在 `.kino-cache/wikipedia/`；可加 `--langs en` 减少请求数或稍后重试。 |
| 中国大陆与港澳台引擎切换 | `--engine auto` 在中国大陆自动使用百度全景与高德+Google 双二维码，在香港、澳门、台湾及海外使用 Google 街景与 Google 单二维码。 |
| 立体城市抓到地下隧道全景 | 百度引擎默认过滤含 `隧道` 的路名，仅在隧道镜头下传 `--include-tunnels`。 |
| 天台/步行阶梯/广场街景解不出 | 查看 `align.json` 的 `nearest_pano_dist_m`；切换内置 `pose.py` / `terrain.py` 做三维反解，或用 `thennow.py --now-photo` 做实拍对比。 |
| 前景演员或特效天空占画面过半 | 对照 `still/frame_grid.jpg` 传 `--focus x0,y0,x1,y1`（全帧聚焦掩码）或 `--skip x0,y0,x1,y1`。 |
| 打卡卡卫星图返回黑块 | `card.py` 与 `route.py` 检测到空画布后自动切换 Esri World Imagery 兜底。 |

## 路线图

- [ ] 在 Linux、macOS 和 Windows 上配置 `tests/test_kino_sleuth.py` CI 矩阵
- [ ] 支持从用户本地电影片段自动抽选无遮挡外景候选帧
- [ ] 扩充跨地区盲测集并给出端到端盲测准确率

## 参与贡献

欢迎提交 Issue 和 Pull Request，详规见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。请保持 `skills/kino-sleuth/vendor/geo-sleuth/` 零修改（上游通用能力改进请优先提交给 [Oldcircle/geo-sleuth](https://github.com/Oldcircle/geo-sleuth)），提交前确保 `uv run skills/kino-sleuth/tests/test_kino_sleuth.py` 全部通过。

## 致谢

- **特别致谢 [`Oldcircle/geo-sleuth`](https://github.com/Oldcircle/geo-sleuth)**（MIT 许可证，Copyright © 2026 Oldcircle）—— `kino-sleuth` 的底层基座。原项目完整的地理定位核心（`board.py`、`intake.py`、`gsv.py`、`baidu_pano.py`、`tiles.py`、`sun.py`、`terrain.py`、`pose.py`、`osm.py`、`sat_scan.py`、`match.py` 及地区包）均以未修改副本内置于 `skills/kino-sleuth/vendor/geo-sleuth/`。详见 [`NOTICE.md`](NOTICE.md)。
- **Wikipedia 与 Wikidata** 贡献者（CC BY-SA 4.0 / CC0）提供的电影制作与取景地开放数据。
- **OpenStreetMap** 贡献者（ODbL）、**AWS Terrain Tiles** 与 **Esri World Imagery** 提供的地理要素、高程数据与兜底卫星底图。
- **Meta AI（DINOv2）** 与 **OpenAI（CLIP）** 提供的开源视觉模型。

## 许可证

MIT 许可证，详见 [`LICENSE`](LICENSE) 与 [`NOTICE.md`](NOTICE.md)（完整保留 `Oldcircle` 与 `kino-sleuth` 两份版权声明）。

案例 4、5 的[中英文 SVG 原图](docs/cases/)由 kino-sleuth 贡献者创作，按 [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) 发布。街景链接由 Google Maps 提供。

<sub>**负责任地使用：** 实地打卡时请遵守私人领地边界与现场拍摄规定。</sub>
