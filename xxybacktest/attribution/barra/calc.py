"""波动率归因 · 计算层核心。

只吃 numpy 数组,不碰平台数据;输入层(vol_input.py)负责把回测持仓和风险表整理成这里要的数组。

【符号表】n = 股票只数,k = 因子个数(现在是 42 = 10 个风格因子 + 32 个行业因子)
  w  权重        形状 (n,)    每只股票占组合净值的比例,例如 0.03 就是 3%。组合有现金时,w 之和小于 1
  b  基准权重    形状 (n,)    同 w,是基准指数的成分权重
  X  个股暴露    形状 (n, k)  第 i 行第 j 列 = 第 i 只股票在第 j 个因子上的暴露。风格因子是标准化后的数,行业因子是 0 或 1
  F  因子协方差  形状 (k, k)  年化。对角线是各因子自己的方差,其余格子是因子两两之间的协方差
  s  特异风险    形状 (n,)    每只股票特异收益的年化标准差,例如 0.4 就是 40%。缺数据时是 NaN

【相对基准】把 w 换成 w - b,其余完全不变,得到的就是主动风险(跟踪误差)。
  组合有现金时 w - b 之和不是 0(现金相当于对基准低配),现金的暴露按 0 处理。
"""
import numpy as np

SQRT252 = np.sqrt(252)   # 一年按 252 个交易日


def annualize_cov(F_table, fix=True):
    """把平台的协方差表修正成年化协方差。

    参数
      F_table  形状 (k, k)  从平台协方差表读出来的值。平台的算法是 日协方差 × √252。
      fix      True = 再乘一次 √252,得到 日协方差 × 252;False = 原样返回(数据方修了表以后用)。
    为什么要修:波动率(标准差)年化乘 √252,方差和协方差年化乘 252。平台表把协方差按标准差的方式乘了 √252,少乘了一次。
    不修的后果:因子风险被低估约 4 倍,总波动率只有实际的一半左右。
    返回 形状 (k, k) 的年化协方差。数据方修了表以后传 fix=False,否则会乘两次。"""
    return F_table * SQRT252 if fix else F_table


def decompose(w, X, F, s):
    """把一组权重的总波动率,拆成因子部分和特异部分,并算出每个因子的贡献。

    参数
      w  形状 (n,)    权重。可以是组合权重 p、基准权重 b,或者相对基准的权重差 p - b
      X  形状 (n, k)  个股因子暴露,某行有 NaN 表示这只股票缺暴露度
      F  形状 (k, k)  年化因子协方差(先过 annualize_cov)
      s  形状 (n,)    个股特异风险(年化标准差),NaN 表示缺失
    返回 一个 dict:
      sigma             总波动率(年化标准差)。例如 0.2312 就是 23.12%
      x        (k,)     组合暴露 = Xᵀw,每个因子上"个股暴露按权重加权求和"
      mctr     (k,)     边际风险贡献 = Fx / sigma:某个因子的暴露每多放一单位,总波动率增加多少(相当于"单价")
      contrib  (k,)     各因子的风险贡献 = x × mctr("件数 × 单价"),单位同 sigma
      spec              特异风险的贡献 = 特异方差 / sigma。各因子贡献之和 + spec = sigma
      fvar              因子方差 xᵀFx(没开方)
      svar              特异方差 Σ w² s²(没开方)
      uncovered_factor  缺暴露度的股票占的权重(绝对值之和),这部分没进因子部分
      uncovered_spec    缺特异风险的股票占的权重(绝对值之和),这部分没进特异项
    缺数据的处理:缺暴露度的股票整行不进因子部分;缺特异风险的股票只跳过特异项,因子部分照算。"""
    bad_x = np.isnan(X).any(axis=1)          # (n,) 哪些股票缺暴露度
    bad_s = np.isnan(s)                      # (n,) 哪些股票缺特异风险
    x = np.nan_to_num(X).T @ np.where(bad_x, 0.0, w)       # 每个因子上的暴露,缺数据的股票按 0 权重算
    Fx = F @ x                                             # 协方差矩阵乘暴露
    fvar = float(x @ Fx)                                   # 因子方差 xᵀFx
    svar = float((np.where(bad_s, 0.0, w) ** 2 * np.nan_to_num(s) ** 2).sum())   # 特异方差 Σ w² s²
    sigma = float(np.sqrt(fvar + svar))                    # 两块方差相加,再开方
    zero = sigma == 0                                      # 权重全为 0(空仓)或组合恰好等于基准时,总波动率是 0,各贡献记 0,不做除法
    mctr = np.zeros_like(Fx) if zero else Fx / sigma
    return {"sigma": sigma, "x": x, "mctr": mctr, "contrib": x * mctr, "spec": 0.0 if zero else svar / sigma,
            "fvar": fvar, "svar": svar,
            "uncovered_factor": float(np.abs(w[bad_x]).sum()), "uncovered_spec": float(np.abs(w[bad_s]).sum())}


def run_risk(p, b, X, F, s):
    """一次算出三套分解:组合的总风险、基准自己的风险、组合相对基准的主动风险。

    参数
      p  形状 (n,)    组合权重
      b  形状 (n,)    基准权重。p 和 b 必须是同一批股票、同样的顺序(组合和基准成分的并集),对方没有的填 0
      X, F, s         同 decompose
    返回 dict:{"total": 组合, "bench": 基准, "active": 主动},每一项都是 decompose 的返回值"""
    return {"total": decompose(p, X, F, s), "bench": decompose(b, X, F, s), "active": decompose(p - b, X, F, s)}


def group_sums(side, is_style):
    """把各因子的贡献按"风格 / 行业"汇总,再加上特异项。

    参数
      side      decompose 的返回值(可以是 run_risk 里的 total、bench 或 active)
      is_style  形状 (k,) 的 True/False 数组,True = 风格因子,False = 行业因子(顺序和 X 的列一致)
    返回 {"风格": ..., "行业": ..., "特异": ...},三项相加等于 sigma。行业项可能为负(对冲了一部分风险)。"""
    c = side["contrib"]
    return {"风格": float(c[is_style].sum()), "行业": float(c[~is_style].sum()), "特异": side["spec"]}


def check_identity(side, tol=1e-9):
    """对账线:各因子贡献之和 + 特异贡献 = 总波动率。不相等就直接报错。

    参数
      side  decompose 的返回值
      tol   允许的误差,默认 1e-9(正常是 1e-16 量级)
    返回 各贡献之和。
    注意:特异项必须像 decompose 那样独立算出来,不能用"总风险 - 因子贡献"减出来,否则这条线永远对得上,也就查不出错。"""
    got = float(side["contrib"].sum() + side["spec"])
    assert abs(got - side["sigma"]) < tol, f"对账失败: 贡献之和 {got} 不等于 sigma {side['sigma']}"
    return got


# =====================================================================================================
# 因子收益归因:Barra 的第二块。波动归因问"风险从哪来",这里问"主动收益从哪来"。
# 和上面的风险分解用同一套暴露度 X,另外要一份因子收益 f(平台因子收益表)。一次只算一天,只吃数组。
#
# 【符号表】n = 股票只数,M = 因子个数(cerm1 是 42 个:10 风格 + 32 行业)
#   wp, wb  形状 (n,)    组合和基准的个股权重(组合有现金时 wp 之和小于 1)
#   X       形状 (n, M)  暴露度矩阵。没有暴露度的股票整行填 0
#   f       形状 (M,)    当天每个因子的收益
#   r       形状 (n,)    当天个股收益(不能有 NaN)
# 【推导】模型把个股收益拆成 r = X f + u(u 是特异收益)。主动权重 a = wp - wb,于是
#   主动收益 aᵀr = (Xᵀa)ᵀ f + aᵀu。令 x = Xᵀa(主动因子暴露),则 因子 k 的贡献 = x_k · f_k,选择效应 = aᵀu,
#   各因子贡献加选择效应恒等于 组合收益 - 基准收益。
# 【配对】x 用的是前一个交易日收盘的暴露和持仓,f、r 是当天的:昨天的仓位赚今天的收益。
# =====================================================================================================
def factor_attr(wp, wb, X, f, r):
    """单天因子收益归因。

    参数 wp, wb, X, f, r 见上面的符号表。
    返回 dict
      x        形状 (M,)  主动因子暴露 Xᵀ(wp - wb)
      f        形状 (M,)  当天因子收益(原样返回)
      contrib  形状 (M,)  每个因子的当天贡献 x·f
      sel      标量       选择效应 (wp - wb)·u,u = r - X f 是个股特异收益
      RP, RB   标量       组合收益 wp·r、基准收益 wb·r
      active   标量       RP - RB
      gap      标量       |各因子贡献之和 + 选择效应 - active|,应是 1e-17 量级"""
    if np.isnan(r).any() or np.isnan(X).any() or np.isnan(f).any():
        raise ValueError("r、X、f 里有 NaN:缺失收益补 0,没有暴露度的股票整行补 0,缺失因子收益请先检查数据")
    a = wp - wb
    x = X.T @ a
    contrib = x * f
    sel = float(a @ (r - X @ f))
    RP, RB = float(wp @ r), float(wb @ r)
    return {"x": x, "f": f, "contrib": contrib, "sel": sel, "RP": RP, "RB": RB, "active": RP - RB,
            "gap": abs(float(contrib.sum()) + sel - (RP - RB))}


def link_factor(results):
    """多天连接:把每天的因子贡献和选择效应递推成累计值,各项相加严格等于真实累计超额。

    递推(P、B 是组合、基准到前一天的累计净值,起点 1):
      累计_k(t) = 累计_k(t-1) · (1 + RP_t) + B(t-1) · 当天贡献_k(t)
    选择效应同理。把所有项加起来,正好是 P(t) - B(t)。多加一天数据,前面各天的结果不变。

    参数
      results  列表,每天一个 factor_attr 的返回值
    返回 dict
      factor  形状 (T, M)  第 t 行是到第 t 天为止每个因子的累计贡献
      sel     形状 (T,)    累计选择效应
      E       形状 (T,)    真实累计超额 = 组合累计净值 - 基准累计净值
      gap     标量         所有天里 |各因子加选择 - E| 的最大值,应是 1e-16 量级"""
    T, M = len(results), len(results[0]["contrib"])
    fac, sel, E = np.zeros((T, M)), np.zeros(T), np.zeros(T)
    P = B = 1.0
    cf, cs = np.zeros(M), 0.0
    for t, d in enumerate(results):
        cf = cf * (1 + d["RP"]) + B * d["contrib"]
        cs = cs * (1 + d["RP"]) + B * d["sel"]
        P, B = P * (1 + d["RP"]), B * (1 + d["RB"])
        fac[t], sel[t], E[t] = cf, cs, P - B
    return {"factor": fac, "sel": sel, "E": E, "gap": float(np.abs(fac.sum(axis=1) + sel - E).max())}
