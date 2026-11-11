#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""依次抽取北大版《中部》上、下两册，写到 data/pku/mn1.txt / mn2.txt。"""
import sys, runpy

JOBS = [
    ("raw/北大版汉译巴利三藏.经藏.中部. 上Majjhima nikaya.pdf", "data/pku/mn1.txt"),
    ("raw/北大版汉译巴利三藏.经藏.中部下.Majjhima nikaya.pdf", "data/pku/mn2.txt"),
]

for pdf, txt in JOBS:
    sys.argv = ["pku-ocr.py", pdf, txt]
    print(f"\n##### 开始抽取 {pdf} -> {txt} #####", flush=True)
    runpy.run_path("src/pku-ocr.py", run_name="__main__")

print("\n===== 两册全部抽取完成 =====", flush=True)
