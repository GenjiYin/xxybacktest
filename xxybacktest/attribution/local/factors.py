# -*- coding: utf-8 -*-
"""本地数据的因子清单(唯一来源)。

原包 barra/names.py、brinson/names.py 用的是 cerm1/Barra 的因子代码
(SIZE、BETA、AGRIFOREST……),本地数据用的是 z_size 这类代码 + 31 个申万一级
行业的中文列名。这里统一定义一次,两个 names.py 从这里取,避免三处各写一份。

因子顺序 = 10 个风格 + 31 个行业,和 exposure / factor_return 的列顺序一致。
"""

# 风格因子:本地列名 -> 中文名
STYLE_CN = {
    "z_size": "市值",
    "z_earningsyield": "盈利收益率",
    "z_lev": "杠杆",
    "z_growth_rev": "营收增长",
    "z_quality": "质量",
    "z_value": "价值",
    "z_div": "股息率",
    "z_mom": "动量",
    "z_vol": "波动",
    "z_liq": "流动性",
}

# 31 个申万一级行业:本地列名就是中文名
INDUSTRY_KEYS = [
    "交通运输", "传媒", "公用事业", "农林牧渔", "医药生物", "商贸零售", "国防军工",
    "基础化工", "家用电器", "建筑材料", "建筑装饰", "房地产", "有色金属", "机械设备",
    "汽车", "煤炭", "环保", "电力设备", "电子", "石油石化", "社会服务", "纺织服饰",
    "综合", "美容护理", "计算机", "轻工制造", "通信", "钢铁", "银行", "非银金融",
    "食品饮料",
]
INDUSTRY_CN = {k: k for k in INDUSTRY_KEYS}

# 申万一级行业 2021 年改版:老名字 -> 新名字。本地 stock_industry_component 表跨了改版,
# 2019~2020 的行业名还是 2014 版,不映射的话 Brinson 的行业哑变量会有整行为 0(算不了)。
# 只列实际出现过的旧名(实测 41 个 distinct 里多出来的正好这 10 个)。
SW_ALIAS = {
    "休闲服务": "社会服务",
    "化工": "基础化工",
    "医药": "医药生物",
    "商业贸易": "商贸零售",
    "建筑": "建筑装饰",
    "机械": "机械设备",
    "电力及公用事业": "公用事业",
    "电力设备及新能源": "电力设备",
    "电气设备": "电力设备",
    "纺织服装": "纺织服饰",
}

STYLE_KEYS = list(STYLE_CN)
FACTORS = STYLE_KEYS + INDUSTRY_KEYS           # 41 个因子
N_FACTORS = len(FACTORS)

# 市场因子:factor_return 表里的 country 列。本地模型把它并进行业因子
# (行业哑变量每行加起来恰好 = 1,所以 Σ行业暴露 × country = country),
# 这样 r = X f + u 严格成立,而且不需要额外多一个和行业完全共线的市场因子。
MARKET_COL = "country"
