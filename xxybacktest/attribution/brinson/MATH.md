# Brinson 归因的数学推导

这份文档只讲公式，不讲解怎么用。目标是回答四个问题：

1. **本项目的口径是 BF（Brinson–Fachler），不是 BHB**，两者的区别在哪、为什么选 BF；
2. Brinson 到底把收益拆成了什么，为什么拆得开；
3. 「总资产口径」为什么不引入新算法，只是 Brinson 恒等式的一个变形；
4. 多期为什么要做连接，两种口径为什么必须用不同的连接系数。

对应代码：`brinson/calc.py`。每个公式都标了它在代码里的落点（见第 8 节）。

---

## 0. 结论先行

### 0.1 本项目用的是 BF

设 $R_P$ 为组合收益、$R_B$ 为基准收益，$W^p_i,W^b_i$ 为组合与基准在行业 $i$ 上的权重，$R^p_i,R^b_i$ 为对应的行业收益率。**单期 BF 的恒等式**是

$$
R_P-R_B=\sum_i\Delta W_i\left(R^b_i-R_B\right)+R_B\sum_i\Delta W_i+\sum_iW^p_i\left(R^p_i-R^b_i\right) \qquad\text{(0.1)}
$$

三项依次是：**配置**（权重偏离，按“相对基准总收益”计价）、**现金**（少持/多持现金的机会成本）、**选择**（行业内选股）。

BHB 的形式只差第一项：

$$
R_P-R_B=\sum_i\Delta W_i\,R^b_i+\sum_iW^p_i\left(R^p_i-R^b_i\right) \qquad\text{(0.2)}
$$

两者关系是恒等的（3.3 节证明）：

$$
\underbrace{\sum_i\Delta W_i\left(R^b_i-R_B\right)}_{\text{BF 配置}}+\underbrace{R_B\sum_i\Delta W_i}_{\text{现金}}=\underbrace{\sum_i\Delta W_i\,R^b_i}_{\text{BHB 配置}} \qquad\text{(0.3)}
$$

**合计完全相同，只是“现金少持的那一块”单独摆出来还是摊进各行业。** 本项目选 BF，理由见 3.3 节。

### 0.2 总资产口径只是同一条式子移项

**主动管理口径**用的就是式 (0.1)：分解的对象是超额 $R_P-R_B$。

**总资产口径**只是在两边同加 $R_B$：

$$
R_P=R_B+\Bigl[\text{配置}+\text{现金}+\text{选择}\Bigr] \qquad\text{(0.4)}
$$

这里没有新公式、没有新假设、也没有新数据。所谓「总资产口径」，本质就是**不把 $R_B$ 减掉，而是把它显式留成一段**。

### 0.3 一个必须记住的落点

单期这样做是平凡的，多期（复利连接）之后，两段必须用**两套不同的连接系数**才能闭合，因为常用的 GRAP 系数是为「差」设计的。这是 5.3 节的正文。

> **口径一致性**：报告页（8 张图）和 `summary()` 的收益分解树用的是**同一个** `method`，默认 `"BF"`。早期版本报告页固定 BF、而入口默认 BHB，同一份结果会出现两套数字，现已统一。

---

## 1. 符号

### 1.1 索引与集合

| 符号 | 含义 |
|---|---|
| $t$ | 交易日，$t=1,\dots,T$ |
| $i$ | 行业，$i=1,\dots,K$；申万一级 31 个，加「未分类」共 32 个 |
| $j$ | 股票 |
| $G_i$ | 行业 $i$ 的成分股集合 |

集合 $\{G_i\}$ 必须是完备划分：每只股票属于且仅属于一个行业。

### 1.2 输入量（每天一份）

| 符号 | 形状 | 含义 |
|---|---|---|
| $w^p_{j,t}$ | $(n,)$ | 组合在股票 $j$ 上的权重，按收盘市值占组合净值的比例。含现金时 $\sum_j w^p_{j,t}<1$ |
| $w^b_{j,t}$ | $(n,)$ | 基准在股票 $j$ 上的权重，$\sum_j w^b_{j,t}=1$ |
| $r_{j,t}$ | $(n,)$ | 股票 $j$ 在 $t$ 日的收益率。组合与基准共用同一份，不允许 NaN，停牌记 0 |
| $c_t$ | 标量 | 现金权重 $c_t=1-\sum_j w^p_{j,t}$，其收益记 0 |

### 1.3 派生的行业量

行业权重，形状 $(K,)$：

$$
W^p_{i,t}=\sum_{j\in G_i} w^p_{j,t} \qquad\text{(1.1a)}
$$

$$
W^b_{i,t}=\sum_{j\in G_i} w^b_{j,t} \qquad\text{(1.1b)}
$$

行业内的加权收益率。注意分母是行业权重而不是 1：

$$
R^p_{i,t}=\frac{1}{W^p_{i,t}}\sum_{j\in G_i} w^p_{j,t}\,r_{j,t} \qquad\text{(1.2a)}
$$

$$
R^b_{i,t}=\frac{1}{W^b_{i,t}}\sum_{j\in G_i} w^b_{j,t}\,r_{j,t} \qquad\text{(1.2b)}
$$

$W^p_{i,t}=0$（组合没持有该行业）时 $R^p_{i,t}$ 无定义，记 NaN。

### 1.4 总量

$$
R_{P,t}=\sum_i W^p_{i,t}R^p_{i,t} \qquad\text{(1.3a)}
$$

$$
R_{B,t}=\sum_i W^b_{i,t}R^b_{i,t} \qquad\text{(1.3b)}
$$

$R_{P,t}$ 是组合当日收益。现金部分贡献 0，这一点已经由 $\sum_j w^p_j<1$ 体现，不需要额外加项。

### 1.5 累计净值

$$
V_t=\prod_{s\le t}(1+R_{P,s}),\qquad B_t=\prod_{s\le t}(1+R_{B,s}),\qquad V_0=B_0=1 \qquad\text{(1.4)}
$$

区间累计组合收益是 $V_T-1$，累计基准收益是 $B_T-1$，累计超额是 $E=V_T-B_T$。

$E$ 是**净值差**（组合净值减基准净值），不是收益率之差。它的量纲是「每 1 元初始资金的超额盈亏」。

---

## 2. 从个股到行业：聚合是恒等的

这一步没有任何近似，只是把求和换了个顺序。

$$
\sum_j w^p_{j,t}r_{j,t}=\sum_i\sum_{j\in G_i} w^p_{j,t}r_{j,t}=\sum_i W^p_{i,t}R^p_{i,t}=R_{P,t} \qquad\text{(2.1)}
$$

用到的只有 $\{G_i\}$ 是完备划分。这就是代码里要求「$G$ 每行必须恰好一个 1」的原因：少一个 1 就有股票的收益凭空消失，多一个 1 就重复计。没有行业的股票（新股、ETF）必须显式放进「未分类」列，而不是留空。

---

## 3. 单期分解

### 3.1 共同的出发点

记权重偏离和收益偏离：

$$
\Delta W_i=W^p_i-W^b_i,\qquad \Delta R_i=R^p_i-R^b_i \qquad\text{(3.1)}
$$

由 (1.3a)、(1.3b)，把 $W^p_i$ 写成 $W^b_i+\Delta W_i$、把 $R^p_i$ 写成 $R^b_i+\Delta R_i$：

$$
\begin{aligned}
R_P-R_B
&=\sum_i W^p_iR^p_i-\sum_i W^b_iR^b_i\\
&=\sum_i\Bigl(W^b_i+\Delta W_i\Bigr)\Bigl(R^b_i+\Delta R_i\Bigr)-\sum_i W^b_iR^b_i\\
&=\sum_i\Bigl(\Delta W_iR^b_i+W^b_i\Delta R_i+\Delta W_i\Delta R_i\Bigr)
\end{aligned}
\qquad\text{(3.2)}
$$

这一步是 BHB 与 BF **共用**的：都把超额拆成「权重偏离 × 基准收益」「基准权重 × 收益偏离」「两者同时偏离」这三块。差别只在接下来怎么给第一块定价。

**注意** (3.2) 的成立**不要求** $\sum_i\Delta W_i=0$。推导中 $\sum_i W^p_iR^b_i$ 与 $\sum_iW^b_iR^b_i+\sum_i\Delta W_iR^b_i$ 自动相等，与现金无关。

### 3.2 BF：配置按「相对基准总收益」计价，现金单列

BF 把 (3.2) 的第一块 $\Delta W_iR^b_i$ 改写为

$$
\Delta W_iR^b_i=\Delta W_i\left(R^b_i-R_B\right)+\Delta W_iR_B \qquad\text{(3.3)}
$$

对 $i$ 求和后，第二项 $\sum_i\Delta W_iR_B=R_B\sum_i\Delta W_i$ 与行业无关，是一个**全局的现金项**。于是三个效应定义为

$$
\begin{aligned}
A_i &= \Delta W_i\left(R^b_i-R_B\right) & \text{配置：超配的行业相对基准多赚/少赚}\\
\text{cash} &= R_B\sum_i\Delta W_i & \text{现金：少持的仓位按基准收益计的机会成本}\\
S_i &= W^p_i\Delta R_i & \text{选择：行业内选股，按组合权重计}
\end{aligned}
\qquad\text{(3.4)}
$$

三者合计就是式 (0.1)：

$$
\sum_i A_i+\text{cash}+\sum_i S_i=R_P-R_B \qquad\text{(3.5)}
$$

**关于 $S_i$ 的写法**：代码里把它拆成两项

$$
S_i=\underbrace{W^b_i\Delta R_i}_{\texttt{sel}}+\underbrace{\Delta W_i\Delta R_i}_{\texttt{inter}} \qquad\text{(3.6)}
$$

两者的**连接系数相同**（见 4.2），所以相加就是 $W^p_i\Delta R_i$。这也解释了为什么 BF 在报表里只出现「配置 / 现金 / 选择」三行，没有单独的「交互」行——交互在 BF 里被吸收进选择，这正是 BF 的标准写法。

### 3.3 选 BF 而不用 BHB 的理由

BHB 的配置项就是把第一块原样保留：

$$
A_i^{\mathrm{BHB}}=\Delta W_i\,R^b_i \qquad\text{(3.7)}
$$

由 (3.3) 逐行业成立，两边对 $i$ 求和即得

$$
\sum_i A_i^{\mathrm{BF}}+R_B\sum_i\Delta W_i=\sum_i A_i^{\mathrm{BHB}} \qquad\text{(3.8)}
$$

所以 **BF 不是另一种算法，只是把 BHB 的配置项拆成「行业内相对配置」加「现金的机会成本」**。这一点在本项目实测过：同一批持仓，BF 的配置 $-0.6813\%$、现金 $-0.2135\%$，BHB 的配置 $-0.8948\%$、现金 $0$，两者相加差 $0.00\times10^{0}$。

为什么选 BF：

| | BHB | BF |
|---|---|---|
| 组合 30% 现金、市场上涨 5% | 配置项无端变成负数，说不清来路 | 明确记成「现金少赚了 $0.3\times5\%$」 |
| 组合满仓（$\sum\Delta W_i=0$） | 两式完全相同 | 两式完全相同 |
| 与 Barra/Axioma 的绝对归因对接 | 现金混在配置里 | 现金独立，能直接对上「择时」这一项 |

本项目持仓常态带现金（两腿策略约 3%），选 BF 后「配置」只反映行业观点，「现金」只反映仓位，两者不互相污染。

### 3.4 边界处理

组合没持有的行业（$W^p_i=0$）时 $R^p_i$ 无定义。代码的处理是令 $R^p_i\leftarrow R^b_i$（`calc.py:58`），此时 $\Delta R_i=0$，该行业的 $S_i=0$，只剩配置项。

这是唯一不引入偏差的补法：你没有这个行业，就不存在「行业内选股」。

---

## 4. 多期连接：为什么不能直接相加

### 4.1 问题

$$
\prod_{t=1}^{T}(1+R_{P,t})-\prod_{t=1}^{T}(1+R_{B,t})\neq\sum_{t=1}^{T}\left(R_{P,t}-R_{B,t}\right) \qquad\text{(4.1)}
$$

差值就是交叉项。举例：两天，组合 $+10\%$、$-10\%$，基准两天都是 $0$。逐日超额之和是 $+10\%$，而实际累计是 $0.99\times1-1=-1\%$。差 11 个百分点，全是复利。

所以单期效应不能直接累加，必须给每天一个**连接系数**。

### 4.2 GRAP 系数及其证明

GRAP（GRap Attrition Procedure）的系数是

$$
c_t=V_{t-1}\cdot\frac{B_T}{B_t} \qquad\text{(4.2)}
$$

含义：第 $t$ 天的效应，先按**到 $t$ 天之前的组合净值**放大，再按 **$t$ 天之后的基准净值增长**折算。

证明它对「差」是精确的：

$$
\begin{aligned}
c_t\left(R_{P,t}-R_{B,t}\right)
&=V_{t-1}\frac{B_T}{B_t}\left[(1+R_{P,t})-(1+R_{B,t})\right]\\
&=B_T\left[\frac{V_{t-1}(1+R_{P,t})}{B_t}-\frac{V_{t-1}(1+R_{B,t})}{B_t}\right]\\
&=B_T\left[\frac{V_t}{B_t}-\frac{V_{t-1}}{B_{t-1}}\right]
\end{aligned}
\qquad\text{(4.3)}
$$

最后一步用了 $B_t=B_{t-1}(1+R_{B,t})$，即 $V_{t-1}/B_{t-1}=V_{t-1}(1+R_{B,t})/B_t$。

对 $t$ 求和，中间项全部相消（telescoping）：

$$
\sum_{t=1}^{T}c_t\left(R_{P,t}-R_{B,t}\right)=B_T\left[\frac{V_T}{B_T}-1\right]=V_T-B_T=E \qquad\text{(4.4)}
$$

严格等于累计超额，没有残差。这就是代码里 `link_grap` 的 `gap` 能到 $10^{-16}$ 量级的原因：它不是数值拟合，是恒等式。

把 $c_t$ 乘到每天的三个效应上再求和：

$$
\tilde A=\sum_t c_tA_t,\qquad \tilde S=\sum_t c_t\left(\texttt{sel}_t+\texttt{inter}_t\right),\qquad \widetilde{\text{cash}}=\sum_t c_t\,\text{cash}_t \qquad\text{(4.5)}
$$

由 (3.5) 与 (4.4) 直接得 $\tilde A+\tilde S+\widetilde{\text{cash}}=E$。

GRAP 有一个必须告知使用者的性质：$c_t$ 依赖 $B_T$，所以**区间终点一变，前面每一天的分项都会跟着变**，尽管合计始终等于 $E$。这不是 bug，是复利连接的必然结果。

---

## 5. 总资产口径

### 5.1 定义

由 (3.5)，把 $R_B$ 移到右边：

$$
R_{P,t}=R_{B,t}+\Bigl[\textstyle\sum_iA_i+\text{cash}+\sum_iS_i\Bigr] \qquad\text{(5.1)}
$$

**单期完全平凡**：三个效应一个数都不用改，只是从 0 起算改成从 $R_{B,t}$ 起算。

### 5.2 单期：BF 下有个特别干净的结论

把 $R_{B,t}=\sum_iW^b_iR^b_i$ 代入 (5.1)，并展开 BF 的三项：

$$
R_{P,t}=\sum_iW^b_iR^b_i+\sum_i\Delta W_i\left(R^b_i-R_B\right)+R_B\sum_i\Delta W_i+\sum_iW^p_i\left(R^p_i-R^b_i\right) \qquad\text{(5.2)}
$$

**前三个求和项恰好等于「我按自己的行业权重、拿行业基准收益」的那个数**：

$$
\sum_iW^b_iR^b_i+\sum_i\Delta W_i\left(R^b_i-R_B\right)+R_B\sum_i\Delta W_i=\sum_i\left(W^b_i+\Delta W_i\right)R^b_i=\sum_iW^p_iR^b_i \qquad\text{(5.3)}
$$

因为两个 $R_B\sum_i\Delta W_i$ 一正一负正好抵消。于是 (5.2) 立刻退化成两段：

$$
R_{P,t}=\underbrace{\sum_iW^p_iR^b_i}_{\text{行业配置(绝对)}}+\underbrace{\sum_iW^p_i\left(R^p_i-R^b_i\right)}_{\text{行业内选股}} \qquad\text{(5.4)}
$$

这就是 Barra/Axioma 的标准绝对归因写法，两项相加严格等于组合收益：

$$
\sum_iW^p_iR^b_i+\sum_iW^p_i\left(R^p_i-R^b_i\right)=\sum_iW^p_iR^p_i=R_{P,t} \qquad\text{(5.5)}
$$

**这是 BF 相对 BHB 的一个额外好处**：BF 的三段（基准段 + 配置 + 现金）在数学上就是「行业绝对配置」的加法分解，所以报告里那五根柱子可以直接读成

```
基准段 + 配置 + 现金  =  行业配置(绝对,我押的行业本身涨了多少)
选择                 =  行业内选股(我挑的股票比行业多赚/少赚)
两者相加             =  组合收益
```

而 BHB 下基准段 + 配置也等于 $\sum_iW^p_iR^b_i$（现金项为 0），结论一样，只是少一根「现金」柱。

**必须承认的一点**：无论哪种摆法，「配置」这个标签都离不开 $R^b$。因为「配置」的定义就是「和基准不一样所带来的」，没有基准就没有配置这个概念。所以在带「配置/选择」字样的任何分解里，$R_B$ 都会出现：它可能以「基准段」出现，也可能被并进「配置（绝对）」里，但不会消失。

**唯一能让基准彻底消失的分解**是逐行业给绝对贡献 $\sum_iW^p_iR^p_i$，那得到的是「每个行业对组合收益的贡献」，已经是纯粹的行业贡献表，不再有配置/选择之分。

### 5.3 多期：两段必须用两套系数

这是整份文档最需要看清的地方。

由 (5.1)，多期要成立就需要一个系数序列 $g_t$ 满足

$$
\sum_t g_t\left(R_{B,t}+A_t+\text{cash}_t+S_t\right)=\sum_t g_tR_{P,t}=V_T-1 \qquad\text{(5.6)}
$$

**如果对四项都用 GRAP 的 $c_t$ 会怎样？**

$\sum_t c_t(A_t+\text{cash}_t+S_t)=E$ 是成立的，见 (4.4)。问题出在基准段：

$$
\sum_t c_tR_{B,t}=\sum_t V_{t-1}\frac{B_T}{B_t}R_{B,t} \qquad\text{(5.7)}
$$

这个和式**没有 telescoping 结构**，因为分子的前置因子是 $V$ 而不是 $B$，所以它不等于 $B_T-1$。于是 $\sum_t c_tR_{B,t}+E\neq V_T-1$。

实测 120 天差 $2\times10^{-3}$ 量级，对账直接报错。<br>
两期反例可以直接看出来。取 $T=2$，则 $c_1=1+R_{B,2}$、$c_2=1+R_{P,1}$：

$$
\sum_t c_tR_{P,t}=R_{P,1}+R_{P,2}+R_{B,2}R_{P,1}+R_{P,1}R_{P,2} \qquad\text{(5.8)}
$$

而目标是 $R_{P,1}+R_{P,2}+R_{P,1}R_{P,2}$。**多出一项 $R_{B,2}R_{P,1}$**，意思是「把第一天的组合收益按第二天的基准又涨了一次」。

**方案 A（当前实现）：基准段用基准自己的 Cariño 系数**

Cariño 系数是对数线性化：

$$
\beta_t=\lambda_B\cdot\frac{\ln(1+R_{B,t})}{R_{B,t}} \qquad\text{(5.9a)}
$$

$$
\lambda_B=\frac{B_T-1}{\sum_s\ln(1+R_{B,s})} \qquad\text{(5.9b)}
$$

$R_{B,t}\to0$ 时按极限取 $\beta_t=\lambda_B$。验证：

$$
\sum_t\beta_tR_{B,t}=\lambda_B\sum_t\ln(1+R_{B,t})=\lambda_B\ln B_T=B_T-1 \qquad\text{(5.10)}
$$

因为 $\lambda_B\ln B_T=(B_T-1)\cdot\ln B_T/\ln B_T=B_T-1$。所以基准段严格等于**基准自己的累计收益**。

再叠加主动段（用 GRAP 的 $c_t$ 算出的 $E$）：

$$
\left(B_T-1\right)+E=\left(B_T-1\right)+\left(V_T-B_T\right)=V_T-1 \qquad\text{(5.11)}
$$

闭合，无残差。而且**配置、现金、选择在切换口径时完全不变**，因为主动段直接沿用了主动口径的结果。

代价要说清楚：基准段用 $\beta_t$、主动段用 $c_t$，这是两套系数，所以「基准段加配置加选择」不是一个统一尺度下的线性分解，只是**合计闭合**。它的好处是口径切换时只多出一段柱子，不会让人怀疑「配置怎么变了」。

**代价之一是 5.2 的那条等式在多期会失效，这点要在报表上写清楚。** (5.4) 的第一项 $\sum_iW^p_iR^b_i$ 若按「真的用我的行业权重去持行业基准、每天再平衡」复利起来，累计收益记为 $C$，那么在方案 A 下

$$
\Bigl[\text{bench}\Bigr]+\Bigl[\text{alloc}\Bigr]+\Bigl[\text{cash}\Bigr]\neq C \qquad\text{(5.11a)}
$$

差额随区间变长、涨跌幅变大而增大。合成数据（32 行业、300 只、日波动 1.8%、基准满仓、组合带 3% 现金）实测：

| 区间 | 组合累计 | $\left[\text{bench+alloc+cash}\right]-C$ |
|---|---|---|
| 250 天 | $+11.8\%$ | $-3.3\times10^{-5}$（$-0.003$ pp） |
| 1500 天 | $+69.2\%$ | $-5.9\times10^{-5}$（$-0.006$ pp） |
| 1500 天（慢牛） | $+25.2\%$ | $+6.1\times10^{-4}$（$+0.06$ pp） |

顺带一提：方案 B 的四项同尺度写法看着更「正」，但它给出的 $\sum_tg_t\sum_iW^p_iR^b_i$ 与 $C$ 的差反而更大（同一组数据最高 $8.9\times10^{-3}$，即 $0.89$ pp）。所以方案 A 不只是为了数字稳定，**它对这个「绝对配置」量的逼近还更准**。

结论写进报表口径说明：**单期严格成立，多期是 $0.1$ pp 以内的近似**。不要在多期的图下面声称「相加恰好等于」。

**方案 B（更纯粹，但数字会跳）：四项统一用组合的 Cariño 系数**

$$
g_t=\lambda_P\cdot\frac{\ln(1+R_{P,t})}{R_{P,t}} \qquad\text{(5.12a)}
$$

$$
\lambda_P=\frac{V_T-1}{\sum_s\ln(1+R_{P,s})} \qquad\text{(5.12b)}
$$

由 (5.10) 同理，$\sum_tg_tR_{P,t}=V_T-1$。再代入 (5.1)：

$$
\sum_tg_tR_{B,t}+\sum_tg_tA_t+\sum_tg_t\,\text{cash}_t+\sum_tg_tS_t=\sum_tg_tR_{P,t}=V_T-1 \qquad\text{(5.13)}
$$

一套系数、四项同尺度，每项都是「对组合累计收益的贡献」，这是文献里标准的绝对归因做法。但 $g_t\neq c_t$，所以「配置」这个数在总资产口径下会变成另一个值，切换口径时会看到配置数字跳动。

**当前代码用方案 A**（`link_grap_total`），理由就是稳定：切换口径时只多一段基准，其余不动。

### 5.4 分行业的正确性

(5.10) 和 (5.13) 都是对全行业求和的等式。逐行业保留时，行业 $i$ 的基准段是

$$
\mathrm{bench}_i=\sum_t\beta_t\,W^b_{i,t}R^b_{i,t} \qquad\text{(5.14)}
$$

这一项之和等于 $B_T-1$，但**单项不等于「行业 $i$ 的累计基准收益」**，因为 Cariño 系数按天摊平，不是按行业。只有当某个行业独占整个基准时两者才相等。

所以分行业图上读的是「该行业对基准段贡献了多少个百分点」，不是「该行业自己涨了多少」。

---

## 6. 数值示例

用两腿策略 2020-07-02 到 2020-12-31 的真实结果（半年，约 125 个交易日）：

| 量 | 数值 | 说明 |
|---|---:|---|
| $R_B$ 累计（重建基准） | $+24.08\%$ | 沪深300 指数同期实际 $+20.19\%$，差 3.9pp 来自成分股权重与月内漂移 |
| 配置（BF） | $+7.32\%$ | 策略低估值高股息，超配的行业这段跑赢 |
| 现金（BF） | 约 $0\%$ | 这段平均现金很低 |
| 选择（$S$） | $-28.99\%$ | 行业内选股，小盘腿这段拖累明显 |
| $E$ 累计超额 | $-21.67\%$ | 等于 $7.32-28.99$，也等于 $V_T-B_T$ |
| $V_T-1$ 组合累计 | $+2.41\%$ | 等于 $24.08+7.32-28.99$ |

主动管理口径：

$$
-21.67\%=7.32\%+(-28.99\%)
$$

总资产口径（三段式，前段相加 = 行业绝对配置）：

$$
+2.41\%=24.08\%+7.32\%+(-28.99\%)
$$

总资产口径（两段式）：

$$
+2.41\%=31.40\%+(-28.99\%)
$$

其中 $\sum_iW^p_iR^b_i=24.08\%+7.32\%=31.40\%$，正是 (5.3)。

差 0.31pp 的说明：这里的 $V_T-1=2.41\%$ 是**重建持仓收益**（昨收乘当日收益、不含手续费），回测报告的总收益是 $2.1\%$，两者差 0.31pp 是「交易及其他」（成交价与收盘价之差、停牌处理）。这个差不在 Brinson 的分解范围内，属于另一层。

---

## 7. 三个常见误解

**误解一：总资产口径下基准应该是 0。**

基准的**主动贡献**确实是 0，因为基准跟自己比，配置 0、选择 0。非零的是它的**收益水平** $R_B$。

若真把 $R_B$ 去掉，(5.1) 就退化成 (3.5)，得到的是超额收益。也就是说

$$
\left.\text{总资产口径}\right|_{R_B=0}=\text{主动管理口径}
$$

两档下拉会输出同一个数，下拉框本身也就不该存在。

**误解二：基准段那 24% 是「基准送的钱」。**

$\sum_iW^b_iR^b_i$ 的读法是「假如我按基准的行业权重持有，我的行业分布本身能拿到多少」。它的来源是持仓股票的涨跌，不是基准这个指数。基准在这里只提供一个**计价用的行业收益率**。

换成 (5.3) 的写法更好懂：它和「配置 + 现金」加在一起，就是**我按自己的行业权重、拿行业基准收益**的那个数 $\sum_iW^p_iR^b_i$。基准段只是把其中「按基准权重那一份」先摆出来，好让人看出市场给了多少、我的超低配又多拿（少拿）了多少。它与选股能力无关，所以不该记进「选择」，但也不该被丢掉。

**误解三：两段式和三段式是两个不同的结果。**

由 (5.3)(5.4) 它们是同一个数的两种切法，合计都是 $R_P$。区别只在是否把「按基准权重那一份」单独摆一根柱子：三段式多一个信息，能看出市场贡献与配置能力各占多少；两段式少一个争议，图里不出现「基准」二字。

---

## 8. 代码对照

| 公式 | 位置 | 说明 |
|---|---|---|
| (1.1)(1.2) | `calc.py:26` `sector_agg` | $G^\top w$ 与 $G^\top(w\odot r)/W$ |
| (3.4) BF 三项 | `calc.py:64-72` `effects(method="BF")` | `alloc = dW*(Rb-RB)`、`cash_alloc = RB*dW.sum()`、`sel = Wb*(Rp-Rb)`、`inter = dW*(Rp-Rb)` |
| (3.7) BHB | 同上 `method="BHB"` | `alloc = dW*Rb`、`cash_alloc = 0` |
| (3.5) | `calc.py:72` | `gap` 校验三效应 + 现金 = $R_P-R_B$ |
| (4.2)(4.4) | `calc.py:148` `grap_coef`、`calc.py:199` `link_grap` | $c_t=V_{t-1}B_T/B_t$；选择项把 `sel+inter` 合并（式 3.6） |
| (5.9)(5.10) | `calc.py:159` `carino_coef` | $\lambda\ln(1+R)/R$，用于基准段 |
| (5.11) | `calc.py:174` `link_grap_total` | `bench` 用 $\beta_t$ 摊平 $W^bR^b$；`alloc`、`sel`、`cash` 直接沿用 `link_grap` |
| (5.12)(5.13) | 尚未实现 | 方案 B，四项统一用 `carino_coef(RP)` |

`link_frongello`（`calc.py:115`）是另一种连接方式，用递推式让旧效应跟着组合增值。它与本文件的两口径讨论无关，但同样严格闭合；和 GRAP 的差别是分项数字不同、合计相同。

**口径入口**：`attribute(method="BF")` → `run_report(..., method=...)` → `build_inputs(..., method=...)` → `periods.daily_bf(..., method)` → `calc.brinson(..., method)`。报告页与 `summary()` 的分解树共用同一个 `method`，不会一处 BF 一处 BHB。
