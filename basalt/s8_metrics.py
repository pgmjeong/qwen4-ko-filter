#!/usr/bin/env python3
"""HANDOFF-basalt-sysprompt-s8.md 라절의 혼입 집계.

답변에서는 코드 블록(```)과 인라인 코드(`...`)를 뺀 산문만 센다. 생각 구간은 전체를 센다.

- kana      : U+3040 ~ 30FF 글자 수
- latin_acc : U+00C0 ~ 024F, U+1E00 ~ 1EFF 의 글자(문자 범주 L)가 든 낱말 수 (nào, café). × ÷ 같은 기호는 세지 않음
- han       : U+3400 ~ 4DBF, U+4E00 ~ 9FFF, U+F900 ~ FAFF 글자 수
- han_ext   : U+20000 이후 한자(확장 B ~) 글자 수
- mixed     : 위 넷 중 하나라도 있으면 True
- per10k    : 산문 1만 자당 (kana + latin_acc + han + han_ext)

표준 라이브러리만 쓴다.
"""
import re
import unicodedata

FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
INLINE = re.compile(r"`[^`\n]*`")
KANA = re.compile(r"[぀-ヿ]")
HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
HAN_EXT = re.compile(r"[\U00020000-\U0003FFFF]")
WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
MIXED_CHAR = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿\U00020000-\U0003FFFF]")


def prose(text):
    """코드 블록과 인라인 코드를 뺀 산문."""
    return INLINE.sub(" ", FENCE.sub("\n", text or ""))


def _acc(ch):
    o = ord(ch)
    return (0xC0 <= o <= 0x24F or 0x1E00 <= o <= 0x1EFF) and unicodedata.category(ch).startswith("L")


def latin_acc_words(text):
    out = []
    for m in WORD.finditer(text or ""):
        w = m.group(0)
        if any(_acc(ch) for ch in w):
            # 한글과 붙은 경우(예: "nào도")는 라틴 부분만 남긴다
            lat = "".join(ch for ch in w if ch.isascii() or _acc(ch))
            out.append((m.start(), m.end(), lat or w))
    return out


def count(text):
    text = text or ""
    acc = latin_acc_words(text)
    c = {"chars": len(text), "kana": len(KANA.findall(text)), "latin_acc": len(acc), "han": len(HAN.findall(text)),
         "han_ext": len(HAN_EXT.findall(text))}
    tot = c["kana"] + c["latin_acc"] + c["han"] + c["han_ext"]
    c["mixed"] = tot > 0
    c["total"] = tot
    c["latin_acc_words"] = sorted({w for _, _, w in acc})
    return c


def examples(text, width=40, limit=20):
    """혼입 자리를 앞뒤 글자와 함께. 가까운 자리는 하나로 묶는다."""
    text = text or ""
    spots = [(m.start(), m.end()) for m in MIXED_CHAR.finditer(text)] + [(s, e) for s, e, _ in latin_acc_words(text)]
    spots.sort()
    out, last = [], -10 ** 9
    for s, e in spots:
        if s <= last + width:
            continue
        out.append(text[max(0, s - width):e + width].replace("\n", " ⏎ "))
        last = e
        if len(out) >= limit:
            break
    return out


def measure(answer, thinking):
    """답변(산문만)과 생각 구간을 따로 잰 결과."""
    p = prose(answer)
    return {"answer": dict(count(p), examples=examples(p)), "thinking": dict(count(thinking), examples=examples(thinking))}


def aggregate(ms, part="answer"):
    """measure() 결과 목록을 합친다."""
    keys = ("chars", "kana", "latin_acc", "han", "han_ext", "total")
    agg = {k: sum(m[part][k] for m in ms) for k in keys}
    agg["n"] = len(ms)
    agg["mixed_answers"] = sum(1 for m in ms if m[part]["mixed"])
    agg["per10k"] = round(agg["total"] * 10000 / agg["chars"], 2) if agg["chars"] else 0.0
    words = {}
    for m in ms:
        for w in m[part]["latin_acc_words"]:
            words[w] = words.get(w, 0) + 1
    agg["latin_acc_words"] = dict(sorted(words.items(), key=lambda x: -x[1]))
    return agg


if __name__ == "__main__":
    t = "문제: 위 1)·2) nào도 못 맞으면 null입니다. null != \"\" → 常に true → 무조건 참. `café` 는 코드. ```\nx = 'nào'\n```"
    import json
    print(json.dumps(measure(t, "Heijō jīntiān ひらがな"), ensure_ascii=False, indent=1))
