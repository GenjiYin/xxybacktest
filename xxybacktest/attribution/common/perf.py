"""从回测结果(bigtrader.run 的返回值 perf)取归因要的输入。回测结果以后改了列名,只改这个文件。"""
import pandas as pd


def inputs_from_perf(perf):
    """返回 dict:
      positions  perf.result.positions 的四列(date、instrument、current_qty、hold_percent)
      daily      每天的回测收益,两列 date、today_return(取自 perf.result.daily,没有就取 perf.raw_perf)
      report     回测报告的基准日收益,两列 date、benchmark_returns(取自 perf.raw_perf;取不到就是 None,Brinson 归因会改用重建基准并给警告)
    注意:raw_perf 在文档里没有写,是 alpha 版本的属性,以后可能变;契约第 4 点已确认继续用它,出问题时改这里。"""
    pos = perf.result.positions[["date", "instrument", "current_qty", "hold_percent"]]
    daily = None
    try:
        d = perf.result.daily
        if "today_return" in d.columns:
            daily = d[["date", "today_return"]]
    except AttributeError:
        pass
    report = None
    raw = getattr(perf, "raw_perf", None)
    if raw is not None:
        dates = pd.to_datetime(raw["date"]) if "date" in raw.columns else pd.to_datetime(raw.index)
        if daily is None and "today_return" in raw.columns:
            daily = pd.DataFrame({"date": dates, "today_return": raw["today_return"].values})
        if "benchmark_returns" in raw.columns:
            report = pd.DataFrame({"date": dates, "benchmark_returns": raw["benchmark_returns"].values})
    if daily is None:
        raise ValueError("取不到回测每日收益 today_return(perf.result.daily 和 perf.raw_perf 里都没有)")
    return {"positions": pos, "daily": daily, "report": report}
