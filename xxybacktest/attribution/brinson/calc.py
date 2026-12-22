"""收益归因(Brinson)· 计算层核心。

只吃 numpy 数组,不碰平台数据;输入层负责把回测持仓、基准权重、个股收益、行业整理成这里要的数组。
和 vol_calc.py 一样,一次只算一个时点(一天)。多天是在外面循环,再用 link_sum 把每天的结果加起来。

【符号表】n = 股票只数,K = 行业个数(cerm1 是 32 个申万一级行业,再加一个"未分类")
  wp  组合权重    形状 (n,)    每只股票占组合净值的比例。组合有现金时 wp 之和小于 1,现金收益按 0 算
  wb  基准权重    形状 (n,)    同 wp,是基准指数的成分权重
  r   个股收益    形状 (n,)    每只股票这一天的收益,例如 0.01 就是 1%。组合和基准共用这一份,不能有 NaN
  G   行业哑变量  形状 (n, K)  第 i 行第 k 列 = 1 表示第 i 只股票属于第 k 个行业,否则 0。每行必须恰好一个 1
  Wp, Wb  形状 (K,)  行业权重 = Gᵀ·w,某行业里所有股票的权重相加
  Rp, Rb  形状 (K,)  行业收益率 = Gᵀ(w⊙r) / W,先把行业里"权重×收益"相加,再逐元素除以行业权重

【三个效应,每个行业各一个数】默认 BF(Brinson–Fachler),项目里的报告和分解树都用它
  配置 alloc = (Wp - Wb)·(Rb - RB)  行业权重与基准不同,按"相对基准总收益"计
  现金 cash  = RB·Σ(Wp - Wb)        组合少持/多持现金相对满仓的机会成本,BF 单列
  选择 sel+inter = Wp·(Rp - Rb)     行业内选股。代码里拆成 Wb·ΔR(sel)与 ΔW·ΔR(inter)两项,
                                    相乘系数相同,加总就是 Wp·ΔR
  配置 + 现金 + 选择 = 组合收益 - 基准收益(单日、算术收益)
  换 method="BHB" 只是把配置换成 (Wp - Wb)·Rb、现金归 0,两者合计完全相同:
      (Wp-Wb)(Rb-RB) + RB·ΣΔW = (Wp-Wb)·Rb
"""
import numpy as np


def sector_agg(w, r, G):
    """把个股权重按行业汇总。

    参数
      w  形状 (n,)    一份权重(组合或基准)
      r  形状 (n,)    个股收益
      G  形状 (n, K)  行业哑变量
    返回 (W, R)
      W  形状 (K,)  行业权重
      R  形状 (K,)  行业收益率。行业权重为 0(没有持仓)的行业没有定义,是 NaN"""
    W = G.T @ w                                        # 每个行业的权重之和
    C = G.T @ (w * r)                                  # 每个行业"权重×收益"之和,即对总收益的贡献
    with np.errstate(divide="ignore", invalid="ignore"):
        R = np.where(W > 0, C / W, np.nan)             # 贡献除以行业权重才是行业收益率
    return W, R


def effects(Wp, Wb, Rp, Rb, method="BF"):
    """已知各行业的权重和收益率,算三个效应。

    参数
      Wp, Wb  形状 (K,)  组合和基准的行业权重
      Rp, Rb  形状 (K,)  组合和基准的行业收益率,没持仓的行业是 NaN
      method  "BF"(默认)  配置 = (Wp-Wb)·(Rb-RB),RB 是基准总收益;组合有现金时多出一个现金配置项 cash_alloc
              "BHB"        配置 = (Wp-Wb)·Rb,现金摊在行业配置里,cash_alloc 恒为 0
    没持仓的处理:组合没持有的行业令 Rp = Rb;基准里没有的行业令 Rb = Rp;两边都没有则都为 0。
      这样这类行业的选择和交互为 0,不会出现 NaN。
    返回 dict(每个量都是 (K,) 数组,除非注明)
      Wp, Wb, Rp, Rb  行业权重和(补全后的)行业收益率
      bench_i         (K,) 基准权重 × 行业基准收益。总资产口径的「基准收益」分段用它,主动口径不用
      alloc, sel, inter 三个效应
      cash_alloc      标量。BHB 恒为 0;BF 时是现金相对基准的配置
      RP, RB          标量,组合总收益和基准总收益
      active          标量,RP - RB
      gap             标量,|三效应合计 - active|,应当是 1e-16 量级"""
    Rp1, Rb1 = np.where(np.isnan(Rp), Rb, Rp), np.where(np.isnan(Rb), Rp, Rb)
    Rp1, Rb1 = np.nan_to_num(Rp1), np.nan_to_num(Rb1)          # 两边都没有的行业记 0
    RP, RB = float((Wp * Rp1).sum()), float((Wb * Rb1).sum())
    dW = Wp - Wb
    if method == "BHB":
        alloc, cash_alloc = dW * Rb1, 0.0
    elif method == "BF":
        alloc, cash_alloc = dW * (Rb1 - RB), RB * float(dW.sum())   # 权重差之和不为 0(现金)时,差额单列成现金项
    else:
        raise ValueError(f"method 只能是 'BHB' 或 'BF',收到 {method!r}")
    sel, inter = Wb * (Rp1 - Rb1), dW * (Rp1 - Rb1)
    gap = abs(float(alloc.sum() + sel.sum() + inter.sum()) + cash_alloc - (RP - RB))
    return {"Wp": Wp, "Wb": Wb, "Rp": Rp1, "Rb": Rb1, "bench_i": Wb * Rb1,
            "alloc": alloc, "sel": sel, "inter": inter,
            "cash_alloc": cash_alloc, "RP": RP, "RB": RB, "active": RP - RB, "gap": gap}


def brinson(wp, wb, r, G, method="BF"):
    """从个股数据一步算到三个效应:先按行业汇总,再调用 effects。

    参数
      wp, wb  形状 (n,)    组合和基准的个股权重
      r       形状 (n,)    个股收益(不能有 NaN,停牌按 0)
      G       形状 (n, K)  行业哑变量,每行恰好一个 1(没有行业的股票请先放进"未分类"列)
      method  同 effects
    返回 同 effects 的 dict"""
    if np.isnan(r).any():
        raise ValueError("r 里有 NaN,请在输入层把缺失收益补成 0(停牌)或剔除")
    if not np.allclose(G.sum(axis=1), 1.0):
        raise ValueError("G 每行必须恰好一个 1,没有行业的股票请放进'未分类'列")
    (Wp, Rp), (Wb, Rb) = sector_agg(wp, r, G), sector_agg(wb, r, G)
    return effects(Wp, Wb, Rp, Rb, method)


def link_sum(results):
    """多天连接:把每天的结果直接相加,并把和真实累计超额的差额单独算出来。

    参数
      results  一个列表,每个元素是某一天 brinson / effects 的返回值,各天的行业顺序要一致
    返回 dict
      alloc, sel, inter   形状 (K,)  各行业在整段时间的三个效应(逐日相加)
      cash_alloc          标量,现金配置合计(BHB 时为 0)
      sum_active          逐日主动收益相加
      compound_excess     真实累计超额 = 组合累计 - 基准累计(复利)
      residual            compound_excess - sum_active。逐日相加不等于复利累计,差额不摊到各效应里,单独列出"""
    RP, RB = np.array([d["RP"] for d in results]), np.array([d["RB"] for d in results])
    tot = lambda key: np.sum([d[key] for d in results], axis=0)
    sum_active = float((RP - RB).sum())
    compound_excess = float(np.prod(1 + RP) - np.prod(1 + RB))
    return {"alloc": tot("alloc"), "sel": tot("sel"), "inter": tot("inter"),
            "cash_alloc": float(tot("cash_alloc")), "sum_active": sum_active,
            "compound_excess": compound_excess, "residual": compound_excess - sum_active}


def link_frongello(results):
    """多天连接(精确版):把每天的三效应递推成累计效应,各效应相加严格等于真实累计超额,没有差额。

    递推式(每个行业、每个效应各用一次):
        累计效应ₜ = 累计效应ₜ₋₁ × (1 + RPₜ) + Bₜ₋₁ × 当天效应ₜ
    其中 RPₜ 是第 t 天组合收益,Bₜ₋₁ = Π(1 + RBₛ)(s 到 t-1)是基准的期初净值。
    推导:真实累计超额 Eₜ = Eₜ₋₁(1 + RPₜ) + Bₜ₋₁(RPₜ - RBₜ),而 RPₜ - RBₜ 恰好是当天三效应之和,所以三个效应各自递推后相加就是 Eₜ。

    参数
      results  一个列表,每个元素是某一天 brinson / effects 的返回值,各天的行业顺序要一致
    返回 dict
      alloc, sel, inter  形状 (T, K),第 t 行是到第 t 天为止每个行业的累计效应
      cash_alloc         形状 (T,),现金配置的累计(BHB 时全为 0)
      E                  形状 (T,),真实累计超额 = 组合累计净值 - 基准累计净值
      gap                标量,所有天里 |三效应合计 - E| 的最大值,应当是 1e-16 量级"""
    RP, RB = np.array([d["RP"] for d in results]), np.array([d["RB"] for d in results])
    Bprev = np.concatenate([[1.0], np.cumprod(1 + RB)[:-1]])          # 基准每天的期初净值
    keys = ("alloc", "sel", "inter")
    X, cash = {k: np.zeros_like(results[0][k]) for k in keys}, 0.0
    path, cash_path = {k: [] for k in keys}, []
    for t, d in enumerate(results):
        g = 1 + RP[t]                                                 # 旧的累计效应今天跟着组合一起增值
        for k in keys:
            X[k] = X[k] * g + Bprev[t] * d[k]                         # 加上今天新产生的效应(折算到期初口径)
            path[k].append(X[k].copy())
        cash = cash * g + Bprev[t] * d["cash_alloc"]
        cash_path.append(cash)
    cum = {k: np.array(path[k]) for k in keys}
    E = np.cumprod(1 + RP) - np.cumprod(1 + RB)
    total = sum(cum[k].sum(axis=1) for k in keys) + np.array(cash_path)
    return {**cum, "cash_alloc": np.array(cash_path), "E": E, "gap": float(np.abs(total - E).max())}


def grap_coef(RP, RB):
    """GRAP 的平滑系数:第 s 天的系数 = Π(t<s)(1+RPₜ) · Π(t>s)(1+RBₜ),即之前各天的组合收益连乘、之后各天的基准收益连乘。

    参数  RP, RB  形状 (T,),逐日的组合收益和基准收益(小数)
    返回  形状 (T,)"""
    RP, RB = np.asarray(RP, dtype=float), np.asarray(RB, dtype=float)
    pre = np.concatenate([[1.0], np.cumprod(1 + RP)[:-1]])            # 第 s 天之前的组合净值
    cb = np.cumprod(1 + RB)
    return pre * (cb[-1] / cb)                                        # 乘上第 s 天之后的基准净值增长


def carino_coef(R):
    """Cariño 平滑系数:把逐日收益摊平成"水平"(累计收益)的加法贡献。

    第 t 天的系数 = λ · ln(1+Rₜ)/Rₜ,其中 λ = 累计收益 / Σ ln(1+Rₜ)。
    于是 Σ 系数·Rₜ 严格等于 Π(1+Rₜ)−1。Rₜ→0 时按极限取 1。

    为什么不用 GRAP 的系数去做水平:GRAP 的 Π_{s<t}(1+RP)Π_{s>t}(1+RB) 是给"差"设计的,RP−RB 的交叉项正好
    消掉;拿去做水平会重复计交叉项(120 天实测差 2e-3)。Cariño 是对数空间线性化,天然适合水平量。"""
    R = np.asarray(R, dtype=float)
    if not np.isfinite(R).all():
        raise ValueError("carino_coef 收到 NaN/Inf 的日收益,连接前请先把缺失补成 0")
    if np.any(R <= -1.0):
        raise ValueError("carino_coef 收到 R ≤ -100% 的日收益,ln(1+R) 无定义(净值归零)")
    w = np.where(np.abs(R) > 1e-12, np.log1p(R) / np.where(R == 0, 1.0, R), 1.0)
    K = float(np.sum(w * R))                       # = ln Π(1+R)
    tot = float(np.prod(1 + R) - 1)
    return w * (tot / K if abs(K) > 1e-15 else 1.0)


def link_grap_total(results):
    """多期连接(总资产口径):组合累计收益 = 基准收益 + 配置 + 选择(含交互) + 现金。

    和主动口径的关系很简单:配置、选择、现金原样沿用 link_grap 的结果(它们的和就是累计超额 E),
    只多算一段「基准收益」——按基准自己的 Cariño 系数摊平的 Π(1+RB)−1。于是
        基准收益 + E = 基准累计 + (组合累计 − 基准累计) = 组合累计收益
    天然闭合,不需要残差项。切换口径时"配置/选择"这两个数不会变,只是柱子从 0 起算、多出基准一段。

    参数  results  同 link_grap
    返回 dict
      bench        (K,) 各行业的基准收益 = Σ 系数·(Wb·Rb),全行业相加 = 基准累计收益
      alloc, sel   (K,) 与 link_grap 相同(主动口径那套)
      cash_alloc   标量
      E            标量 累计超额
      total        标量 组合累计收益(持仓口径)
      gap          标量 |bench + alloc + sel + cash − total|,应当 ~1e-16"""
    RP, RB = np.array([d["RP"] for d in results]), np.array([d["RB"] for d in results])
    L, cb = link_grap(results), carino_coef(RB)
    bench = sum(ci * d["bench_i"] for ci, d in zip(cb, results))
    total = float(np.prod(1 + RP) - 1)
    gap = abs(float(bench.sum() + L["alloc"].sum() + L["sel"].sum()) + L["cash_alloc"] - total)
    return {"bench": bench, "alloc": L["alloc"], "sel": L["sel"], "cash_alloc": L["cash_alloc"],
            "E": L["E"], "total": total, "gap": gap, "coef": cb}


def link_grap(results):
    """多天连接(GRAP):每天的效应乘自己的系数再相加,合计严格等于真实累计超额。

    和 link_frongello 的区别:旧效应跟着基准增值、新效应按组合净值折算(方向相反),所以分项数字不同,合计相同。
    GRAP 的系数依赖之后各天的基准收益,所以多加一天数据,前面各天的分项会跟着变(合计始终等于累计超额)。
    BF 没有交互项:选择 = 选择 + 交互 = Wp·(Rp-Rb),这里把两者合在一起返回。

    参数  results  一个列表,每个元素是某一天 brinson / effects(method="BF")的返回值,各天的行业顺序要一致
    返回 dict
      alloc       形状 (K,)  各行业整段的配置效应
      sel         形状 (K,)  各行业整段的选择效应
      cash_alloc  标量       现金配置合计
      E           标量       真实累计超额 = 组合累计净值 - 基准累计净值
      gap         标量       |配置 + 选择 + 现金 - E|,应当是 1e-16 量级
      coef        形状 (T,)  每天的系数"""
    RP, RB = np.array([d["RP"] for d in results]), np.array([d["RB"] for d in results])
    c = grap_coef(RP, RB)
    alloc = sum(ci * d["alloc"] for ci, d in zip(c, results))
    sel = sum(ci * (d["sel"] + d["inter"]) for ci, d in zip(c, results))
    cash = float(sum(ci * d["cash_alloc"] for ci, d in zip(c, results)))
    E = float(np.prod(1 + RP) - np.prod(1 + RB))
    return {"alloc": alloc, "sel": sel, "cash_alloc": cash, "E": E, "gap": abs(float(alloc.sum() + sel.sum()) + cash - E), "coef": c}
