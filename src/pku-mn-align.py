#!/usr/bin/env python3
"""把 pku 每經的句子排到 ccc 的行格上（單調 DP）。

輸入: data/ccc/mn{1,2,3}.xml（行格）、data/yh/mn{1,2,3}.xml（第二參考）、
      out/pku-mn-sent.tsv（北大 OCR 句表）
輸出: out/pku-mn-align.tsv （sutta / slot 序 / 行號 / 分數 / ccc 文 / pku 文）

只讀 data/，產物寫 out/。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import zhconv

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "out"

CJK_RE = re.compile(r"[\u3400-\u9fff]")
STRUCT = re.compile(
    r"^(?:<([^/>\s]+)(?:\s[^>]*)?/>|<([^/>\s]+)(?:\s[^>]*)?>[^<]*</\2>)"
)
TAG_RE = re.compile(r"<[^>]*>")
NOTE_RE = re.compile(r"<註[^>]*/>")
ELLIPSIS_RE = re.compile(r"[（(][·…\.]{2,}[）)]|…+|·{2,}|\.{3,}")


def parse_lines(path: Path):
    """回傳每一行 (abs_lineno, 結構標籤前綴, 正文)，正文已去 <註>。"""
    out = []
    for i, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw
        prefix = ""
        while True:
            m = STRUCT.match(line)
            if not m:
                break
            prefix += m.group(0)
            line = line[m.end():]
        # 少數行在標籤前有殘字（如「3.遊行者品<小節>…<塊 …/>」），把標籤挑出來
        parts = re.split(r"(<小節[^>]*>[^<]*</小節>|<塊 [^>]*/>|<段 [^>]*/>)", line)
        if len(parts) > 1:
            prefix += parts[0] + "".join(parts[1::2])
            line = parts[-1]
        text = NOTE_RE.sub("", line)
        if TAG_RE.search(text) and not text.strip():
            text = ""
        out.append((i, prefix, text))
    return out


def blocks_from(lines):
    blocks = []
    cur = None
    for ln, prefix, text in lines:
        bm = re.search(r'<塊 id="(m\d+)"', prefix)
        if bm:
            cur = {"id": bm.group(1), "lines": []}
            blocks.append(cur)
        if cur is not None:
            cur["lines"].append((ln, prefix, text))
    return blocks


def parse_ccc(path: Path):
    """回傳 blocks: [ {id, lines: [(abs_lineno, prefix, text)]} ]"""
    return blocks_from(parse_lines(path))


def norm(s: str) -> str:
    s = NOTE_RE.sub("", s)
    s = TAG_RE.sub("", s)
    s = zhconv.convert(s, "zh-cn")
    s = ELLIPSIS_RE.sub("", s)
    return "".join(CJK_RE.findall(s))


def bigrams(s: str):
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}


def dice(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    A, B = bigrams(a), bigrams(b)
    return 2.0 * len(A & B) / (len(A) + len(B))


def dice_uni(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    A, B = set(a), set(b)
    return 2.0 * len(A & B) / (len(A) + len(B))


def sim_pair(a: str, b: str) -> float:
    return max(dice(a, b), 0.55 * dice_uni(a, b))


def load_sentences():
    per = {}
    path = OUT / "pku-mn-sent.tsv"
    for ln in path.read_text(encoding="utf-8").splitlines()[1:]:
        f, s, j, ln_, t = ln.split("\t", 4)
        per.setdefault(int(s), []).append(t)
    return per


MATCH_BASELINE = 0.15     # 低於此相似度的配對不值得佔一行
EMPTY_PENALTY = 0.0       # 留空一行的代價（已由 baseline 抵銷）
MERGE_PENALTY = 0.30      # 兩句擠同一行的代價


def align(sents, slots, refslots):
    """單調指派；回傳每個 slot 的 (sentence_idx or None, score)。"""
    n, k = len(sents), len(slots)
    S = [norm(s) for s in sents]
    L = [norm(t) for t in slots]
    R = [norm(t) for t in refslots]
    # 相似度：ccc 與 yh 兩邊取平均；允許北大一句對 ccc 兩行（節略/合併）
    sim = [[0.0] * k for _ in range(n)]
    for i in range(n):
        si = S[i]
        for j in range(k):
            best = 0.0
            ccat = rcat = ""
            for w in range(2):
                if j + w >= k:
                    break
                ccat += L[j + w]
                rcat += R[j + w]
                v = 0.5 * sim_pair(si, ccat) + 0.5 * sim_pair(si, rcat) if rcat else sim_pair(si, ccat)
                if v > best:
                    best = v
            sim[i][j] = best

    NEG = -1e9
    dp = [[NEG] * (k + 1) for _ in range(n + 1)]
    back = [[0] * (k + 1) for _ in range(n + 1)]  # 0=留空, 1=放新行, 2=併入本行
    dp[0][0] = 0.0
    for j in range(1, k + 1):
        dp[0][j] = dp[0][j - 1] - EMPTY_PENALTY
        back[0][j] = 0
    for i in range(1, n + 1):
        for j in range(1, k + 1):
            best = dp[i][j - 1] - EMPTY_PENALTY
            b = 0
            cand = dp[i - 1][j - 1] + sim[i - 1][j - 1] - MATCH_BASELINE
            if cand > best:
                best, b = cand, 1
            cand = dp[i - 1][j] + sim[i - 1][j - 1] - MATCH_BASELINE - MERGE_PENALTY
            if cand > best:
                best, b = cand, 2
            dp[i][j] = best
            back[i][j] = b
    # traceback
    assign = [[] for _ in range(k)]
    i, j = n, k
    while i > 0 and j > 0:
        b = back[i][j]
        if b:
            assign[j - 1].append(i - 1)
            i -= 1
            if b == 1:
                j -= 1
        else:
            j -= 1
    for a in assign:
        a.reverse()
    return assign, sim


QUOTE_OPEN = "「『“"
QUOTE_CLOSE = "」』”"
VERSE_MAX = 15
VERSE_END = tuple("，,；;、。")
CLOSERS = "」』”’）)】"


def split_quoted(text: str, ccc_text: str, hz_text: str, ccc_next: str = ""):
    """一句 =「說話引導＋引文」而本行明顯長於其他譯本時，切成 (引導, 引文)。

    只在下一行北大留空、但 ccc 有字時呼叫：那個空行原本就該放引文。
    引文很短時（<12 字）只在 ccc 下一行也以引號開頭才切，避免猜到別的句子上。
    """
    if not text.strip() or not ccc_text.strip():
        return None
    n = len(CJK_RE.findall(text))
    hc = len(CJK_RE.findall(ccc_text))
    hn = len(CJK_RE.findall(hz_text))
    cn = len(CJK_RE.findall(ccc_next))
    ref = max(hc, hn)
    total_ok = n >= 1.5 * ref and n - ref >= 6
    ccc_next_quoted = ccc_next.lstrip()[:1] in QUOTE_OPEN
    for m in re.finditer(f"[{QUOTE_OPEN}]", text):
        pre, tail = text[:m.start()], text[m.start():]
        tn = len(CJK_RE.findall(tail))
        if not pre.strip() or tn < 4 or (tn < 12 and not ccc_next_quoted):
            continue
        if not pre.rstrip().endswith(("：", ":")):
            continue
        # 引號在尾段已收掉、後面還有字 → 這是句中引文，不是斷行點
        cm = re.search(f"[{QUOTE_CLOSE}]", tail)
        if cm and len(CJK_RE.findall(tail[cm.end():])) >= 2:
            continue
        # hz 下一行是引文本身（很長），總長比會失真；改看「引導 vs ccc 引導、
        # 引文 vs ccc 引文」兩段是否各自對得上
        hp = len(CJK_RE.findall(pre))
        part_ok = hp >= 0.4 * hc and hp <= 3.0 * hc and cn > 0 and tn >= 0.3 * cn
        if total_ok or part_ok:
            return pre, tail
    return None


def _clean(t: str) -> str:
    return TAG_RE.sub("", t).strip().rstrip(CLOSERS)


def _verse_like(t: str) -> bool:
    s = _clean(t)
    if not s or s.startswith(("舍利弗", "舍利子", "諸比丘", "比丘們", "阿難", "世尊")):
        return False
    return len(CJK_RE.findall(s)) <= VERSE_MAX and s.endswith(VERSE_END)


def _ends_colon(t: str) -> bool:
    return _clean(t).endswith(("：", ":"))


def _split_clauses(t: str):
    parts = re.findall(r"[^，,；;。]+[，,；;。]?", t)
    if not parts:
        return []
    used = sum(len(p) for p in parts)
    if used < len(t):
        parts[-1] += t[used:]
    return [p.strip() for p in parts if CJK_RE.search(p)]


def fill_verse(slots, text_lines):
    """ccc 把偈頌排成多條短行、北大卻把幾句併成一兩行時，按標點一對一填回。

    只認「引導句以：收尾、下一行是引號開頭的短句」這種偈頌起頭，
    免得把「信、戒、聞、施捨、慧」這類同句折行的散文列舉也重排；
    且切出的句數要剛好等於 ccc 短行數。
    """
    changed = {}
    i = 0
    while i < len(slots):
        if not _verse_like(slots[i][2]):
            i += 1
            continue
        j = i
        while j + 1 < len(slots) and _verse_like(slots[j + 1][2]):
            j += 1
        run = slots[i:j + 1]
        intro = (
            i > 0
            and _ends_colon(slots[i - 1][2])
            and _clean(run[0][2]).startswith(tuple(QUOTE_OPEN))
        )
        if len(run) >= 2 and intro:
            filled = [ln for ln, _, _ in run if text_lines.get(ln)]
            tail, prev_ln = "", None
            if i > 0 and _ends_colon(slots[i - 1][2]):
                pln = slots[i - 1][0]
                pt = text_lines.get(pln, "")
                m = re.search(f"[：:]([{QUOTE_OPEN}])", pt)
                if m:
                    prev_ln, tail = pln, pt[m.end() - 1:]
            if filled or tail:
                body = tail + "".join(text_lines.get(ln, "") for ln, _, _ in run)
                clauses = _split_clauses(body)
                if (len(clauses) == len(run)
                        and all(len(CJK_RE.findall(c)) >= 2 for c in clauses)):
                    if prev_ln:
                        keep = text_lines[prev_ln][:len(text_lines[prev_ln]) - len(tail)]
                        if keep != text_lines[prev_ln]:
                            text_lines[prev_ln] = keep
                            changed[prev_ln] = keep
                    for (ln, _, _), c in zip(run, clauses):
                        if text_lines.get(ln) != c:
                            text_lines[ln] = c
                            changed[ln] = c
        i = j + 1
    return changed


def _enum_split(t: str):
    """以「；」切出並列項（保留句末標點）。"""
    return [p.strip() for p in re.findall(r"[^；;]+[；;]?", t) if CJK_RE.search(p)]


def fill_enum(slots, text_lines):
    """ccc 把同一長句的並列項排成一行一項、北大卻連寫成一行時，按「；」切回。

    只在：本行有字、後面連續 >=2 行北大留空而 ccc 有字、run 的倒數第二行以前
    都以「；」收尾（最後一行以「，」或「。」收尾），切出的項數剛好等於行數，
    且各項長度相近時採用。OCR 偶把「；」認成「，他们」或「：他们」，可補切一次。
    """
    changed = {}
    i = 0
    while i < len(slots) - 2:
        ln0 = slots[i][0]
        if not text_lines.get(ln0):
            i += 1
            continue
        j = i + 1
        while (j < len(slots) and not text_lines.get(slots[j][0])
               and norm(slots[j][2])):
            j += 1
        m = j - i - 1
        if m < 2:
            i += 1
            continue
        run_ccc = [_clean(slots[k][2]) for k in range(i, j)]
        if not all(t.endswith(("；", ";")) for t in run_ccc[:-1]):
            i += 1
            continue
        if not run_ccc[-1].endswith(("，", ",", "。", "」")):
            i += 1
            continue
        parts = _enum_split(text_lines[ln0])
        if len(parts) < m + 1:
            cand = []
            for k, p in enumerate(parts):
                seg = re.split(r"(?<=[，,：:])(?=他们|他們)", p)
                if len(seg) > 1:
                    cand.append((k, seg))
            if len(cand) == 1:
                k, seg = cand[0]
                parts[k:k + 1] = [x.strip() for x in seg if CJK_RE.search(x)]
        if len(parts) != m + 1:
            i += 1
            continue
        lens = [len(CJK_RE.findall(p)) for p in parts]
        if min(lens) < 6 or max(lens) > 4 * min(lens):
            i += 1
            continue
        for k, p in enumerate(parts):
            ln = slots[i + k][0]
            if text_lines.get(ln) != p:
                text_lines[ln] = p
                changed[ln] = p
        i = j
    return changed


def load_titles():
    path = OUT / "pku-mn-titles.tsv"
    titles = {}
    for ln in path.read_text(encoding="utf-8").splitlines()[1:]:
        s, cn, pali, tr = ln.split("\t")
        titles[int(s)] = (cn, pali, tr)
    return titles


def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def emit_file(fn: str, lines, text_lines, titles):
    """用 ccc 的行格骨架輸出 pku XML（行數、段/塊標記位置完全不動）。"""
    out = []
    for i, (ln, prefix, text) in enumerate(lines, 1):
        bm = re.search(r'<塊 id="(m\d+)"', prefix)
        if bm:
            m = int(bm.group(1)[1:])
            cn = titles.get(m, ("", "", ""))[0]
            if cn:
                prefix = re.sub(
                    r'(<塊 id="m\d+" n=")[^"]*(")',
                    lambda x: x.group(1) + esc(cn) + x.group(2),
                    prefix,
                )
        out.append(prefix + text_lines.get(i, ""))
    (DATA / "pku" / fn).write_text("\n".join(out) + "\n", encoding="utf-8")
    return len(out)


def main():
    sent = load_sentences()
    titles = load_titles()
    files = ["mn1.xml", "mn2.xml", "mn3.xml"]
    stats = []
    rows = []
    for fn in files:
        lines = parse_lines(DATA / "ccc" / fn)
        blocks = blocks_from(lines)
        yh_blocks = {b["id"]: b for b in parse_ccc(DATA / "yh" / fn)}
        hz_blocks = {b["id"]: b for b in parse_ccc(DATA / "hz" / fn)}
        text_lines = {}
        n_split = 0
        n_verse = 0
        n_enum = 0
        for b in blocks:
            m = int(b["id"][1:])
            slots = [(ln, prefix, text) for ln, prefix, text in b["lines"] if text.strip()]
            if not slots:
                continue
            yhb = yh_blocks.get(b["id"])
            # yh 與 ccc 行號對齊；yh 有補空行，不可用「非空行序」對位
            yhmap = {ln: t for ln, _, t in yhb["lines"]} if yhb else {}
            hzb = hz_blocks.get(b["id"])
            hzmap = {ln: t for ln, _, t in hzb["lines"]} if hzb else {}
            ref = [yhmap.get(ln, "") for ln, _, _ in slots]
            sents = sent.get(m, [])
            if not sents:
                continue
            assign, sim = align(sents, [t for _, _, t in slots], ref)
            for j, grp in enumerate(assign):
                if grp:
                    text_lines[slots[j][0]] = "".join(sents[i] for i in grp)
            # 引文切行：本行明顯長於其他譯本、下一行北大留空但 ccc 有字
            splits = {}
            for j in range(len(slots) - 1):
                ln, _, ctext = slots[j]
                nxt = slots[j + 1][0]
                if ln not in text_lines or nxt in text_lines:
                    continue
                if not norm(slots[j + 1][2]):
                    continue
                sp = split_quoted(text_lines[ln], ctext, hzmap.get(nxt, ""), slots[j + 1][2])
                if sp:
                    text_lines[ln], text_lines[nxt] = sp
                    splits[j] = sp
                    n_split += 1
            verse_changed = fill_verse(slots, text_lines)
            n_verse += len(verse_changed)
            enum_changed = fill_enum(slots, text_lines)
            n_enum += len(enum_changed)
            used = [a for grp in assign for a in grp]
            missing = sorted(set(range(len(sents))) - set(used))
            pairs = [(j, a) for j, grp in enumerate(assign) for a in grp]
            scores = [sim[a][j] for j, a in pairs]
            good = sum(1 for x in scores if x >= 0.25)
            stats.append((m, len(sents), len(slots), len(used), len(missing),
                          sum(scores) / len(scores) if scores else 0, good))
            for j, a in pairs:
                ln, prefix, ctext = slots[j]
                rows.append((m, j, ln, f"{sim[a][j]:.3f}", norm(ctext), sents[a]))
            for j, (pre, tail) in splits.items():
                rows.append((m, j + 1, slots[j + 1][0], "split",
                             norm(slots[j + 1][2]), tail))
            for j, (ln, _, ctext) in enumerate(slots):
                if ln in verse_changed:
                    rows.append((m, j, ln, "verse", norm(ctext), verse_changed[ln]))
                if ln in enum_changed:
                    rows.append((m, j, ln, "enum", norm(ctext), enum_changed[ln]))
            for a in missing:
                rows.append((m, -1, -1, "0.000", "", sents[a]))
        n_out = emit_file(fn, lines, text_lines, titles)
        print(f"{fn}: lines out {n_out} (ccc {len(lines)}) quote-splits {n_split} verse-lines {n_verse} enum-lines {n_enum}")

    OUT.joinpath("pku-mn-align.tsv").write_text(
        "sutta\tslot\tline\tscore\tccc\tpku\n"
        + "\n".join(f"{m}\t{j}\t{ln}\t{sc}\t{c}\t{p}" for m, j, ln, sc, c, p in rows)
        + "\n",
        encoding="utf-8",
    )
    print("sutta\tsents\tslots\tused\tmissing\tmean\tgood(>=.25)")
    for r in stats:
        print(f"m{r[0]}\t{r[1]}\t{r[2]}\t{r[3]}\t{r[4]}\t{r[5]:.2f}\t{r[6]}")
    tot_s = sum(r[1] for r in stats)
    tot_u = sum(r[3] for r in stats)
    print(f"TOTAL sents={tot_s} used={tot_u} missing={tot_s - tot_u}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
