# 绩效归因

`from xxybacktest import attribute` —— 一行做完 Barra（波动 / 因子收益）+ Brinson（配置 / 现金 / 选择，BF 口径），
并按需渲染一份可交互 HTML 报告。

```python
from xxybacktest import run_backtest, attribute

ctx = run_backtest(..., benchmark="000300.SH")
att = attribute(ctx)        # notebook 里自动把报告内嵌在下面
att.summary()               # 终端看结论
att.report("x.html")        # 落一份自包含 HTML
```

## 数据不用传路径

`attribute(ctx)` 直接沿用这次回测的 `data_path`（`run_backtest(data_path=...)` 用的那个）。
只有在**没有回测上下文**、或数据放在别处时才需要指定：

| 方式 | 写法 |
| --- | --- |
| 直接传 | `attribute(ctx, data="D:/mydata")` |
| 环境变量 | `XXY_DATA=D:/mydata`（也认框架统一的 `XXYDB_PATH`） |
| 默认 | `./data`，与 `Data.init_db` / 模拟交易模块一致 |

单独对模拟账户做归因时账户就在 `<数据目录>/simulation_results/accounts/` 下，同理不需要额外参数。

## 需要哪些表：分两级，缺了自动降级

| 级别 | 表 | 用途 | 缺了会怎样 |
| --- | --- | --- | --- |
| 基础 | `daily_bar` | 个券日收益（`close × adjust_factor`，除权日不出假跌） | 算不了，报错 |
| 基础 | `index_weight` | 基准的行业权重与基准收益 | 算不了，报错 |
| 基础 | `trading_days` | 对齐持仓日与收益日 | 算不了，报错 |
| 行业 | `stock_industry_component`（申万一级）<br>或 `exposure` 的 31 个行业哑变量 | Brinson 的行业归属 | 配置效应算不了，报错；两张都没有才报 |
| 风险模型 | `exposure` | 因子暴露（波动归因、因子分解） | **自动跳过 Barra，只跑 Brinson** |
| 风险模型 | `factor_return` | 因子收益 | 同上 |
| 风险模型 | `specific_return` | 特异收益（估特异风险） | 同上 |

后三张是商业风险模型数据（对标 Barra CNE5），**开源版不带**。没有它们不影响结论的可用性：

- Brinson 仍然给出 `总收益 = 持仓 + 交易及其他`、`持仓 = 基准 + 主动`、`主动 = 配置 + 现金 + 选择 + 基准口径差`，对账严格成立；
- `summary()` 会在表头写明「口径 Brinson（没有风险模型数据，只拆配置/现金/选择）」；
- notebook 自动显示的是摘要卡片，不是 8 图报告（报告的风险页要用 `exposure`）。

随时可以查当前数据目录缺什么：

```python
from xxybacktest.attribution import check_data
check_data()
```

```
归因数据检查   D:\mydata
--------------------------------------------------------------------------
  [OK  ] daily_bar                  日线行情     2019-01-02 ~ 2026-11-26
  [OK  ] index_weight               指数成分权重   2019-01-02 ~ 2026-11-26
  [OK  ] trading_days               交易日历     1990-01-02 ~ 2027-12-31
  [OK  ] stock_industry_component   申万行业分类   2019-01-02 ~ 2026-11-26
  [缺失] exposure                   因子暴露
  [缺失] factor_return              因子收益
  [缺失] specific_return            特异收益
--------------------------------------------------------------------------
  Brinson(配置/现金/选择)  可以
  Barra(波动/因子分解)    不行
```

## 几个口径上的约定

> 完整数学推导（符号表、BF 与 BHB 的区别、GRAP 的 telescoping 证明、总资产口径为什么必须换一套连接系数、两期反例）见 [`brinson/MATH.md`](brinson/MATH.md)。下面只列结论。

- **口径是 BF（Brinson–Fachler），不是 BHB**。配置效应按「相对基准总收益」计价，现金少持的机会成本单列成「现金配置」，行业内选股把交互并入（`Wp·(Rp−Rb)`）。换成 BHB 只是把配置改成 `(Wp−Wb)·Rb`、现金归 0，两者合计完全相同：`BF配置 + 现金 = BHB配置`。默认是 BF，`attribute(method="BHB")` 可切换，**报告页和分解树用同一个 method**，不会出现一处 BF 一处 BHB。

- **两个「主动收益」不是重复**：Barra 的基于回测真实收益，Brinson 的基于重建持仓（昨收 × 当日收益，不含手续费），差值是交易成本，`summary()` 会分开标注。
- **Brinson 也能看「总资产口径」**：报告顶部的口径下拉同时控制 Barra 和 Brinson。主动管理口径是「配置 + 现金 + 选择 = 组合 − 基准」；总资产口径是「基准收益 + 配置 + 现金 + 选择 = 组合自身的累计收益」，四项用同一组数，只是柱子从 0 起算、多出基准那一段。BF 下前三项相加等于「行业绝对配置」`Σ Wp·Rb`（我押的行业本身涨了多少；单期严格成立，多期经连接后是 0.1 个百分点以内的近似，见 `brinson/MATH.md` 5.3），第四项是行业内选股，所以这两段就是 Barra/Axioma 的绝对归因写法。基准那段按 Cariño 系数摊平（`ln(1+r)/r` 归一），与重建基准的累计收益严格相等；不用 GRAP 系数是因为那套系数为「差」设计，拿去做水平会重复计交叉项。
- **总资产口径的柱顶是持仓收益**（重建组合收益），比报告的总收益少一项「交易及其他」（成交价与收盘价之差、停牌处理），两者不要直接对账。
- **下拉只有一个，放在报告标题栏右侧**，切换时 Brinson 和 Barra 两个区块的图、解读文字、标题后的口径字样一起变；Brinson 汇总柱里最后那根「组合收益」是合计（蓝色），不是第 5 个分项。
- **行业口径会合并**：优先用 `exposure` 的哑变量；它没覆盖的（早期只覆盖约 3600 只、ETF、未上市）用申万表补；申万 2021 改版的老行业名（化工 / 机械 / 医药…）已映射到新名字。
- **缺数据不骗人**：能裁就自动裁到可用起点并给警告，裁不出来就报错说明原因；但因为缺数据而算不出来的部分，绝不用 0 填充凑一份看起来对的报告。

## 缓存与产物

| 东西 | 位置 |
| --- | --- |
| 风险表缓存（首次算约 10s） | `~/.xxybacktest/cache/`，可用 `XXY_ATTRIB_CACHE` 改 |
| 归因报告 | `output/`（相对当前工作目录），`att.save()` 时生成 |

缓存不落在包目录，避免写进 git 仓库 / 别人的 site-packages。
