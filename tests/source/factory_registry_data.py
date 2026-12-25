"""Made-up companies, factories and addresses for the 登記工廠名錄 tests."""
import csv
import io
import zipfile

HEADER = ["工廠名稱", "工廠登記編號", "工廠設立許可案號", "工廠地址", "工廠市鎮鄉村里", "工廠負責人姓名", "統一編號",
          "工廠組織型態", "工廠設立核准日期", "工廠登記核准日期", "工廠登記狀態", "產業類別", "主要產品"]
PERSON = "虛構負責人"
LISTED = {
    "0001": {"company_name": "虛構甲股份有限公司", "market": "上市", "tax_id": "10000001"},
    "0002": {"company_name": "虛構乙股份有限公司", "market": "上櫃", "tax_id": "10000002"},
    "9001": {"company_name": "虛構存託憑證-DR", "market": "上市", "tax_id": "00000000"},
}


def row(factory_id, tax_id, name="虛構甲一廠", setup="", registered="1000105", industries="22塑膠製品製造業  ",
        products="220塑膠製品  ", address="虛構市虛構路１號"):
    return [name, factory_id, "", address, "虛構市虛構里", PERSON, tax_id, "股份有限公司", setup, registered, "生產中",
            industries, products]


ROWS = [
    row("99000002", "10000001", name=" 虛構甲　二廠 ", setup="7701101", registered="0010101",
        industries="26電子零組件製造業  、27電腦、電子產品及光學製品製造業、26電子零組件製造業、",
        products="2912990、276導航、測量、控制設備及鐘錶  "),
    row("99000001", "10000001", setup="0990230"),
    row("99000001", "10000001", setup="0990230"),                  # the real file repeats one row as well
    row("99000003", "00000000", name="沒有統編的工廠"),
    row("99000004", "20000009", name="未上市公司的工廠"),
]


def make_csv(rows=ROWS, header=HEADER) -> bytes:
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows([header, *rows])
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")


def make_zip(rows=ROWS, name="11511.csv", header=HEADER, extra=()) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in (name, *extra):
            archive.writestr(file, make_csv(rows, header))
    return out.getvalue()
