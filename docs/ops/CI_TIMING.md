# CI 耗时 band 的重标定流程

`backend/scripts/ci_timing.py` 里那个 `NOISE_RATIO` 是「单轮耗时能支持什么主张」的边界，不是性能预算。
它唯一的作用是挡住「这次改动让 CI 变快/变慢了」这类从一轮数据得出的结论。

**这份流程的核心是一条纪律：重标定只在攒够样本时做，不在每一次新观测时做。**
看到一个更高的新值就把 band 往上挪，等于把阈值改成「永远不报警」。

## 1 采什么（口径先钉死，否则数不可比）

| 项 | 规定 | 为什么 |
|---|---|---|
| job | `backend-tests` | 它是瓶颈 job，波动最明显；换 job 等于换总体 |
| 步 | `Run backend tests with coverage` 的 pytest 秒数 | job 总耗时含装依赖/缓存，与套件无关 |
| 结论 | 只取**绿**的 run | 红的 run 可能提前退出，耗时没有意义 |
| 分支 | 只取 `main` | PR run 与 main run 的机器池、缓存不同 |
| 归一化 | **秒 / 1000 元素** | 套件在长大（7046 → 7053 → 7063），原始秒不可比 |
| 镜像窗口 | `ubuntu-latest` 大版本变更后**重新开窗** | 换机器等于换总体 |
| 本地 vs CI | **分开采、分开算，永不混** | 实测本地中位数是 CI 的 1.73 倍 |

元素数取 `<testcase>` 元素个数，**不要用 suite 的 `tests` 属性**——后者含 subtest（`9666` ≠ `7063`），
`backend/scripts/verdict.py` 每次都会把这两个数一起打出来。CI 日志里没有元素数，用
`passed + skipped` 得：每个 `<testcase>` 要么通过要么跳过，subtest 不计元素。
⚠️ 只抄 `7029 passed` 那一列当分母会漏掉 17 个 skip，**同一张表里两种分母混用看不出来**（本轮就是这么错的，见附录 A）。

## 2 怎么采

CI（把最近的成功 run 连日志一起抓）：

```bash
cd "D:/Github/Prediction Market Reality Filter"
gh api "repos/monkeydjl/Prediction-Market-Reality-Filter/actions/runs?branch=main&status=success&per_page=20" \
  --jq '.workflow_runs[] | "\(.id) \(.head_sha[0:7]) \(.created_at[0:10])"'

# 对每个 run id：
gh run view <id> --log | grep -E "passed,[^=]*in [0-9.]+s" | tail -1
#   → 7046 passed, 17 skipped, 3 warnings in 449.00s   ⇒ 元素 = 7046 + 17，秒 = 449.00
```

本地（元素数从 junit 数，秒从同一文件读）：

```bash
cd backend && ../.venv/Scripts/python.exe -m pytest -p no:cacheprovider --junitxml=../.workbuddy/tmp/j.xml -q
../.venv/Scripts/python.exe -c "
import xml.etree.ElementTree as ET
root = ET.parse('../.workbuddy/tmp/j.xml').getroot()
print(len(list(root.iter('testcase'))), root[0].get('time'))"
#   → 7063 724.495        （元素数、pytest 秒数）
```

**别用 `-q` summary 那一行取本地耗时**：`[safe-delete]` 会把 summary 吞掉、`RAW_EXIT=1` 看着像失败。
junit 里 `root[0]` 就是 pytest 自己那个 suite，它的 `time` 是同一段耗时：实测 summary `724.61` vs junit
`724.495`，差 0.1 s 量级。

## 3 怎么算

```bash
cd backend && ../.venv/Scripts/python.exe scripts/ci_timing.py 61.14 41.74 62.73 60.07 63.57 52.29
# 传归一化后的 s/1000 元素；命令打印 min/median/max/spread 与一句 verdict
```

- `spread = max / min`（归一化后）
- **`band = ceil(spread × 1.05, 0.05)`**：留 5% 余量，向上取到 0.05 的整数倍
- 这条公式能复现现值：3 轮时 spread = 1.503 → ×1.05 = 1.578 → **1.60**（与代码里的 `NOISE_RATIO` 一致）
- 5 轮时 spread = 1.523 → ×1.05 = 1.599 → **仍然是 1.60**：加样本没把 band 推上去，这是它稳健的证据
- 6 轮时同上（新样本不影响 min/max，比值不动）

**分母换了，结论不一定换**：上面这些值从 `passed` 换成 `passed + skipped` 后，spread 从 1.519 变 1.523，
band 仍是 1.60。**别因此觉得口径无所谓**——它抹掉的是结论的可复核性，不是结论本身；换个套件规模（skip 占比更高）就会变真。

## 4 什么时候做

| 情形 | 动作 |
|---|---|
| 当前窗口 `n < 8` | **只记录，不改常量** |
| `n ≥ 8` | 按 §3 重算；结果与现值差 < 0.05 就**不值得改** |
| 守卫触发（`is_noise` 对真实观测报了 signal，即 spread 越过 band） | **攒样本**，不是立刻调 band；调之前先确认不是真回归（看是否伴随用例数变化、依赖变化） |
| `ubuntu-latest` 换大版本 / 套件并行化 / 换 mock 策略 | **窗口作废**，重新开窗，旧样本不再参与 |

## 5 怎么落地（三处一起改，缺一处就不一致）

1. `scripts/ci_timing.py` 的 `NOISE_RATIO`；
2. `tests/test_ci_timing.py` 里 `ObservedNoiseTests.OBSERVED`（新窗口的代表样本）；
3. `scripts/ci_timing.py` 的 docstring：三行表（现在写的是 `ecd294e`/`52bf44f`/`0afce5b` 的 `passed` 数）
   加上「One band, one population」「spread is a property of the runner」两段。

⚠️ docstring 第 3 处和本文档附录 A 记的是**同一批 run 的不同列**（`passed` vs 元素）。改窗口时要么两列都写，
要么把 docstring 也换成元素数——**只改一处会留下两个互不相等的「同一轮」**。

然后 `ruff check .` + `pytest tests/test_ci_timing.py`；只动注释/常量时报告 `+N/−M` 并确认删除数只在常量行。

## 6 禁止

- **单点调**：看到一个新高就挪 band。
- **混人口**：把本地数塞进 CI 那组（会报 2.6× 的假信号，已实测）。
- **为结论调阈值**：先有「变快」的结论、再回头收紧 band 让它成立。
- **当性能预算用**：band 不测尾部、不测绝对值，也不告诉你「够不够快」。

## 附录 A CI 窗口（2026-11-28 → 11-29，n = 6）

| run | headSha | passed | skipped | 元素 | pytest s | s / 1000 元素 |
|---|---|---|---|---|---|---|
| 46142259318 | ecd294e | 7029 | 17 | 7046 | 430.78 | 61.14 |
| 46166026337 | 52bf44f | 7036 | 17 | 7053 | 294.36 | 41.74 |
| 46268662835 | 0afce5b | 7036 | 17 | 7053 | 442.46 | 62.73 |
| 46275119148 | ec09a28 | 7046 | 17 | 7063 | 424.31 | 60.07 |
| 46277388156 | bfd5c36 | 7046 | 17 | 7063 | 449.00 | 63.57 |
| 46281362808 | d630d4b | 7046 | 17 | 7063 | 369.29 | 52.29 |

`spread = 63.57 / 41.74 = 1.523` → ×1.05 = 1.599 → **band = 1.60，与现值相同 ⇒ 本轮不改**。
n = 6 < 8，按 §4 本来也不够格重标定。

**加样本不一定动比值**：第 6 轮（`d630d4b`，369.29 s）落在中位数附近，`spread` 一点没变——min 仍是
`52bf44f` 的 41.74。所以「新样本进来了」和「band 该动了」是两件事，前者不蕴含后者。

**两列为什么都在**：`ci_timing.py` 的 docstring 表格写的是 `7029 / 7036 / 7036`，那是 pytest 打印的
`passed` 数，不是元素数。同一批 run 的元素数分别是 `7046 / 7053 / 7053`，差的就是那 17 个 skip。
两者都能看到时，别把两列当同一列用；只抄 `passed` 的一方在这里看不出错，因为比值几乎不变。

## 附录 B 本地窗口（2026-11-29 → 11-30，n = 7）

| 元素 | pytest s | s / 1000 元素 |
|---|---|---|
| 7053 | 680.38 | 96.47 |
| 7063 | 764.57 | 108.25 |
| 7063 | 763.21 | 108.06 |
| 7063 | 724.61 | 102.59 |
| 7068 | 667.62 | 94.46 |
| 7074 | 721.92 | 102.05 |
| 7074 | 690.34 | 97.59 |

`spread = 108.25 / 94.46 = 1.146`。若给本地单独定 band 会是 **1.25**。

⚠️ **n = 7，再来一轮就到 §4 的门槛。** 到 8 之后不是「自动重标定」，是「允许考虑」：先按 §3 重算，
若结果与现值差 < 0.05 就不改。本地七轮的 spread 是 **1.146**，CI 六轮是 **1.523** —— 两者差 **33%**，
这就是它们不能共用一个分母的原因。

⚠️ 加第 5 行就动了比值（`1.122 → 1.146`）：它刷新了 **min**。第 6、7 行（102.05、97.59）落在中位数
附近，比值**一点没动** —— 同一个动作（加一行），一次动、两次不动，取决于落点。这正说明本地窗口比
CI 窗口更容易被单个样本拉动：同一个套件在同一台机器上 94.46 到 108.25，**14.6% 的跨度里没有一行
代码影响耗时**。CI 那边六轮到 1.523，min 从第一轮起就没动过。

**已知限制**：目前只有一个常量，两处共用 1.60 —— 对本地是**过宽**的（真实 1.15 被 1.60 盖住，
本地 40% 的真回归也判不出）。这是有意的：被守的是「CI 变快了」那种主张，不是本机速度。
将来若要守本地，得先攒 n ≥ 8 的本地样本，再引入第二个常量——那意味着 `is_noise` 要显式接收总体，
不是再多一个默认参数。
