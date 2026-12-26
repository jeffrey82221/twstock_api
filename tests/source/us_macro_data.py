"""Made-up H.15 and EIA files. The layout is upstream's, every number is invented."""
import io
import zipfile
from datetime import date

EPOCH = date(1899, 12, 30)
FIRST = {"US2Y": "1976-06-01", "US10Y": "1962-01-02", "US30Y": "1977-02-15", "WTI": "1986-01-02"}
KEYS = {"US2Y": "RIFLGFCY02_N.B", "US10Y": "RIFLGFCY10_N.B", "US30Y": "RIFLGFCY30_N.B"}


def h15_days(extra=None, **per_series):
    """{series: {day: value or None}}: the first day of each series, then `extra` for all and `per_series` overrides."""
    return {s: {FIRST[s]: 1.11, **(extra or {}), **per_series.get(s, {})} for s in KEYS}


def make_h15(days, status=None):
    series = ['<kf:Series SERIES_NAME="OTHER_N.B" UNIT="x"><frb:Obs OBS_STATUS="ZZ" OBS_VALUE="x" TIME_PERIOD="bad"/></kf:Series>']
    for name, rows in days.items():
        obs = "".join(f'<frb:Obs OBS_STATUS="{status or ("ND" if v is None else "A")}" '
                      f'OBS_VALUE="{-9999 if v is None else v}" TIME_PERIOD="{d}"/>' for d, v in rows.items())
        series.append(f'<kf:Series SERIES_NAME="{KEYS[name]}" UNIT="Percent:_Per_Year">{obs}</kf:Series>')
    xml = f'<m:MessageGroup xmlns:m="urn:m" xmlns:kf="urn:kf" xmlns:frb="urn:frb"><frb:DataSet>{"".join(series)}</frb:DataSet></m:MessageGroup>'
    return make_zip({"H15_struct.xml": "<x/>", "H15_data.xml": xml})


def make_zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return out.getvalue()


def make_eia(days, key="RWTC", shared=False):
    """Newest first like upstream; column B is WTI, C is another series. `shared` stores text as shared strings."""
    strings = ["Sourcekey", key, "RBRTE"]

    def text(ref, value):
        return (f'<c r="{ref}" t="s"><v>{strings.index(value)}</v></c>' if shared
                else f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>')

    rows = [f'<row r="2">{text("A2", "Sourcekey")}{text("B2", key)}{text("C2", "RBRTE")}</row>']
    for n, (day, value) in enumerate(sorted(days.items(), reverse=True), 4):
        cell = f'<c r="B{n}" t="n"/>' if value is None else f'<c r="B{n}" t="n"><v>{value}</v></c>'
        rows.append(f'<row r="{n}"><c r="A{n}" t="n"><v>{(date.fromisoformat(day) - EPOCH).days}</v></c>{cell}'
                    f'<c r="C{n}" t="n"><v>7.77</v></c></row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    files = {"xl/worksheets/sheet1.xml": f"<worksheet {ns}><sheetData><row r='1'/></sheetData></worksheet>",
             "xl/worksheets/sheet2.xml": f"<worksheet {ns}><sheetData>{''.join(rows)}</sheetData></worksheet>"}
    if shared:
        files["xl/sharedStrings.xml"] = f"<sst {ns}>{''.join(f'<si><t>{s}</t></si>' for s in strings)}</sst>"
    return make_zip(files)


def eia_days(**extra):
    return {FIRST["WTI"]: 11.11, **{k.strip("_").replace("_", "-"): v for k, v in extra.items()}}
