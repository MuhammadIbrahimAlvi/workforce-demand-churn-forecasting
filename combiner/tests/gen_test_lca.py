"""Generate synthetic DOL-LCA-style test files (xlsx + csv) and an independent expected result (expected.json).
Usage: python3 -I gen_test_lca.py <testdataDir> <expectedJson>
Classification expectations are hand-labelled per title/SOC (NOT produced by the Java rules)."""
import csv, json, random, sys, zipfile, datetime, os
from xml.sax.saxutils import escape

data_dir, exp_path = sys.argv[1], sys.argv[2]
os.makedirs(data_dir, exist_ok=True)
random.seed(7)

# (title, soc, expected_stack)  -- hand labelled
TITLES = [
    ("Software Developer", "15-1252", "Software-Other"),
    ("Senior Java Developer", "15-1252", "BE"),
    ("Front End Engineer", "15-1252", "FE"),
    ("QA Analyst", "15-1253", "QA"),
    ("DevOps Engineer", "15-1244", "DevOps"),
    ("Data Scientist", "15-2051", "Data-AI"),
    ("Cloud Architect", "15-1299", "DevOps"),
    ("Software Engineer", "15-1253.00", "QA"),
    ("Financial Analyst", "13-2051", "Non-Tech"),
    ("Mechanical Engineer", "17-2141", "Non-Tech"),
    ("SAP Consultant", "13-1111", "ERP-CRM"),
    ("Programmer Analyst", "15-1251", "Software-Other"),
    ("Network Engineer", "15-1241", "IT-Ops"),
    ("Data Analyst", "13-1111", "Non-Tech"),
    ("Business Analyst", "15-1211", "IT-Analyst"),
    ("Computer Systems Manager", "11-3021", "IT-Ops"),
    ("UI Developer", "", "FE"),
    ("Junior Python Developer", "15-1252", "BE"),
]
# employer variant -> (expected client key, naics, dependent)
EMPLOYERS = {
    "TATA CONSULTANCY SERVICES LIMITED": ("TATA CONSULTANCY SERVICES", "541511", "Y"),
    "Tata Consultancy Services Ltd.": ("TATA CONSULTANCY SERVICES", "541511", "Y"),
    "INFOSYS LIMITED": ("INFOSYS", "541512", "Y"),
    "Infosys Ltd": ("INFOSYS", "541512", "Y"),
    "COGNIZANT TECHNOLOGY SOLUTIONS U.S. CORPORATION": ("COGNIZANT TECHNOLOGY SOLUTIONS", "541511", "N"),
    "Cognizant Technology Solutions US Corp": ("COGNIZANT TECHNOLOGY SOLUTIONS", "541511", "N"),
    "ACME STAFFING, INC.": ("ACME STAFFING", "561320", "N"),
    "Widgets & Co LLC": ("WIDGETS", "332710", "N"),
    "Zeta Bank NA": ("ZETA BANK", "522110", "N"),
    "The Brightside Group Inc": ("BRIGHTSIDE", "611310", "N"),
}
STATUSES = ["CERTIFIED"] * 17 + ["DENIED", "WITHDRAWN", "CERTIFIED - WITHDRAWN"]
VISAS = ["H-1B"] * 23 + ["E-3 Australian", "H-1B1 Singapore"]
UNITS = [("Year", 60000, 250000), ("Hour", 20, 120), ("Month", 5000, 20000), ("Bi-Weekly", 2000, 9000), ("Week", 1000, 4500)]
PW = ["I", "II", "III", "IV", "N/A", ""]

COLS = ["CASE_NUMBER", "CASE_STATUS", "RECEIVED_DATE", "DECISION_DATE", "VISA_CLASS", "JOB_TITLE", "SOC_CODE", "SOC_TITLE",
        "FULL_TIME_POSITION", "TOTAL_WORKER_POSITIONS", "NEW_EMPLOYMENT", "CONTINUED_EMPLOYMENT", "EMPLOYER_NAME", "EMPLOYER_CITY",
        "NAICS_CODE", "H_1B_DEPENDENT", "WAGE_RATE_OF_PAY_FROM", "WAGE_RATE_OF_PAY_TO", "WAGE_UNIT_OF_PAY", "PW_WAGE_LEVEL"]


def serial(d):
    return (d - datetime.date(1899, 12, 30)).days


def make_records(prefix, n, start, end):
    recs = []
    span = (end - start).days
    for i in range(n):
        t = random.choice(TITLES)
        emp = random.choice(list(EMPLOYERS))
        dec = start + datetime.timedelta(days=random.randint(0, span))
        rec = dec - datetime.timedelta(days=random.randint(3, 10))
        unit, lo, hi = random.choice(UNITS)
        wf = round(random.uniform(lo, hi), 2)
        r = dict(CASE_NUMBER="I-200-%s-%06d" % (prefix, i), CASE_STATUS=random.choice(STATUSES), RECEIVED=rec, DECISION=dec,
                 VISA_CLASS=random.choice(VISAS), JOB_TITLE=t[0], SOC_CODE=t[1], EMP=emp, TOTAL=random.choice([1, 1, 2, 3, 5, 0, None]),
                 NEW=random.randint(0, 3), CONT=random.randint(0, 3), WF=wf, WT=round(wf * 1.1, 2) if random.random() < 0.5 else None,
                 UNIT=unit, PW=random.choice(PW), EXP_STACK=t[2])
        if random.random() < 0.02:  # unusable wage outlier
            r["WF"], r["WT"], r["UNIT"] = 5, None, "Hour"
        if random.random() < 0.03:
            r["WF"], r["WT"] = None, round(random.uniform(80000, 150000), 2); r["UNIT"] = "Year"
        recs.append(r)
    return recs


def row_values(r, date_mode):
    def d(x):
        if x is None: return ""
        if date_mode == "serial": return serial(x)
        if date_mode == "iso": return x.isoformat()
        k = random.random()
        if k < 0.4: return x.isoformat() + " 00:00:00"
        if k < 0.7: return "%d/%d/%d" % (x.month, x.day, x.year)
        return x.isoformat()
    return [r["CASE_NUMBER"], r["CASE_STATUS"], d(r["RECEIVED"]), d(r["DECISION"]), r["VISA_CLASS"], r["JOB_TITLE"], r["SOC_CODE"], "SOC title",
            "Y", "" if r["TOTAL"] is None else r["TOTAL"], r["NEW"], r["CONT"], r["EMP"], "CITY",
            EMPLOYERS[r["EMP"]][1], EMPLOYERS[r["EMP"]][2], "" if r["WF"] is None else r["WF"], "" if r["WT"] is None else r["WT"], r["UNIT"], r["PW"]]


def col_letter(i):
    s = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        s = chr(65 + rem) + s
    return s


def write_xlsx(path, header, rows, junk_cols=0):
    """Minimal xlsx writer: shared strings for most text, inline strings for some, numbers raw, empty cells omitted."""
    sst, sst_idx = [], {}

    def sidx(s):
        if s not in sst_idx:
            sst_idx[s] = len(sst); sst.append(s)
        return sst_idx[s]

    def cell(ci, ri, v, allow_inline=True):
        if v == "" or v is None: return ""
        ref = "%s%d" % (col_letter(ci), ri)
        if isinstance(v, (int, float)):
            return '<c r="%s"><v>%s</v></c>' % (ref, v)
        if allow_inline and random.random() < 0.1:
            return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, escape(v))
        return '<c r="%s" t="s"><v>%d</v></c>' % (ref, sidx(v))

    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    out.append('<row r="1">' + "".join(cell(i, 1, h, False) for i, h in enumerate(header)) + '</row>')
    for ri, row in enumerate(rows, start=2):
        out.append('<row r="%d">' % ri + "".join(cell(i, ri, v) for i, v in enumerate(row)) + '</row>')
    out.append('</sheetData></worksheet>')
    sst_xml = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">']
    for k, s in enumerate(sst):
        if k % 97 == 0:  # rich-text style entry with a phonetic run that must be ignored
            half = len(s) // 2
            sst_xml.append('<si><r><t>%s</t></r><r><t>%s</t></r><rPh sb="0" eb="1"><t>IGNORED</t></rPh></si>' % (escape(s[:half]), escape(s[half:])))
        else:
            sst_xml.append('<si><t>%s</t></si>' % escape(s))
    sst_xml.append('</sst>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="x" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="LCA" sheetId="1" r:id="rId7"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId7" Type="x" Target="worksheets/data_sheet.xml"/></Relationships>')
        z.writestr("xl/worksheets/data_sheet.xml", "".join(out))
        z.writestr("xl/sharedStrings.xml", "".join(sst_xml))


D = datetime.date
A = make_records("24A", 2000, D(2023, 10, 2), D(2024, 9, 27))          # FY2024 Q4 xlsx
B_dups = []                                                            # also in Q2 csv, with a stale status
for r in random.sample(A, 500):
    c = dict(r); c["CASE_STATUS"] = random.choice(["DENIED", "CERTIFIED", "WITHDRAWN"]); B_dups.append(c)
B_new = make_records("24B", 300, D(2023, 10, 2), D(2024, 3, 28))       # only in Q2 csv
C = make_records("23C", 1000, D(2022, 10, 3), D(2023, 9, 28))          # FY2023 Q4 xlsx
# odd rows: blank decision date (fallback to received), garbage date, blank employer, blank case number
odd = make_records("24Z", 4, D(2024, 1, 10), D(2024, 1, 20))
odd[0]["DECISION"] = None; odd[0]["CASE_STATUS"] = "CERTIFIED"; odd[0]["VISA_CLASS"] = "H-1B"
odd[1]["CASE_STATUS"] = "CERTIFIED"; odd[1]["VISA_CLASS"] = "H-1B"
odd[2]["CASE_STATUS"] = "CERTIFIED"; odd[2]["VISA_CLASS"] = "H-1B"
odd[3]["CASE_STATUS"] = "CERTIFIED"; odd[3]["VISA_CLASS"] = "H-1B"
odd[2]["VISA_CLASS"] = ""  # blank visa class is accepted

write_xlsx(os.path.join(data_dir, "LCA_Disclosure_Data_FY2024_Q4.xlsx"), COLS, [row_values(r, "serial") for r in A + odd[:3]] + [[""] * len(COLS)] * 700)  # 700 empty rows like the real DOL files
write_xlsx(os.path.join(data_dir, "LCA_Disclosure_Data_FY2023_Q4.xlsx"), COLS, [row_values(r, "serial") for r in C])
with open(os.path.join(data_dir, "LCA_Disclosure_Data_FY2024_Q2.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(COLS)
    for r in B_dups + B_new: w.writerow(row_values(r, "mixed"))
    w.writerow([""] * len(COLS))  # junk row with no case number
write_xlsx(os.path.join(data_dir, "LCA_Appendix_A_FY2024_Q4.xlsx"), ["CASE_NUMBER", "APPX_A_NO_OF_EXEMPT_WORKERS"], [["I-200-24A-000001", 1]])
open(os.path.join(data_dir, "~$LCA_Disclosure_Data_FY2024_Q4.xlsx"), "w").close()

# ---------------------------------------------------------------- independent expectation
KEYWORD_LEVEL = [("architect", "Architect"), ("manager", "Management"), ("senior", "Senior"), ("junior", "Junior")]
PWMAP = {"I": "Junior", "II": "Mid", "III": "Senior", "IV": "Senior"}


def exp_level(title, pw):
    t = title.lower()
    for k, v in KEYWORD_LEVEL:
        if k in t: return v
    return PWMAP.get(pw, "Unspecified")


def annual(r):
    f = {"Year": 1, "Hour": 2080, "Month": 12, "Bi-Weekly": 26, "Week": 52}[r["UNIT"]]
    v = r["WF"] if r["WF"] else r["WT"]
    if not v: return None
    a = v * f
    return a if 15000 <= a <= 2000000 else None


# processing order = file names sorted descending (case-insensitive): FY2024_Q4.xlsx, FY2024_Q2.csv, FY2023_Q4.xlsx, (Appendix skipped)
order = [A + odd[:3], B_dups + B_new, C]
seen, kept = set(), []
drops = {}
for recs in order:
    for r in recs:
        if r["CASE_NUMBER"] in seen:
            drops["dup"] = drops.get("dup", 0) + 1; continue
        seen.add(r["CASE_NUMBER"])
        if r["CASE_STATUS"] != "CERTIFIED": drops["status"] = drops.get("status", 0) + 1; continue
        if r["VISA_CLASS"] not in ("H-1B", ""): drops["visa"] = drops.get("visa", 0) + 1; continue
        kept.append(r)
agg_m, agg_y = {}, {}
wage_y = {}
excluded = 0
for r in kept:
    if r["EXP_STACK"] == "Non-Tech": excluded += 1; continue
    key = EMPLOYERS[r["EMP"]][0]
    dec = r["DECISION"] or r["RECEIVED"]
    lv = exp_level(r["JOB_TITLE"], r["PW"])
    pos = r["TOTAL"] if r["TOTAL"] else 1
    ym = "%04d-%02d" % (dec.year, dec.month)
    k1 = "|".join([key, ym, lv, r["EXP_STACK"]]); k2 = "|".join([key, str(dec.year), lv, r["EXP_STACK"]])
    for m, k in ((agg_m, k1), (agg_y, k2)):
        e = m.setdefault(k, [0, 0, 0]); e[0] += pos; e[1] += 1; e[2] += r["NEW"]
    w = annual(r)
    if w is not None:
        e = wage_y.setdefault(k2, [0.0, 0]); e[0] += w * pos; e[1] += pos
json.dump({"monthly": agg_m, "annual": agg_y, "wage": {k: v[0] / v[1] for k, v in wage_y.items()}, "kept_certified": len(kept),
           "excluded_non_tech": excluded, "drops": drops, "total_positions": sum(v[0] for v in agg_y.values())}, open(exp_path, "w"))
print("generated; kept certified h-1b:", len(kept), "excluded non-tech:", excluded, "drops:", drops, "positions:", sum(v[0] for v in agg_y.values()))
