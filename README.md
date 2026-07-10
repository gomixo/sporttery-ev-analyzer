# 竞彩 +EV 分析器

一个用于分析中国竞彩正期望值（+EV）机会的本地工具。

项目核心思路是：在竞彩赔率进入临场冻结或低频更新阶段后，对比国际市场实时赔率，用 Pinnacle 去水隐含概率判断竞彩侧是否存在被低估的选项。

## 项目启发

本项目的启发来源之一是李永乐老师的视频：[一个视频告诉你关于赌球的一切](https://www.bilibili.com/video/BV1z17N6ZEXj/)。

视频里最重要的数学直觉是：博彩公司主要通过赔率里的抽水赚钱，不需要操纵比赛。对一组互斥结果来说，如果 `1/赔率1 + 1/赔率2 + ... > 1`，多出来的部分就是内含抽水。价值投注的核心不是猜谁更可能赢，而是判断某个选项的赔率是否高于它的公允概率价值。

本项目把这个直觉落到确定性代码里：先把 Pinnacle 市场赔率去水，得到市场隐含概率，再计算 `EV = Pinnacle 去水隐含概率 × 竞彩赔率 - 1`。它是市场参考而非真实胜率保证。工具只做数学分析和人工复核辅助，不鼓励投注，也不做自动下注。

## 这个项目做什么

- 获取并保存竞彩与国际赔率数据
- 将不同来源的赛事、玩法和赔率标准化
- 计算单项 EV，筛选正期望值选项
- 生成跨场 n 串 1 候选组合
- 用历史赛果回测单项 EV 表现
- 输出可复核的 JSON 和 Markdown 分析报告

第一版重点是辅助分析，不做自动下注。

## 核心理念

### 赔率冰冻期

竞彩在临场前可能出现赔率停止变化或更新变慢的窗口，而国际市场仍会根据首发、伤病、资金流等信息继续调整赔率。

如果国际市场已经重新定价，而竞彩赔率还停留在旧估值，就可能出现数学上的正期望值机会。

### 强队偏好与冷门机会

竞彩用户和国内盘口定价往往更偏好强队、热门队和名气队获胜，热门方向的赔率可能被压低，冷门、不败或让球方向则可能被相对放大。

本项目关注的不是“冷门更容易赢”，而是当国际市场已经把某个冷门方向重新定价、竞彩赔率仍然偏高时，是否存在可量化的价差机会。

### 用市场隐含概率判断价值

项目不会只看“哪个赔率更高”，而是先对 Pinnacle 赔率去水，得到市场隐含概率，再与竞彩赔率计算 EV。

报告里的“概率”指 Pinnacle 赔率去水后的隐含概率。它不是程序的主观预测、真实概率或胜率保证。

简单说：

```text
EV = Pinnacle 去水隐含概率 × 竞彩赔率 - 1
```

EV 表示按这个市场隐含概率和竞彩赔率计算出的数学期望收益率。比如 Pinnacle 去水隐含概率是 `40%`，竞彩赔率是 `2.70`：

```text
EV = 0.40 × 2.70 - 1 = 8%
```

这表示如果长期只下注同类机会，每投入 1 单位，数学期望收益是 0.08 单位。若 EV 小于 0，则表示当前赔率不够高，长期数学期望为亏损。

报告主表中的“Pinnacle 比例去水隐含概率 / 比例EV”是主筛选依据。Shin 和指数去水只是辅助复核；如果三种方法给出明显不同的结论，应优先人工复核。

只有 EV 大于 0 的选项，才会被视为候选。

### 去抽水算法

项目报告会同时输出三种去抽水方法，方便交叉复核：

- **比例去水**：主算法。先计算每个选项的赔率倒数，再按倒数和归一化，得到总和为 1 的市场隐含概率分布。
- **Shin 去水**：把职业资金或知情交易者对赔率的影响建模为参数 `z`，通过数值求解得到概率分布，更适合观察 Pinnacle 这类受聪明资金影响较大的市场。
- **指数去水**：也常被讨论为对数/幂方法。代码通过求解 `k`，让 `p_i = (1 / odds_i)^k` 后的概率和等于 1，用于修正大热-冷门偏差。

当前正 EV 主筛选仍以比例去水为准，Shin 和指数去水用于对照：如果三种方法给出明显不同的结论，应优先人工复核，而不是机械下注。

### 为什么多数 EV 是负的

Pinnacle 通常被视为较有效的低抽水市场锚点，但其去水隐含概率仍不是已验证的真实概率。竞彩返还率更低；当两边判断没有明显错位时，用 Pinnacle 去水隐含概率乘以竞彩赔率，结果天然大多是负 EV。

粗略量级上，Pinnacle 常见抽水约 `2%~4%`，竞彩常见抽水约 `11%~13%`，总进球数、比分等细分玩法可能更高。所以大量负 EV 不是程序 bug，而是高抽水和市场有效性的正常结果。只有当临场信息导致 Pinnacle 重新定价，而竞彩赔率仍滞后时，才可能出现正 EV 窗口。

### 不为凑单牺牲 EV

很多竞彩场景需要串关。串关会放大收益，也会放大负期望。

本项目的原则是：只组合不同比赛中的正 EV 选项。若正 EV 选项不足以组成目标串关，宁可空仓，也不为了凑单加入负 EV 比赛。

## 支持范围

第一版优先支持：

- 胜平负
- 让球胜平负
- 总进球数
- 半全场

数据来源优先考虑：

- 中国竞彩网官方页面
- Pinnacle

## 安装

本项目分为两层安装：Python CLI 负责标准化和计算；Codex skill 负责告诉 agent 如何按本项目规则采集、换算和生成报告。`pip install` 只会安装 Python CLI，不会自动安装 skill。

### 1. 安装 Python CLI

从 GitHub 安装：

```powershell
python -m pip install git+https://github.com/<your-github-user>/sporttery-ev-analyzer.git
```

安装后可使用模块命令运行：

```powershell
python -m sporttery_ev_analyzer.cli --help
```

也可以在克隆仓库后本地安装：

```powershell
git clone https://github.com/<your-github-user>/sporttery-ev-analyzer.git
cd sporttery-ev-analyzer
python -m pip install -e .
```

### 2. 安装 Codex skill

将仓库里的 `skills/sporttery-ev` 目录复制到本机 Codex skills 目录。Windows 示例：

```powershell
Copy-Item -Recurse .\skills\sporttery-ev "$env:USERPROFILE\.codex\skills\"
```

macOS / Linux 示例：

```bash
mkdir -p ~/.codex/skills
cp -R skills/sporttery-ev ~/.codex/skills/
```

安装后，在新的 agent 会话中要求使用 `sporttery-ev` skill。agent 应先读取 `SKILL.md`，再按其中规定使用有头浏览器访问固定 Sporttery 与 Pinnacle 入口，保存 raw JSON，然后调用 CLI 生成报告。

## 快速开始

安装 skill 后，通过提示词启动分析流程。

示例提示词：

```text
使用 sporttery-ev skill，帮我分析今天世界杯可售竞彩比赛。
```

也可以指定更窄的目标：

```text
使用 sporttery-ev skill，搜索并分析今晚世界杯中「巴西 vs 德国」相关竞彩比赛。
```

## 数据格式

竞彩浏览器采集只保存 `.listTr` 的原始 `outerHTML`，不在 Agent 中解释赔率。随后运行确定性映射器：

```powershell
python -m sporttery_ev_analyzer.cli map-sporttery `
  --capture data/raw/2026-07-10_sporttery_capture.json `
  --output data/raw/2026-07-10_sporttery.json
```

映射器仅保留世界杯行，固定映射四类玩法及北京时间，并在页面结构变化时失败退出。标准化命令会记录原始 capture 和映射后 raw 文件的 SHA-256。

原始快照至少包含：

- `source`：数据来源，例如 `sporttery`、`pinnacle`、`manual`
- `url`：官方竞彩或 Pinnacle 页面地址
- `fetched_at`：抓取或录入时间
- `raw_payload.matches`：赛事列表，每场包含球队、开赛时间、玩法和赔率
- 可选 `odds_history`：赔率历史行；标准化时自动使用发布时间最新的一行

标准化结果会保留输入来源、输入文件 SHA-256、匹配结果和无法匹配项。分析报告会显式写入数据时间差、报告生成时间、`analysis_completeness`、正 EV 单项、2 串 1 候选、跳过项和风险提示。某个 Pinnacle 玩法未开出时，仅跳过该玩法；只要仍有可计算明细，报告保持 `ok` 并标记为 `partial`。

标准化时默认会加载 `config/world_cup_2026_team_aliases.json`，只用于 2026 年世界杯国家队/地区队别名匹配。若需要自定义国家队别名，可在 `normalize` 命令中传入 `--team-aliases path/to/aliases.json`。俱乐部队名别名不在第一版范围内。

正式 EV 计算只接受官方竞彩与 Pinnacle 快照：竞彩源必须是 `sporttery` 或 `sporttery_browser`，国际赔率源必须是 `pinnacle` 或 `pinnacle_browser`。第三方转引页、预测市场或其他数据源只能人工参考，不能进入计算。

Pinnacle 亚洲让球盘不能直接对比竞彩让球胜平负；Pinnacle 大小球盘也不能直接对比竞彩总进球数。只有数学定义完全一致的三项让球盘或精确/分档总进球数市场才会进入 EV 计算。

半全场回测需要赛果文件包含半场比分。缺少半场比分时，相关投注会保持未结算，不会进入 ROI 分母。

## 回测

回测使用历史 EV 报告和通用赛果文件：

```powershell
python -m sporttery_ev_analyzer.cli backtest `
  --reports-dir data/analysis `
  --results data/raw/match_results.json `
  --start-after 2026-07-04T00:00:00+08:00 `
  --start-before 2026-07-08T00:00:00+08:00 `
  --json-output data/analysis/backtest.json `
  --md-output data/analysis/backtest.md
```

默认回测阈值包含 `0`、`-2.5%`、`-5%`。其中 `EV >= 0` 是真实正 EV 口径，负阈值只用于观察。

运行回测前，先补齐 `data/raw/match_results.json`。每条赛果应包含带时区的 `startTime`，避免同队重赛错配。赛果缺失或半全场缺半场比分时，报告会在覆盖摘要里列出未结算原因。

## 设计原则

- **可复核**：保留原始数据、时间戳、来源和分析结果
- **可重复**：核心计算由确定性代码完成，不依赖临场主观判断
- **低频稳健**：优先使用低频、真实浏览器或授权 API 获取数据
- **人工决策**：工具只生成分析结果，不替用户做投注决定
- **风险优先**：数据过期、赛事匹配失败或页面异常时，不输出误导性结论

## 不做什么

- 不自动下注
- 不提交订单
- 不联系彩店
- 不绕过验证码、登录、地域或访问限制
- 不做高频抓取
- 不推算或强行合并缺失、不等价的玩法；部分报告必须显式提示人工复核

## 风险说明

赔率数据高度依赖时间，分析结果只代表当次数据快照下的数学判断。

本项目不是投注技巧保证，也不是收益承诺。任何实际投注行为都应由用户基于最新数据、销售状态和个人风险承受能力自行决定。
