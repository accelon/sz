#!/usr/bin/env python3
"""北大版《中部》OCR 文字 → 可對齊的句子表。

輸入: data/pku/mn1.txt (第 1-80 經), data/pku/mn2.txt (第 81-152 經)
輸出: out/pku-mn-sent.tsv, out/pku-mn-footnotes.tsv, out/pku-mn-anomalies.tsv,
      out/pku-mn-inline-notes.tsv

只讀 txt，不改原始檔。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "pku"
OUT = ROOT / "out"

CJK = r"\u3400-\u9fff"
HEADER = "汉译巴利三藏·经藏·中部"
HEADER_RE = re.compile(r"汉译巴利三藏[·．.]?经藏([·．.]?中部)?")
# 頁眉書眉（奇數頁跑馬經題）可能與正文黏在同一行
RUN_TITLE = re.compile(r"[一二三四五六七八九十〇零○Oo0-9]{1,6}、[^■，。；：？！]{1,15}■")
SUTTA_HEAD = re.compile(rf"^[—–\-]*([一二三四五六七八九十〇零○Oo]{{1,6}})、(.{{1,40}}?)[■·]?\s*$")
PALI_TITLE = re.compile(r"sutta", re.I)
TRANSLATOR = re.compile(r"^[\u4e00-\u9fff、，·‧•・\s（）A-Za-z\.0-9]{1,40}译\s*$")
PAGE_NUM = re.compile(r"^\d{1,4}$")
END_MARK = re.compile(r"^《[^》]{1,30}》第[一二三四五六七八九十]+。?$")
SECTION_END = re.compile(r"^(根本五十|中分五十|后分五十|.*[品分])。$")
LATIN_ONLY = re.compile(r"^[A-Za-zāīūṇṭḍṃṅñĀĪŪṆṬḌṂṄÑ'’\.\-\s]{6,}$")
FOOT_START = re.compile(r"^\s*(?:[\[［【〔]\s*\d{1,2}|[（(]\s*\d{1,2}\s*[\]］】〕)）」』]|[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮])")
# 沒有編號的腳註（編號被 OCR 吃掉）：靠書名/注釋慣用語認
FOOT_KEY = re.compile(r"CBETA|（Ps\.|\(Ps\.|据觉音注|覺音注|见本书第|參見|参见《|参照《|原文作|底本作|校勘记")
# 腳註續行（編號在上一行或已被吃掉）：不可作漢句開頭的字，或短行帶書名/譯法
FOOT_FRAG = re.compile(r"^(?:[》」』）)\]，、。]|[A-Za-z])")


def is_foot_frag(t):
    if FOOT_FRAG.match(t):
        return True
    return len(re.findall(rf"[{CJK}]", t)) <= 25 and bool(re.search(r"》|译法|作「", t))
CONTRIB = re.compile(r"^\d+\.\s*(Ven|Mr|Miss|Ms)\b", re.I)

SECTION_TITLES = {
    "Mulapannasa", "Majjhimapannasa", "Uparipannasa",
    "Mulapariyayavagga", "Sihanadavagga", "Opammavagga", "Mahayamakavagga",
    "Culayamakavagga", "Gahapativagga", "Bhikkhuvagga", "Paribbajakavagga",
    "Rajavagga", "Brahmanavagga", "Devadahavagga", "Anupadavagga",
    "Sunnatavagga", "Vibhangavagga", "Salayatanavagga",
}
CN_NUM = {c: i for i, c in enumerate("零〇○一二三四五六七八九")}


def parse_cn_number(s: str) -> int | None:
    s = s.strip()
    if not s:
        return None
    if "百" in s:
        a, _, b = s.partition("百")
        hundreds = CN_NUM.get(a, 1) if a else 1
        rest = 0
        if b:
            if "十" in b:
                x, _, y = b.partition("十")
                rest = (CN_NUM.get(x, 1) if x else 1) * 10 + (CN_NUM.get(y, 0) if y else 0)
            else:
                rest = CN_NUM.get(b, 0)
        return hundreds * 100 + rest
    if "十" in s:
        a, _, b = s.partition("十")
        tens = CN_NUM.get(a, 1) if a else 1
        ones = CN_NUM.get(b, 0) if b else 0
        return tens * 10 + ones
    if all(c in CN_NUM for c in s):
        v = 0
        for c in s:
            v = v * 10 + CN_NUM[c]
        return v
    return None


def read_pages(path: Path):
    pages = []
    cur = None
    for lineno, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        m = re.match(r"^===== 第 (\d+) 页 =====", raw)
        if m:
            cur = {"page": int(m.group(1)), "lines": []}
            pages.append(cur)
            continue
        if cur is not None:
            cur["lines"].append((lineno, raw.rstrip()))
    return pages


def nonempty(lines):
    return [(i, t.strip()) for i, t in lines if t.strip()]


def is_start_page(ne):
    return any(PALI_TITLE.search(t) for _, t in ne[:4])


def header_index(ne):
    """起始頁上，經名/Pali/譯者/敬禮 的最後一行的索引。"""
    last = -1
    for k, (_, t) in enumerate(ne[:6]):
        if k <= 3 and SUTTA_HEAD.match(t) and "■" not in t:
            last = max(last, k)
        if k <= 3 and PALI_TITLE.search(t):
            last = max(last, k)
        if k <= 3 and TRANSLATOR.match(t) and "。" not in t:
            last = max(last, k)
        if k <= 4 and t.startswith("敬礼"):
            last = max(last, k)
    return last


def clean_line(t):
    """去掉黏在正文行裡的書眉、跑馬經題。"""
    t = HEADER_RE.sub("", t)
    t = RUN_TITLE.sub("", t)
    return t.strip()


def is_top_noise(t):
    if t == HEADER or HEADER_RE.fullmatch(t):
        return True
    if SUTTA_HEAD.match(t):
        return True
    if t.rstrip("■· ").replace(" ", "") in SECTION_TITLES:
        return True
    if t in {"根本五十", "中分五十", "后分五十", "目录"}:
        return True
    return False


def is_noise_line(t):
    if not t:
        return True
    if t == HEADER or t in {"根本五十", "中分五十", "后分五十", "目录"}:
        return True
    if PAGE_NUM.match(t) or END_MARK.match(t) or SECTION_END.match(t):
        return True
    if LATIN_ONLY.match(t):
        return True
    if CONTRIB.match(t) or t.startswith("协助证义"):
        return True
    if re.match(r"^(附录|译后记|版本说明|凡例|目录)", t):
        return True
    return False


SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def strip_inline_notes(s: str, log):
    orig = s

    def bracket(m):
        pre = m.string[max(0, m.start() - 1): m.start()]
        post = m.string[m.end(): m.end() + 1]
        # （1）他 這種列表序號保留
        if m.group(0)[0] in "（(" and re.match(rf"[{CJK}]", post or "") and (pre == "" or pre in "：。；\n"):
            return m.group(0)
        return ""

    s = s.translate(SUPERSCRIPT)
    s = re.sub(rf"^\d{{1,2}}(?=[{CJK}「『])", "", s)          # 行首腳註號
    s = re.sub(rf"[\[［【〔(（]{{1}}\s*\d{{1,2}}\s*[\]］】〕)）」』]{{1}}", bracket, s)
    s = re.sub(r"\d{1,2}\s*[\]］】〕)）」』]", "", s)          # 2) 3} 4】 5］
    s = re.sub(rf"[\[［【〔]\s*\d{{1,2}}(?=[{CJK}，。；：、,，\s])", "", s)  # [1 邪見
    s = re.sub(
        rf"(?<=[{CJK}])\d{{1,2}}(?!\d)(?!年|月|日|页|頁|卷|世纪|年代|岁|歲|人|位|种|次|分|秒|倍|万|千|百|十)",
        "",
        s,
    )
    s = re.sub(r"[（(]\s*[）)]", "", s)
    if s != orig:
        log.append((orig, s))
    return s


def normalize_text(s: str) -> str:
    s = s.translate(str.maketrans({"“": "「", "”": "」", "‘": "『", "’": "』",
                                   "{": "「", "}": "」"}))
    s = re.sub(rf"(?<=[{CJK}]),(?=[{CJK}「『])", "，", s)
    s = re.sub(rf"(?<=[{CJK}]);(?=[{CJK}「『])", "；", s)
    s = re.sub(rf"(?<=[{CJK}]):(?=[{CJK}「『])", "：", s)
    s = re.sub(rf"(?<=[{CJK}])\?(?=[{CJK}「『])", "？", s)
    s = re.sub(rf"(?<=[{CJK}])!(?=[{CJK}「『])", "！", s)
    s = re.sub(rf"(?<=[{CJK}「『])\s+(?=[{CJK}「『])", "", s)
    s = re.sub(r"\s+(?=[，。；：！？、）」』])", "", s)
    return s.strip()


TERM_END = re.compile(r"[。！？」』；…）)]$")


def build_units(texts):
    """散文視覺行接成句；偈頌行（短、行末有標點）保留為獨立單位。

    texts 為 (page, ln, text)。跨頁時若上一頁最後一行沒有句末標點，
    表示句子未完，下一頁首行必須接上（OCR 會在頁界斷句）。
    """
    units = []
    buf = ""
    prev_page = None
    prev_t = ""
    for page, _, t in texts:
        cont = page != prev_page and bool(prev_t) and not TERM_END.search(prev_t)
        cjklen = len(re.findall(rf"[{CJK}]", t))
        # 短行只有在「句已收尾」時才算偈頌；否則它是上一句被 OCR 折行的續行
        verse = (cjklen <= 22 and re.search(r"[，。；！？：]$", t)
                 and not cont and (not buf or bool(TERM_END.search(buf))))
        if verse:
            if buf:
                units.append(buf)
                buf = ""
            units.append(t)
        else:
            buf += t
        prev_page, prev_t = page, t
    if buf:
        units.append(buf)
    return units


def split_sentences(text: str):
    parts = re.split(r"(?<=[。！？])", text)
    out = []
    carry = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        # 開頭的收尾引號應歸前句
        m = re.match(r"^([」』）]+)(.*)$", p)
        if m and out:
            out[-1] += m.group(1)
            p = m.group(2).strip()
            if not p:
                continue
        p = re.sub(r"^[，。；：、]+", "", p).strip()
        if p and re.search(rf"[{CJK}]", p):
            out.append(p)
    return out


def main():
    OUT.mkdir(exist_ok=True)
    sent_rows = []
    foot_rows = []
    anomalies = []
    inline_log = []
    titles = []

    for fname, vol in [("mn1.txt", 1), ("mn2.txt", 2)]:
        pages = read_pages(DATA / fname)
        base = 0 if vol == 1 else 80
        starts = [p for p in pages if is_start_page(nonempty(p["lines"]))]

        for idx, pg in enumerate(starts):
            ne = nonempty(pg["lines"])
            global_no = base + idx + 1
            head_txt = ne[0][1] if ne else ""
            m = SUTTA_HEAD.match(head_txt)
            head_no = parse_cn_number(m.group(1)) if m else None
            if head_no is not None and head_no != global_no:
                anomalies.append((fname, pg["page"], "heading-number", f"{head_no} != {global_no} | {head_txt}"))

        for idx, pg in enumerate(starts):
            sutta = base + idx + 1
            start_page = pg["page"]
            end_page = starts[idx + 1]["page"] if idx + 1 < len(starts) else pages[-1]["page"] + 1
            texts = []
            done = False
            ne0 = nonempty(pg["lines"])
            hi0 = header_index(ne0)
            cn_title, pali_title, trans = "", "", ""
            for _, t in ne0[: hi0 + 1]:
                t2 = clean_line(t).strip("■· ")
                if SUTTA_HEAD.match(t2):
                    cn_title = SUTTA_HEAD.match(t2).group(2).strip("■· ")
                elif PALI_TITLE.search(t2):
                    pali_title = t2
                elif TRANSLATOR.match(t2):
                    trans = t2
            titles.append((sutta, cn_title, pali_title, trans))
            for p in pages:
                if done:
                    break
                if not (start_page <= p["page"] < end_page):
                    continue
                ne = nonempty(p["lines"])
                if not ne:
                    continue
                skip = 0
                if p["page"] == start_page:
                    hi = header_index(ne)
                    skip = hi + 1
                elif ne and is_top_noise(ne[0][1]):
                    skip = 1
                # 頁尾頁碼
                while ne and PAGE_NUM.match(ne[-1][1]):
                    ne = ne[:-1]
                # 腳註從第一個標記到頁尾（有些腳註編號被 OCR 吃掉，靠注釋慣用語認）
                foot_at = None
                for k in range(skip, len(ne)):
                    if FOOT_START.match(ne[k][1]) or FOOT_KEY.search(ne[k][1]):
                        foot_at = k
                        break
                if foot_at is not None:
                    # 有一類腳註續行沒有編號、也不含慣用語，緊貼在腳註塊前面；
                    # 以「不能作漢句開頭」的字判定，往前吸收。
                    while (foot_at - 1 > skip and is_foot_frag(ne[foot_at - 1][1])
                           and not TERM_END.search(ne[foot_at - 2][1])):
                        foot_at -= 1
                        anomalies.append((fname, p["page"], "foot-frag", ne[foot_at][1][:40]))
                    foot_rows.append((fname, p["page"], " | ".join(t for _, t in ne[foot_at:])))
                body = ne[skip:foot_at]
                for k, (ln, t) in enumerate(body):
                    t = clean_line(t)
                    if END_MARK.match(t):
                        done = True
                        break
                    if is_noise_line(t):
                        continue
                    texts.append((p["page"], ln, t))
            units = build_units(texts)
            sents = []
            stopped = False
            for u in units:
                if stopped:
                    break
                # 經末題記之後（附錄、索引、譯後記）不要
                em = re.search(r"《[^》]{1,30}》第[一二三四五六七八九十]+。?", u)
                if em:
                    u = u[: em.start()]
                    stopped = True
                u = strip_inline_notes(u, inline_log)
                u = normalize_text(u)
                for s in split_sentences(u):
                    if END_MARK.match(s) or SECTION_END.match(s):
                        continue
                    sents.append(s)
            for j, s in enumerate(sents, 1):
                sent_rows.append((fname, sutta, j, len(s), s))
            anomalies.append((fname, start_page, "sutta", f"{sutta} pages {start_page}-{end_page-1} sents {len(sents)}"))

    OUT.joinpath("pku-mn-sent.tsv").write_text(
        "file\tsutta\tseq\tlen\ttext\n"
        + "\n".join(f"{f}\t{s}\t{j}\t{ln}\t{t}" for f, s, j, ln, t in sent_rows)
        + "\n",
        encoding="utf-8",
    )
    OUT.joinpath("pku-mn-footnotes.tsv").write_text(
        "file\tpage\ttext\n" + "\n".join(f"{f}\t{p}\t{t}" for f, p, t in foot_rows) + "\n",
        encoding="utf-8",
    )
    OUT.joinpath("pku-mn-anomalies.tsv").write_text(
        "\n".join(f"{f}\t{p}\t{k}\t{t}" for f, p, k, t in anomalies) + "\n",
        encoding="utf-8",
    )
    OUT.joinpath("pku-mn-inline-notes.tsv").write_text(
        "before\tafter\n" + "\n".join(f"{a}\t{b}" for a, b in inline_log) + "\n",
        encoding="utf-8",
    )
    OUT.joinpath("pku-mn-titles.tsv").write_text(
        "sutta\tcn\tpali\ttranslator\n"
        + "\n".join(f"{s}\t{c}\t{p}\t{t}" for s, c, p, t in titles) + "\n",
        encoding="utf-8",
    )
    print("sentences", len(sent_rows), "footnote blocks", len(foot_rows), "anomalies", len(anomalies))
    print("suttas", len({(f, s) for f, s, _, _, _ in sent_rows}))


if __name__ == "__main__":
    main()
