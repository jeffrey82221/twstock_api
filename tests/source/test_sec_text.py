"""app/sec_text.py and app/sec_relations.py: paragraphs, sentences and roles. Every company and sentence is invented."""
import pytest

from app import sec_relations, sec_text


def test_paragraphs_keep_document_order_and_leave_out_hidden_facts():
    page = b"""<?xml version='1.0' encoding='ASCII'?><html><head><title>x</title><style>p{}</style></head><body>
    <div style="display:none"><ix:header>hidden 123</ix:header></div>
    <p>First <b>bold</b>
       line.</p><div>Second<br/>line<br/><br/>Third</div>
    <table><tr><td>Name</td><td><p>Total</p></td></tr></table><p>&#160;</p><p>Maker&#146;s part</p></body></html>"""
    assert sec_text.paragraphs(page) == ["First bold line.", "Second line", "Third", "Name | Total", "Maker’s part"]


def test_a_layout_table_is_not_one_row():
    page = "<html><body><table><tr><td><p>" + "a " * 900 + "</p><p>Second paragraph.</p></td></tr></table></body></html>"
    assert sec_text.paragraphs(page.encode())[1] == "Second paragraph."


def test_plain_text_and_windows_encoding():
    assert sec_text.paragraphs(b"<PAGE>\nOne line\nwraps here.\n\n  Two\x92s part.\n") == ["One line wraps here.", "Two’s part."]


def test_sections_follow_item_headings_until_the_signature():
    parts = ["Cover", "Item 1.01Entry Into a Material Definitive Agreement.", "Text.", "ITEM 9.01. Exhibits", "SIGNATURE", "By"]
    assert sec_text.sections(parts) == [None, "1.01", "1.01", "9.01", None, None]
    assert sec_text.sections(["Item 1A. Risk Factors", "x", "Item 10 Directors", "see Item 7 " + "x" * 300]) == ["1A", "1A", "10", "10"]


@pytest.mark.parametrize("paragraph, name, sentence", [
    ("One. Our parts come from Exampletek Co., Ltd. in Taiwan. Last.", "Exampletek", "Our parts come from Exampletek Co., Ltd. in Taiwan."),
    ("We use Exampletek Co. Ltd. Our rivals differ.", "Exampletek", "We use Exampletek Co. Ltd."),
    ("Sold by U.S. firms such as Exampletek", "Exampletek", "Sold by U.S. firms such as Exampletek"),
])
def test_sentence_at(paragraph, name, sentence):
    start = paragraph.index(name)
    found, at = sec_text.sentence_at(paragraph, start, start + len(name))
    assert found == sentence and found[at:at + len(name)] == name


def test_shorten_keeps_the_name_and_marks_the_cut():
    long = "word " * 200 + "Exampletek" + " word" * 200
    at = long.index("Exampletek")
    short = sec_text.shorten(long, at, at + 10)
    assert "Exampletek" in short and len(short) <= sec_text.EVIDENCE_LIMIT + 2 and short[0] == short[-1] == "…"
    assert sec_text.shorten("Exampletek here", 0, 10) == "Exampletek here"


@pytest.mark.parametrize("sentence, relation", [
    ("Our foundry partners include Alpha Fab and Exampletek Corporation.", "supplier"),
    ("Our chips are fabricated by contract manufacturers in foundries operated by Exampletek.", "supplier"),
    ("We rely on independent foundries such as Alpha and Exampletek to make our products.", "supplier"),
    ("We purchase substrates from Alpha Co., Ltd. and Exampletek Corporation.", "supplier"),
    ("A substantial portion of our wafers are supplied by Exampletek.", "supplier"),
    ("Our major customers include Alpha, Beta Inc. and Exampletek.", "customer"),
    ("During fiscal 2003, sales to Exampletek accounted for approximately 14% of our revenue.", "customer"),
    ("Three customers, Alpha, Exampletek, and Beta, combined represented 50% of total revenues.", "customer"),
    ("We compete with Alpha, Beta Inc. and Exampletek.", "competitor"),
    ("We compete with independent foundries, including Exampletek.", "competitor"),
    ("Our competitors include large independent manufacturers such as Alpha and Exampletek.", "competitor"),
    ("The plant is run by our consolidated joint venture company with Exampletek.", "joint_venture"),
    # Somebody else's supplier, or no role at all
    ("Most of our competitors rely on third-party foundries, such as Exampletek, for manufacture.", None),
    ("Alpha subcontracts the assembly of the products it supplies to us to Exampletek.", None),
    ("These contract manufacturers include Alpha and Exampletek.", None),
    ("Exampletek is a leading maker of power semiconductors.", None),
    ("We sold a 10% stake in our mask business to investors.  Exampletek", None),
    ("Letter Agreement dated July 2002 among Alpha and Exampletek (incorporated by reference).", None),
    ("Exampletek leads the market with 59% market share.", None),
    ("We also invest in non-foundry-related businesses, such as Exampletek.", None),
    ("Our products are offered by virtually every leading PC OEM, including Dell and Exampletek.", None),
])
def test_classify(sentence, relation):
    start = sentence.index("Exampletek")
    rule = sec_relations.classify(sentence, start, start + len("Exampletek"))
    assert (sec_relations.RULES[rule] if rule else None) == relation


@pytest.mark.parametrize("sentence", [
    "Risks include our acquisition of the customer care business of Alpha, our hiring, impact of Exampletek and competition.",
    "Risks include our customer relationship management business, impact of Exampletek and competition.",
    "We negotiate terms, including allocating customer revenue, case by case with Exampletek."])
def test_the_word_customer_in_another_noun_names_no_customer(sentence):
    at = sentence.index("Exampletek")
    assert sec_relations.classify(sentence, at, at + 10) is None


def test_every_rule_names_a_known_relation():
    assert set(sec_relations.RULES.values()) == set(sec_relations.RELATIONS)


def test_makers_that_the_filer_supplies_are_not_its_suppliers():
    sentence = "Additionally, we supply ODMs such as Alpha, Exampletek and Beta as well as emerging handset suppliers."
    at = sentence.index("Exampletek")
    assert sec_relations.classify(sentence, at, at + 10) != "supplier_noun"
