#!/usr/bin/env python3
"""시험용 HWPX 문서를 만든다 (HANDOFF-basalt-coding.md 다).

    python basalt/coding_fixtures/make_hwpx.py

같은 폴더에 section0.xml 과 sample.hwpx 를 쓴다. 한컴오피스 없이 공개된 OWPML(KS X 6101) 구조를 따라
손으로 만든 것이라, 실제 한글 프로그램으로 열어 보지는 않았다. 문서 본문에는 한자를 넣지 않는다.
표준 라이브러리만 쓴다. 같은 입력이면 같은 바이트를 만든다(ZIP 시각 고정).
"""
import os
import zipfile
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))

NS = ('xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
      'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
      'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
      'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" '
      'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"')

# (문단 모양, 글자 모양, 글) . 문단 모양 0 = 본문, 1 = 제목, 2 = 소제목. 글자 모양 0 = 본문, 1 = 굵게
PARAS = [
    (1, 1, "2026년 지역 디지털 역량 강화 사업 추진 계획"),
    (2, 1, "1. 추진 배경"),
    (0, 0, "지역 주민의 디지털 격차가 심화됨에 따라 고령층과 취약 계층을 대상으로 한 체계적인 교육 지원이 필요하다."),
    (2, 1, "2. 사업 목표"),
    (0, 0, "읍면동 단위 교육 거점을 지정하여 연간 1,200명 이상의 주민에게 기초 디지털 교육을 제공한다."),
    (0, 0, "교육 수료자 가운데 희망자를 선발하여 마을 디지털 안내사로 양성하고 지역 내 상시 지원 체계를 구축한다."),
    (2, 1, "3. 세부 추진 일정 및 예산"),
    (0, 0, "세부 추진 일정과 소요 예산은 다음 표와 같으며, 집행 실적에 따라 분기별로 조정할 수 있다."),
    ("TABLE", None, None),
    (2, 1, "4. 기대 효과"),
    (0, 0, "주민의 공공 서비스 접근성이 향상되고 민원 처리 기간이 단축될 것으로 예상된다."),
    (2, 1, "5. 행정 사항"),
    (0, 0, "각 읍면동은 교육 수요 조사 결과를 3월 말까지 제출하고, 담당 부서는 분기별 추진 실적을 점검한다."),
]

TABLE = [
    ["구분", "추진 기간", "예산(만 원)"],
    ["교육 거점 지정", "1월 ~ 3월", "1,200"],
    ["주민 교육 운영", "7월 ~ 11월", "4,800"],
    ["성과 평가", "12월", "600"],
]


def para(pid, ppr, cpr, text, indent="  "):
    return ('%s<hp:p id="%d" paraPrIDRef="%d" styleIDRef="0">'
            '<hp:run charPrIDRef="%d"><hp:t>%s</hp:t></hp:run></hp:p>\n' % (indent, pid, ppr, cpr, escape(text)))


def table(pid):
    widths = [14000, 14000, 14520]
    rows = []
    for r, cells in enumerate(TABLE):
        tcs = []
        for c, text in enumerate(cells):
            cpr = 1 if r == 0 else 0
            tcs.append(
                '<hp:tc header="%d" borderFillIDRef="3">'
                '<hp:subList vertAlign="CENTER">'
                '<hp:p id="%d" paraPrIDRef="3" styleIDRef="0">'
                '<hp:run charPrIDRef="%d"><hp:t>%s</hp:t></hp:run></hp:p></hp:subList>'
                '<hp:cellAddr colAddr="%d" rowAddr="%d"/><hp:cellSz width="%d" height="1800"/></hp:tc>'
                % (1 if r == 0 else 0, 100 + r * 10 + c, cpr, escape(text), c, r, widths[c]))
        rows.append('      <hp:tr>%s</hp:tr>\n' % "".join(tcs))
    return ('  <hp:p id="%d" paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0">\n'
            '    <hp:tbl id="900" rowCnt="%d" colCnt="3" cellSpacing="0" borderFillIDRef="3" noAdjust="0">\n'
            '      <hp:sz width="42520" widthRelTo="ABSOLUTE" height="%d" heightRelTo="ABSOLUTE" protect="0"/>\n'
            '%s    </hp:tbl>\n  </hp:run></hp:p>\n' % (pid, len(TABLE), 1800 * len(TABLE), "".join(rows)))


def section_xml():
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n', '<hs:sec %s>\n' % NS]
    for i, (ppr, cpr, text) in enumerate(PARAS):
        pid = i + 1
        out.append(table(pid) if ppr == "TABLE" else para(pid, ppr, cpr, text))
    out.append('</hs:sec>\n')
    return "".join(out)


HEADER = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<hh:head %s version="1.4" secCnt="1">
  <hh:beginNum page="1" footnote="1" endnote="1" pic="1" tbl="1" equation="1"/>
  <hh:refList>
    <hh:fontfaces itemCnt="1"><hh:fontface lang="HANGUL" fontCnt="1"><hh:font id="0" face="함초롬바탕" type="TTF" isEmbedded="0"/></hh:fontface></hh:fontfaces>
    <hh:borderFills itemCnt="1"><hh:borderFill id="3" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0"/></hh:borderFills>
    <hh:charProperties itemCnt="2">
      <hh:charPr id="0" height="1000" textColor="#000000" shadeColor="none" useFontSpace="0" useKerning="0" symMark="NONE" borderFillIDRef="3"/>
      <hh:charPr id="1" height="1100" textColor="#000000" shadeColor="none" useFontSpace="0" useKerning="0" symMark="NONE" borderFillIDRef="3"><hh:bold/></hh:charPr>
    </hh:charProperties>
    <hh:paraProperties itemCnt="4">
      <hh:paraPr id="0" tabPrIDRef="0" condense="0"><hh:align horizontal="JUSTIFY" vertical="BASELINE"/></hh:paraPr>
      <hh:paraPr id="1" tabPrIDRef="0" condense="0"><hh:align horizontal="CENTER" vertical="BASELINE"/></hh:paraPr>
      <hh:paraPr id="2" tabPrIDRef="0" condense="0"><hh:align horizontal="LEFT" vertical="BASELINE"/></hh:paraPr>
      <hh:paraPr id="3" tabPrIDRef="0" condense="0"><hh:align horizontal="CENTER" vertical="CENTER"/></hh:paraPr>
    </hh:paraProperties>
    <hh:styles itemCnt="1"><hh:style id="0" type="PARA" name="바탕글" engName="Normal" paraPrIDRef="0" charPrIDRef="0" nextStyleIDRef="0" langID="1042"/></hh:styles>
  </hh:refList>
</hh:head>
''' % NS

CONTAINER = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf">
  <ocf:rootfiles><ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/></ocf:rootfiles>
</ocf:container>
'''

CONTENT_HPF = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<opf:package xmlns:opf="http://www.idpf.org/2007/opf/" xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf" version="" unique-identifier="" id="">
  <opf:metadata><opf:title>지역 디지털 역량 강화 사업 추진 계획</opf:title><opf:language>ko</opf:language></opf:metadata>
  <opf:manifest>
    <opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>
    <opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>
  </opf:manifest>
  <opf:spine><opf:itemref idref="header" linear="yes"/><opf:itemref idref="section0" linear="yes"/></opf:spine>
</opf:package>
'''

VERSION = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" tagetApplication="WORDPROCESSOR" '
           'major="5" minor="1" micro="0" buildNumber="1" os="1" xmlVersion="1.4" application="Hancom Office Hangul" appVersion="12.0.0.0"/>\n')


def main():
    sec = section_xml()
    with open(os.path.join(HERE, "section0.xml"), "w", encoding="utf-8", newline="\n") as f:
        f.write(sec)
    files = [("mimetype", "application/hwp+zip", zipfile.ZIP_STORED),
             ("version.xml", VERSION, zipfile.ZIP_DEFLATED),
             ("META-INF/container.xml", CONTAINER, zipfile.ZIP_DEFLATED),
             ("Contents/content.hpf", CONTENT_HPF, zipfile.ZIP_DEFLATED),
             ("Contents/header.xml", HEADER, zipfile.ZIP_DEFLATED),
             ("Contents/section0.xml", sec, zipfile.ZIP_DEFLATED),
             ("Preview/PrvText.txt", "\r\n".join(t for p, c, t in PARAS if p != "TABLE") + "\r\n", zipfile.ZIP_DEFLATED)]
    with zipfile.ZipFile(os.path.join(HERE, "sample.hwpx"), "w") as z:
        for name, data, comp in files:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = comp
            z.writestr(info, data.encode("utf-8"))
    print("section0.xml %d bytes, sample.hwpx %d bytes" % (len(sec.encode("utf-8")), os.path.getsize(os.path.join(HERE, "sample.hwpx"))))


if __name__ == "__main__":
    main()
