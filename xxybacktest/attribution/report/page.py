"""画图层(二):把图和解读排成仪表盘页面。先 Brinson,后 Barra。
第一部分 Brinson 归因:左 = 最近一段的 Brinson,右 = 分年度 Brinson。
第二部分 风格因子与风险(Barra):顶栏有口径下拉(主动管理口径 / 总资产口径),同时控制这一部分的左右两栏;左 = 风格因子暴露(逐日折线)、因子收益(区间累计)、因子收益贡献(区间累计,随口径切换);右 = CR/MCR/暴露(因子类型下拉)。
bigquant.charts 的块只能上下排,所以版式用 CSS 栅格自己排;
图的 ECharts 配置沿用库生成的那份(charts._echarts.option,库里的私有函数,库升级后可能要跟着改)。"""
import html as _html
import json

from bigquant.charts import _echarts

from .assets import echarts_js
from .factors import rank_active

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f5f7;font:13px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;color:#222}
.wrap{max-width:1500px;margin:0 auto;padding:10px 14px 24px}
.bar{display:flex;align-items:baseline;gap:28px;flex-wrap:wrap;margin:0 2px 8px}.bar h1{font-size:16px;margin:0}.bar .s{color:#666}.bar .s b{color:#222;font-size:15px;margin-left:4px;font-variant-numeric:tabular-nums}
.dash{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);gap:12px;margin-bottom:12px}.col{display:flex;flex-direction:column;gap:12px;min-width:0}
.card{background:#fff;border:1px solid #e5e7eb;border-radius:6px;padding:8px 12px 6px;min-width:0}
.card h3{font-size:13px;margin:0;font-weight:600}.card h4{font-size:12px;margin:8px 0 0;font-weight:600;color:#555}
.t{font-size:12.5px;color:#222;margin:3px 0 2px}.n{font-size:11.5px;color:#999;margin:0 0 2px}
.sel{display:flex;gap:16px;align-items:center;margin:6px 0 2px;font-size:12.5px;color:#666}.sel select{margin-left:6px;padding:3px 8px;border:1px solid #d6d9de;border-radius:4px;font-size:12.5px;background:#fff;color:#222}
.bar select{margin-left:6px;padding:3px 8px;border:1px solid #d6d9de;border-radius:4px;font-size:12.5px;background:#fff;color:#222}
.key{display:none;gap:16px;align-items:center;font-size:11.5px;color:#555;margin:2px 0 0}.key i{display:inline-block;width:28px;border-top:2px solid #555;vertical-align:middle;margin-right:6px}.key i.dash{border-top:2px dashed #999}
.basis{margin:0 2px 8px;font-size:12px;color:#777}.basis summary{cursor:pointer;color:#555;display:inline-block}.basis p{margin:4px 0 0;line-height:1.6;max-width:1100px}
.sec{font-size:15px;font-weight:600;margin:6px 2px 8px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.sec .hint{font-size:12px;font-weight:400;color:#8a8f98}
.sec label.ck{margin-left:auto;font-size:12.5px;font-weight:400;color:#666;display:flex;align-items:center;gap:6px}
.sec label.ck select{padding:3px 8px;border:1px solid #d6d9de;border-radius:4px;font-size:12.5px;background:#fff;color:#222}
@media (max-width:900px){.dash{grid-template-columns:minmax(0,1fr)}}
"""

# 页面脚本。__XXX__ 是占位符,由 render_html 用 json 替换(脚本里有 % 和 ${},不能用格式化字符串)。
JS = ("const OPTS=__OPTS__,RISK=__RISK__,YD=__YD__,DEF=__DEF__,EX=__EX__,LT=__LT__,FC=__FC__,MB=__MB__,MT=__MT__;const CH=[];"
      "function mk(id,o){const el=document.getElementById(id);const c=echarts.init(el);c.setOption(o);CH.push(c);new ResizeObserver(()=>c.resize()).observe(el);return c}"
      "Object.keys(OPTS).forEach(k=>mk(k,OPTS[k]));"
      "const COL={};EX.factors.forEach((n,k)=>{COL[n]=['#2a78d6','#eb6834','#1baf7a','#9b59b6','#d4a017','#17a2b8','#c0392b','#7f8c8d','#d35400','#34495e'][k%10]});"
      "const f2=v=>(v>=0?'+':'')+v.toFixed(2);"
      "function exOpt(act){const names=EX.order;const sel={};names.forEach(n=>{sel[n]=EX.top.includes(n)});"
      "const S=[{name:'0',type:'line',data:EX.dates.map(()=>0),symbol:'none',silent:true,lineStyle:{color:'#999',width:1},z:1}];"
      "names.forEach(n=>{const c=COL[n];"
      "if(act){S.push({name:n,type:'line',data:EX.a[n],symbol:'none',lineStyle:{width:1.8,color:c},itemStyle:{color:c}})}"
      "else{S.push({name:n,type:'line',data:EX.p[n],symbol:'none',lineStyle:{width:2,color:c},itemStyle:{color:c}});"
      "S.push({name:n,type:'line',data:EX.b[n],symbol:'none',lineStyle:{width:1.5,type:'dashed',color:c,opacity:0.45},itemStyle:{color:c,opacity:0.45}})}});"
      "return {grid:{left:44,right:14,top:58,bottom:26},legend:{data:names,selected:sel,top:0,itemWidth:14,itemHeight:8,itemGap:10,textStyle:{fontSize:11}},"
      "tooltip:{trigger:'axis',confine:true,textStyle:{fontSize:12},formatter:ps=>{const i=ps[0].dataIndex;const seen={};let h='<b>'+EX.dates[i]+'</b>';"
      "ps.forEach(p=>{const n=p.seriesName;if(n==='0'||seen[n])return;seen[n]=1;h+='<br><span style=color:'+COL[n]+'>●</span> '+n+':'+(act?'主动 '+f2(EX.a[n][i]):'组合 '+f2(EX.p[n][i])+',基准 '+f2(EX.b[n][i]))});return h}},"
      "xAxis:{type:'category',data:EX.dates,boundaryGap:false,axisLabel:{fontSize:11,formatter:v=>v.slice(5)},axisTick:{show:false}},"
      "yAxis:{type:'value',axisLabel:{fontSize:11},splitLine:{lineStyle:{color:'#eee'}}},series:S}}"
      # 口径下拉同时管 Brinson(上半页)和 Barra(下半页),所以两个区块标题上的口径字样都跟着跳
      "const SL={active:'主动管理口径',total:'总资产口径'};"
      "const ck=document.getElementById('ck'),gk=document.getElementById('gk');"
      "const sc=()=>ck.value.indexOf('主动')===0?'active':'total';"
      "function updBarra(){const s=sc();"
      "document.getElementById('k_ex').style.display=s==='active'?'none':'flex';"
      "ex.setOption(exOpt(s==='active'),true);fcc.setOption(FC[s],true);"
      "const t=LT[s];['ex','fc'].forEach(k=>{document.getElementById('h_'+k).textContent=t[k][2];"
      "document.getElementById('t_'+k).textContent=t[k][0];document.getElementById('n_'+k).textContent=t[k][1]});"
      "const r=RISK[ck.value+'|'+gk.value];rc.setOption(r.opt,true);"
      "document.getElementById('rt').textContent=r.t;document.getElementById('rn').textContent=r.n}"
      "function ycOpt(s){const f=v=>v.toFixed(2)+'%';"
      "const lab={show:true,formatter:p=>Math.abs(p.value)<1.5?'':f(p.value),color:'#fff',fontWeight:600,fontSize:13};"
      # 主动口径堆叠(配置+选择=主动收益,柱顶就是超额);总资产口径分段柱,另加一格"组合收益",因为基准+配置+选择有正有负,
      # 堆起来柱顶不再等于组合收益,分组看更实在
      "const CFG={active:{st:'t',it:[['选择收益','sel','#7f7f7f'],['配置收益','alloc','#c00000']]},"
      "total:{st:null,it:[['基准收益','bench','#8a8f98'],['配置收益','alloc','#c00000'],['选择收益','sel','#7f7f7f'],['组合收益','total','#2a78d6']]}};"
      "const cfg=CFG[s];"
      "const S=cfg.it.map(c=>({name:c[0],type:'bar',stack:cfg.st,data:YD.s[s][c[1]],barMaxWidth:cfg.st?80:26,"
      "itemStyle:{color:c[2],borderColor:'#fff',borderWidth:1},"
      "label:cfg.st?lab:{show:true,position:'top',fontSize:11,color:'#444',formatter:p=>Math.abs(p.value)<1.5?'':p.value.toFixed(1)+'%'}}));"
      "return {grid:{left:56,right:20,top:40,bottom:44},legend:{top:6,left:'center',textStyle:{fontSize:12}},"
      "tooltip:{trigger:'axis',axisPointer:{type:'shadow'},confine:true,textStyle:{fontSize:13},"
      "formatter:p=>{const i=p[0].dataIndex;let h='<b>'+YD.year[i]+'</b>';"
      "p.forEach(x=>{h+='<br>'+x.seriesName+' '+(x.value>=0?'+':'')+x.value.toFixed(2)+'%'});return h}},"
      "xAxis:{type:'category',data:YD.year,axisLabel:{interval:0,fontSize:12,formatter:v=>v.replace('(','\\n(')},axisTick:{show:false}},"
      "yAxis:{type:'value',axisLabel:{fontSize:12,formatter:v=>v+'%'},splitLine:{lineStyle:{color:'#e1e0d9'}}},series:S}}"
      "function updBri(){const s=sc();"
      "m0c.setOption(MB[s].m0,true);m1c.setOption(MB[s].m1,true);m2c.setOption(MB[s].m2,true);ycc.setOption(ycOpt(s),true);"
      "['m0','m1','m2'].forEach(k=>document.getElementById('h_'+k).textContent=MT[s][k]);"
      "document.getElementById('t_bm').textContent=MT[s].bmc[0];document.getElementById('n_bm').textContent=MT[s].bmc[1];"
      "document.getElementById('t_yc').textContent=MT[s].yc[0];document.getElementById('n_yc').textContent=MT[s].yc[1];"
      "document.getElementById('sc1').textContent='· '+SL[s];document.getElementById('sc2').textContent='· '+SL[s]}"
      "const ex=mk('ex',exOpt(sc()==='active')),fcc=mk('fc',FC[sc()]);"
      "const rc=mk('rc',RISK[DEF].opt);"
      "const m0c=mk('m0',MB[sc()].m0),m1c=mk('m1',MB[sc()].m1),m2c=mk('m2',MB[sc()].m2),ycc=mk('yc',ycOpt(sc()));"
      "function sync(){updBri();updBarra()}"
      "ck.onchange=sync;gk.onchange=sync;sync();")


def _js(o):
    return o.item() if hasattr(o, "item") else str(o)


def chart_option(chart, skip=0):
    """库生成的 ECharts 配置,去掉图内标题(标题放在卡片头里)。
    因子多、图又窄时标签斜放,每个都显示;skip > 0 时横轴标签每隔 skip 个省一个(行业名太多时用),悬停提示仍给出每一项。"""
    d = dict(chart.declaration)
    if len(chart.rows) > 8 and not d.get("rotate"):
        d["rotate"] = 30
    o = _echarts.option(d, chart.rows)
    o["title"] = {"show": False}
    if len(o.get("series", [])) == 1:                         # 单系列的图例没有信息
        o["legend"] = {"show": False}
    if skip:
        xa = o["xAxis"][0] if isinstance(o["xAxis"], list) else o["xAxis"]
        xa.setdefault("axisLabel", {})["interval"] = skip
    return o


def _hl_total(o):
    """总资产口径的汇总柱里,「组合收益」是合计而非第 5 个分项,单独上蓝色,免得看着像并列关系。"""
    xa = o["xAxis"][0] if isinstance(o["xAxis"], list) else o["xAxis"]
    cats = list(xa.get("data") or [])
    ser = o.get("series") or [{}]
    vals = ser[0].get("data") or []
    if len(vals) != len(cats) or "组合收益" not in cats:
        return o
    keep = ser[0].get("itemStyle") or {}
    ser[0]["data"] = [({"value": v, "itemStyle": {"color": "#2a78d6", "borderColor": "#fff", "borderWidth": 0.5}}
                       if str(c).strip() == "组合收益" else v) for c, v in zip(cats, vals)]
    ser[0]["itemStyle"] = keep
    return o


def _card(title, txt, body):
    c, n = txt
    return f'<div class="card"><h3>{_html.escape(title)}</h3><p class="t">{_html.escape(c)}</p>' + (f'<p class="n">{_html.escape(n)}</p>' if n else "") + body + "</div>"


def render_html(i, m, T, ch):
    """i 输入表,m meta,T 解读,ch 是 charts_build.build_charts 的返回值。返回自包含的 HTML 字符串。"""
    OPTS = {}

    def slot(key, chart, h, skip=0):
        OPTS[key] = chart_option(chart, skip)
        return f'<div id="{key}" style="height:{h}px"></div>'

    B, L = m["benchmark"], m["month_label"]
    ed = i["exposure_daily"]
    P, Bn = ed["portfolio"], ed["benchmark"]
    rk = list(rank_active(P, Bn).index)
    r4 = lambda df: {n: [round(float(v), 4) for v in df[n]] for n in df.columns}
    EX = {"dates": ed["dates"], "factors": list(P.columns), "order": rk, "top": rk[:5], "p": r4(P), "b": r4(Bn), "a": r4(P - Bn)}
    # 两个口径的图形态本来就接近(基准暴露在窗口内几乎不动,A = P − B 只是把曲线整体平移),
    # 光看图容易以为"没区别",所以把各自的口径合计直接写进副标题,切换时数字会跳。
    fcs = i["factor_contrib"]
    tot_c = {"active": float(fcs["主动口径(%)"].sum()), "total": float(fcs["总资产口径(%)"].sum())}
    titles = {"active": (f"风格因子主动暴露(组合 − {B}):{L}逐日轨迹",
                         f"风格因子区间累计收益贡献(%):{L},风格合计 {tot_c['active']:+.2f}%(主动管理口径)"),
              "total": (f"风格因子暴露(组合与{B}):{L}逐日轨迹",
                        f"风格因子区间累计收益贡献(%):{L},风格合计 {tot_c['total']:+.2f}%(总资产口径)")}
    LT = {mode: {"ex": [*T["exposure"][mode], titles[mode][0]], "fc": [*T["factor_contrib"][mode], titles[mode][1].format(L)]} for mode in ("active", "total")}
    FC = {mode: chart_option(c) for mode, c in ch["factor_contrib"].items()}
    dyn = lambda k, h, extra="": (f'<div class="card"><h3 id="h_{k}"></h3><p class="t" id="t_{k}"></p><p class="n" id="n_{k}"></p>{extra}<div id="{k}" style="height:{h}px"></div></div>')
    key = f'<div class="key" id="k_ex"><span><i></i>实线:组合暴露</span><span><i class="dash"></i>虚线:基准({_html.escape(B)})暴露</span></div>'
    left = (dyn("ex", 250, key) + _card(ch["factor_return"].declaration["title"], T["factor_return"], slot("factor_return", ch["factor_return"], 150)) + dyn("fc", 150))
    RISK = {f"{ck}|{gk}": {"opt": chart_option(c), "t": t, "n": n or ""} for (ck, gk), (c, t, n) in ch["risk"].items()}
    cks, gks = (list(dict.fromkeys(k[j] for k in ch["risk"])) for j in (0, 1))
    cks.sort(key=lambda x: not x.startswith("主动"))                          # 主动管理口径排第一
    default = (cks[0], gks[0])                                               # 默认主动管理口径、风格因子
    mk = lambda opts, cur: "".join(f'<option value="{_html.escape(o)}"{" selected" if o == cur else ""}>{_html.escape(o)}</option>' for o in opts)
    right = (f'<div class="card" style="flex:1"><h3>风险从哪来:CR、MCR 与暴露</h3>'
             f'<div class="sel"><label>因子<select id="gk">{mk(gks, default[1])}</select></label></div>'
             f'<p class="t" id="rt"></p><p class="n" id="rn"></p><div id="rc" style="height:560px"></div></div>')
    c_sum, c_ind, c_act = ch["month"]
    tri = {"active": (c_sum, c_ind, c_act)}
    tri["total"] = ch.get("month_total") or tri["active"]                 # 手拼输入没给总资产表时,两个口径同图
    has_total = "month_total" in ch
    MOPTS = {}
    for k, v in tri.items():
        m0 = chart_option(v[0])
        MOPTS[k] = {"m0": _hl_total(m0) if k == "total" else m0,
                    "m1": chart_option(v[1], skip=1), "m2": chart_option(v[2], skip=1)}
    MT = {k: {"m0": v[0].declaration["title"], "m1": v[1].declaration["title"], "m2": v[2].declaration["title"],
              "bmc": [T["month"][k][0], T["month"][k][1] or ""], "yc": [T["yearly"][k][0], T["yearly"][k][1] or ""]}
          for k, v in tri.items()}
    left2 = (f'<div class="card"><h3>Brinson 归因({_html.escape(m["month_label"])})</h3>'
             f'<p class="t" id="t_bm"></p><p class="n" id="n_bm"></p>'
             f'<h4 id="h_m0"></h4><div id="m0" style="height:150px"></div>'
             f'<h4 id="h_m1"></h4><div id="m1" style="height:200px"></div>'
             f'<h4 id="h_m2"></h4><div id="m2" style="height:170px"></div></div>')
    basis = ('<details class="basis" open><summary>口径说明</summary><p>'
             '<b>口径是 BF(Brinson–Fachler)</b>:配置按「超配的行业相对基准多赚/少赚」计,现金少持的机会成本单列,行业内选股含交互。'
             '<b>主动管理口径</b>:每天按 BF 拆分(配置、现金、选择),多期用 GRAP 连接,三项相加 = 区间累计主动收益(组合 − 基准)。'
             '<b>总资产口径</b>:四项用的是同一组数,只是从 0 起算、再加回「基准收益」那一段,相加 = 组合自身的累计收益(持仓口径)。'
             '所以切换口径时,配置、现金、选择都不会变,柱子只是多/少基准那一段、整根柱子抬高或压低。'
             '前三项(基准 + 配置 + 现金)等于「我按自己的行业权重、拿行业基准收益」那个数(单期严格成立,'
             '多期经连接后是近似,长区间偏差在 0.1 个百分点以内),再加第四项选股就是组合自身的收益。'
             '基准收益按基准自己的净值摊平(Cariño),与重建基准的累计收益严格一致。'
             '注意总资产口径的柱顶是<b>持仓收益</b>,比报告的总收益少一项「交易及其他」(成交价与收盘价之差、停牌处理),'
             + _html.escape(m.get("basis_note", "")) + "</p></details>")
    right2 = (f'<div class="card"><h3>Brinson 归因({_html.escape(m["yearly_label"])})</h3>'
              f'<p class="t" id="t_yc"></p><p class="n" id="n_yc"></p><div id="yc" style="height:560px"></div></div>')
    y = i["brinson_yearly"]
    YD = {"year": [str(v) for v in y["年度"]],
          "s": {"active": {"sel": [round(float(v), 2) for v in y["选择收益"]], "alloc": [round(float(v), 2) for v in y["配置收益"]]}}}
    if has_total:
        YD["s"]["total"] = {"bench": [round(float(v), 2) for v in y["基准收益"]], "alloc": [round(float(v), 2) for v in y["配置收益(总)"]],
                            "sel": [round(float(v), 2) for v in y["选择收益(总)"]], "total": [round(float(v), 2) for v in y["组合收益"]]}
    else:
        YD["s"]["total"] = YD["s"]["active"]
    sg = i["risk"]["sigma"]
    s = i["brinson_month"]["summary"]["百分点"].sum()
    stats = [("组合波动率", f"{float(sg['组合波动率']) * 100:.1f}%"), (f"{m['benchmark']}波动率", f"{float(sg['基准波动率']) * 100:.1f}%"),
             ("跟踪误差", f"{float(sg['跟踪误差']) * 100:.1f}%"), (f"{m['month_label']}超额", f"{float(s):+.2f} 个百分点")]
    bar = (f'<div class="bar"><h1>归因报告:{_html.escape(m["strategy"])} vs {_html.escape(m["benchmark"])}</h1>' + "".join(f'<span class="s">{a}<b>{b}</b></span>' for a, b in stats)
           + f'<span class="s">截至 {_html.escape(m["asof"])}</span>'
           + f'<label class="s">口径<select id="ck">{mk(cks, default[0])}</select></label></div>')
    # 这个下拉现在同时控制 Brinson(上半页)和 Barra(下半页),所以放回页顶,并在两个区块标题上实时显示当前口径
    js = JS
    for k, v in (("OPTS", OPTS), ("RISK", RISK), ("YD", YD), ("DEF", f"{default[0]}|{default[1]}"), ("EX", EX), ("LT", LT), ("FC", FC), ("MB", MOPTS), ("MT", MT)):
        js = js.replace(f"__{k}__", json.dumps(v, ensure_ascii=False, default=_js))
    return (f'<!doctype html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>归因报告</title>'
            f'<script>{echarts_js().replace("</script", "<\\/script")}</script><style>{CSS}</style></head><body><div class="wrap">{bar}'
            f'<div class="sec">Brinson 归因<span class="hint" id="sc1"></span></div>{basis}<div class="dash"><div class="col">{left2}</div><div class="col">{right2}</div></div>'
            f'<div class="sec">风格因子与风险(Barra)<span class="hint" id="sc2"></span></div><div class="dash"><div class="col">{left}</div><div class="col">{right}</div></div></div>'
            f'<script>{js}</script></body></html>')
