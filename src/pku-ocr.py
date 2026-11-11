#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北大版《汉译巴利三藏·经藏·中部》上/下 两册 PDF 文字抽取。

情况：这两本 PDF 的正文是「矢量轮廓（paths）」，没有任何文字层
（连 get_text() 都是空，只有 InDesign 导出的页眉页脚是可选文字）。
因此不能用 CID→Unicode 映射还原，只能 OCR。

做法：
  1. 用 PyMuPDF 把每页渲染成位图（清晰度 2.4x）。
  2. 用 RapidOCR（ONNX 版 PaddleOCR，中文准、CPU 快）识别。
  3. 把识别框按 y 聚成视觉行、行内按 x 从左到右排序，重建阅读顺序。
  4. 每页写 `===== 第 N 页 =====` 分隔（N 为 PDF 页号，非原书页码）。

输出：mn1.txt（上册 568 页）、mn2.txt（下册 492 页）。

用法：
  python src/pku-ocr.py <上册pdf> <上册txt>
  python src/pku-ocr.py <下册pdf> <下册txt>
"""
import sys, time, json
import pymupdf
import numpy as np
from rapidocr_onnxruntime import RapidOCR

SCALE = 2.4          # 渲染清晰度
SCORE_MIN = 0.45     # 低于此置信度的识别结果丢弃
PAGE_MARK = "===== 第 {} 页 ====="

_eng = None
def engine():
    global _eng
    if _eng is None:
        _eng = RapidOCR()
    return _eng

def ocr_page(pix):
    """返回 [(y_center, x_left, text)]，已过滤低置信度与空串。"""
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:
        img = img[:, :, :3]
    img_bgr = img[:, :, ::-1].copy()
    res, _ = engine()(img_bgr)
    if not res:
        return []
    out = []
    for box, text, score in res:
        try:
            sc = float(score)
        except Exception:
            sc = 1.0
        if sc < SCORE_MIN:
            continue
        text = text.strip()
        if not text:
            continue
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        out.append(((min(ys) + max(ys)) / 2.0, min(xs), text))
    return out

def cluster_lines(items, page_w):
    """把识别框聚成视觉行：按 y_center 排序，相邻 y 差 < 阈值就并入同行。"""
    if not items:
        return []
    items.sort(key=lambda t: t[0])
    # 用相邻 y 间距聚类：同一视觉行的框 y 中心很接近，不同行相差较大
    thr = 18  # 像素（基于 2.4x 渲染，行距一般远大于 18）
    lines = []
    cur = [items[0]]
    for it in items[1:]:
        if it[0] - max(b[0] for b in cur) <= thr:
            cur.append(it)
        else:
            lines.append(cur)
            cur = [it]
    lines.append(cur)
    # 两栏判断：若有很多框的 x 明显分左右两簇，则按右栏先、左栏后的顺序输出
    return lines

def is_two_column(lines, page_w):
    """粗略判断整页是否双栏：x_left 分布是否双峰。"""
    xs = [b[1] for ln in lines for b in ln]
    if len(xs) < 12:
        return False
    left = sum(1 for x in xs if x < page_w * 0.45)
    right = sum(1 for x in xs if x > page_w * 0.55)
    return left >= 4 and right >= 4

def page_to_text(pix, page_w):
    items = ocr_page(pix)
    if not items:
        return ""
    lines = cluster_lines(items, page_w)
    two_col = is_two_column(lines, page_w)
    # 每个 line 内按 x_left 排序
    for ln in lines:
        ln.sort(key=lambda t: t[1])
    if two_col:
        # 右栏（x>0.5w）先输出，再左栏；各自按 y 顺序
        right = [ln for ln in lines if any(b[1] > page_w * 0.5 for b in ln)]
        left = [ln for ln in lines if ln not in right]
        ordered = right + left
    else:
        ordered = lines
    out_lines = []
    for ln in ordered:
        # 同行多框用空格连接（双栏同行、或一行被切两框时）
        seg = [b[2] for b in ln]
        out_lines.append(" ".join(seg) if len(seg) > 1 else seg[0])
    return "\n".join(out_lines)

def process(pdf_path, txt_path):
    doc = pymupdf.open(pdf_path)
    n = doc.page_count
    t0 = time.time()
    with open(txt_path, "w", encoding="utf-8") as fh:
        for pno in range(n):
            try:
                pix = doc[pno].get_pixmap(matrix=pymupdf.Matrix(SCALE, SCALE))
                page_w = pix.width
                body = page_to_text(pix, page_w)
            except Exception as e:
                body = ""
                print(f"  !! 页{pno+1} 异常: {e}", flush=True)
            fh.write(PAGE_MARK.format(pno + 1) + "\n")
            if body:
                fh.write(body + "\n")
            fh.write("\n")
            if (pno + 1) % 20 == 0:
                el = time.time() - t0
                print(f"  [{pdf_path.split('/')[-1]}] {pno+1}/{n}  "
                      f"已用 {el/60:.1f} 分, 均 {el/(pno+1):.2f}s/页", flush=True)
    doc.close()
    el = time.time() - t0
    print(f"完成 {pdf_path} -> {txt_path}  ({n} 页, 总 {el/60:.1f} 分)", flush=True)

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("用法: python src/pku-ocr.py <pdf> <txt>")
        sys.exit(1)
    process(sys.argv[1], sys.argv[2])
