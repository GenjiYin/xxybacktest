# -*- coding: utf-8 -*-
"""归因的本地数据适配层:xxydb 读 parquet + bigquant.charts 的本地替身。"""
from __future__ import annotations

from . import bg_compat

bg_compat.install()      # 必须在 report 被 import 之前完成
