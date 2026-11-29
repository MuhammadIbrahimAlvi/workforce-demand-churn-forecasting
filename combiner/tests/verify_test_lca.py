"""Compare the Java output with the independent expected.json. Usage: python3 -I verify_test_lca.py <outDir> <expectedJson>"""
import csv, json, sys, os
out, exp_path = sys.argv[1], sys.argv[2]
exp = json.load(open(exp_path))
ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (" - " + str(detail) if detail else ""))


ann = {}
wage = {}
with open(os.path.join(out, "workforce_demand.csv"), newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        k = "|".join([r["Client Key"], r["Year"], r["Designation Level"], r["Stack"]])
        ann[k] = [int(r["Resource Count (worker positions)"]), int(r["LCA Filings"]), int(r["New Employment Positions"])]
        if r["Avg Annual Wage USD (position-weighted)"]: wage[k] = float(r["Avg Annual Wage USD (position-weighted)"])
mon = {}
with open(os.path.join(out, "workforce_demand_monthly.csv"), newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        k = "|".join([r["Client Key"], r["Month"], r["Designation Level"], r["Stack"]])
        mon[k] = [int(r["Resource Count (worker positions)"]), int(r["LCA Filings"]), int(r["New Employment Positions"])]

check("annual groups match", set(ann) == set(exp["annual"]), "java=%d expected=%d" % (len(ann), len(exp["annual"])))
bad = [k for k in exp["annual"] if ann.get(k) != exp["annual"][k]]
check("annual positions/filings/new match for every group", not bad, bad[:3])
check("monthly groups match", set(mon) == set(exp["monthly"]), "java=%d expected=%d" % (len(mon), len(exp["monthly"])))
bad = [k for k in exp["monthly"] if mon.get(k) != exp["monthly"][k]]
check("monthly values match for every group", not bad, bad[:3])
badw = [k for k in exp["wage"] if abs(wage.get(k, -1) - exp["wage"][k]) > 1.0]
check("position-weighted wage matches (+-1 USD) for every group", not badw, badw[:3])
check("total positions", sum(v[0] for v in ann.values()) == exp["total_positions"], "%d vs %d" % (sum(v[0] for v in ann.values()), exp["total_positions"]))
keys = {k.split("|")[0] for k in ann}
check("employer name variants merged (TCS/Infosys/Cognizant/Widgets/Brightside)", {"TATA CONSULTANCY SERVICES", "INFOSYS", "COGNIZANT TECHNOLOGY SOLUTIONS", "WIDGETS", "BRIGHTSIDE"} <= keys, sorted(keys))
with open(os.path.join(out, "workforce_demand.csv"), newline="", encoding="utf-8") as f:
    rows = list(csv.DictReader(f))
tcs = [r for r in rows if r["Client Key"] == "TATA CONSULTANCY SERVICES"]
check("IT/consulting + dependent flags", tcs and tcs[0]["Is IT/Consulting (NAICS 5415/5416)"] == "Y" and tcs[0]["H-1B Dependent"] == "Y")
check("revenue column is NA without --revenue", all(r["Yearly Revenue (USD)"] == "NA" for r in rows))
check("non-tech excluded from main output", not any(r["Stack"] == "Non-Tech" for r in rows))
print("report mentions non-tech excluded:", exp["excluded_non_tech"], "records")
print("ALL PASS" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
