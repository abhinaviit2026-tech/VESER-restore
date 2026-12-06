from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "Modi_BJP_Governance_Model_Speech.docx"
FONT = "Nirmala UI"


def font(run, size=12, bold=False, color="202A35"):
    run.font.name = FONT
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    fonts = run._element.get_or_add_rPr().get_or_add_rFonts()
    for key in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn(f"w:{key}"), FONT)


def set_cell_shading(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def paragraph(doc, text, *, size=12, bold=False, color="202A35", after=9,
              before=0, align=WD_ALIGN_PARAGRAPH.JUSTIFY):
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.line_spacing = 1.35
    font(p.add_run(text), size=size, bold=bold, color=color)
    return p


def build():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    section = doc.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.75)
    section.left_margin = Inches(0.9)
    section.right_margin = Inches(0.9)
    section.header_distance = Inches(0.4)
    section.footer_distance = Inches(0.4)

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(12)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    normal.paragraph_format.space_after = Pt(9)
    normal.paragraph_format.line_spacing = 1.35

    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    font(header.add_run("भाषण  |  संतुलित विश्लेषण"), size=9, bold=True, color="6B7280")

    kicker = paragraph(doc, "सार्वजनिक नीति एवं संगठन", size=10, bold=True,
                       color="6D28D9", after=5, align=WD_ALIGN_PARAGRAPH.CENTER)
    kicker.paragraph_format.space_before = Pt(8)
    paragraph(doc, "नरेंद्र मोदी और भारतीय जनता पार्टी का\nसंगठन एवं शासन मॉडल",
              size=23, bold=True, color="1F2937", after=7,
              align=WD_ALIGN_PARAGRAPH.CENTER)
    paragraph(doc, "एक तथ्यात्मक, संतुलित और लोकतांत्रिक दृष्टिकोण",
              size=11, color="6B7280", after=18,
              align=WD_ALIGN_PARAGRAPH.CENTER)

    callout = doc.add_table(rows=1, cols=1)
    callout.autofit = False
    callout.columns[0].width = Inches(6.5)
    callout.cell(0, 0).width = Inches(6.5)
    set_cell_shading(callout.cell(0, 0), "F3F0FF")
    cp = callout.cell(0, 0).paragraphs[0]
    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cp.paragraph_format.space_before = Pt(5)
    cp.paragraph_format.space_after = Pt(5)
    font(cp.add_run("उद्देश्य: उपलब्धियों और चुनौतियों—दोनों का निष्पक्ष मूल्यांकन"),
         size=10.5, bold=True, color="4C1D95")
    paragraph(doc, "", after=2)

    paragraph(doc, "नमस्कार साथियो,", size=12.5, bold=True, color="111827", after=8,
              align=WD_ALIGN_PARAGRAPH.LEFT)

    body = [
        "आज हम नरेंद्र मोदी और भारतीय जनता पार्टी के संगठन तथा शासन मॉडल को एक संतुलित दृष्टि से समझने का प्रयास करेंगे। इस मॉडल की प्रमुख विशेषता मजबूत केंद्रीय नेतृत्व, स्पष्ट संदेश, बूथ-स्तर तक फैला संगठन और डिजिटल माध्यमों का व्यापक उपयोग है। सरकार के स्तर पर प्रत्यक्ष लाभ हस्तांतरण, आधारभूत ढाँचे, डिजिटल सार्वजनिक सेवाओं और योजनाओं की केंद्रीकृत निगरानी पर विशेष जोर दिखाई देता है।",
        "समर्थक मानते हैं कि इससे निर्णय तेजी से होते हैं, योजनाओं का प्रचार और क्रियान्वयन बेहतर होता है तथा राष्ट्रीय स्तर पर एक स्पष्ट दिशा बनती है। संगठन की अनुशासित संरचना और चुनावी प्रबंधन को भी इसकी महत्वपूर्ण ताकत माना जाता है।",
        "दूसरी ओर, आलोचक सत्ता और निर्णय-प्रक्रिया के अत्यधिक केंद्रीकरण, संस्थागत संतुलन, बेरोजगारी, सामाजिक तनाव और स्थानीय आवश्यकताओं को पर्याप्त स्थान मिलने जैसे प्रश्न उठाते हैं। लोकतंत्र में इन प्रश्नों पर खुली चर्चा और सरकार की जवाबदेही आवश्यक है।",
        "किसी भी शासन मॉडल का निष्पक्ष मूल्यांकन केवल भाषणों या प्रचार से नहीं, बल्कि रोजगार, शिक्षा, स्वास्थ्य, आर्थिक अवसर, सामाजिक सद्भाव और सार्वजनिक सेवाओं के वास्तविक परिणामों से होना चाहिए। नागरिकों की भूमिका है कि वे अलग-अलग स्रोतों से तथ्य जाँचें, उपलब्धियों और कमियों दोनों पर प्रश्न करें और लोकतांत्रिक संवाद को सम्मानजनक बनाए रखें।",
    ]
    for text in body:
        paragraph(doc, text)

    paragraph(doc, "धन्यवाद।", size=13, bold=True, color="4C1D95", after=4,
              align=WD_ALIGN_PARAGRAPH.RIGHT)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    font(footer.add_run("तथ्यात्मक एवं गैर-चुनावी भाषण मसौदा"), size=8.5, color="6B7280")

    props = doc.core_properties
    props.title = "नरेंद्र मोदी और भाजपा का संगठन एवं शासन मॉडल"
    props.subject = "संतुलित हिंदी भाषण"
    props.author = "Vesper"
    doc.save(OUT)
    print(OUT)


if __name__ == "__main__":
    build()
