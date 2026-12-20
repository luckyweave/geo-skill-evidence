#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合成计时数据生成器 —— 仅用于演练 analyze_timing.py，非真实工时。

署名：Luckyweave
输出 CSV 的 operator 列统一写 SIMULATED，note 列写「合成数据-非真实采样」，
确保任何落到 timing_stat.json 的上游数据都带可识别的合成标记。
"""
import csv
import os
import random

BASE = "D:/AgentData/workbuddy/spaces/geo-brand-visibility-audit"
SRC = os.path.join(BASE, "geo-delivery-engine/06-种子试跑工具包/计时记录表-模板.csv")
OUT = os.path.join(BASE, "geo-ci-evidence/pilot-SIMULATED-NOT-REAL/计时记录表-合成数据.csv")

SEED = 20261219
random.seed(SEED)

with open(SRC, encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))

for i, r in enumerate(rows):
    method = r["method"]
    # 合成设定：工作台录入快于手工（仅用于验证脚本口径，方向是人为设定的）
    base = random.randint(45, 75) if method == "manual" else random.randint(20, 40)
    r["entry_sec"] = str(base)
    r["source_check_sec"] = str(random.randint(8, 18))
    r["review_sec"] = str(random.randint(5, 15))
    r["rework_sec"] = str(random.randint(0, 12))
    r["platform_wait_sec"] = str(random.randint(60, 180))
    r["mismatch"] = str(random.randint(0, 2))
    r["source_misjudge"] = str(random.randint(0, 1))
    r["sampled_at"] = "2026-12-20T10:%02d:00+08:00" % (i % 60)
    r["operator"] = "SIMULATED"
    r["note"] = "合成数据-非真实采样-seed%d" % SEED
    if i == 0:
        r["failure_flag"] = "SYNTHETIC:验证码超时(演练失败行)"
    if i == 1:
        r["entry_sec"] = ""

with open(OUT, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

print("SYNTHETIC_TIMING_OK", OUT, len(rows), "行（含 1 失败行 / 1 缺时间行）")
