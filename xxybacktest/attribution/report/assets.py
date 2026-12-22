"""页面要内嵌的 ECharts。第一次从 BigQuant 的 CDN 取,存在包目录下,之后读本地文件,打开页面时不再访问外网。"""
import os
import urllib.request

from ..local import bg_compat as _bg_compat

_bg_compat.install()
from bigquant import charts  # noqa: E402

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_assets", "echarts.min.js")


def echarts_js():
    if not os.path.exists(CACHE):
        url = charts.ASSETS["echarts"].replace("echarts.esm.min.js", "echarts.min.js")
        data = urllib.request.urlopen(url, timeout=120).read()
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "wb") as f:
            f.write(data)
    with open(CACHE, encoding="utf-8") as f:
        return f.read()
