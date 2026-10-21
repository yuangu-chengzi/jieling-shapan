# -*- coding: utf-8 -*-
import os, json
B = "D:/agent-project/jieling-shapan"
D = B + "/corpus/raw/probe/datasets"
N = D + "/neighbor_cases_10"
E = D + "/mnbvc_judgment/extracted"
P = D + "/pandalla_verdicts/extracted"
S = B + "/scripts/probe"
paths = [
    D + "/mnbvc_judgment/008.jsonl.gz",
    D + "/mnbvc_judgment/009_head.jsonl.gz",
    D + "/mnbvc_judgment/010_head.jsonl.gz",
    D + "/pandalla_verdicts/verdicts_200.jsonl",
    D + "/manifest.json",
]
mnbvc = ["（2015）昌民重字第3号","（2019）京0113民初25840号","（2019）沪0115民初59968号","（2019）津0112民初1545号","（2019）津0112民初1548号","（2019）津0112民初1563号","（2019）粤03民终16167号","（2019）苏0508民初5721号","（2019）豫1725民初1399号","（2019）赣0322民初1754号","（2019）陕0826民初956号","（2020）京0113民初18109号","（2020）川1024民初1265号","（2020）湘1003民初2131号","（2020）苏1191民初1324号","（2020）陕0902民初3351号"]
for x in mnbvc:
    paths.append(E + "/" + x + ".txt")
paths.append(P + "/（2021）晋0426民初416号.txt")
sel = ["（2019）京0113民初25840号","（2019）津0112民初1545号","（2019）津0112民初1548号","（2019）苏0508民初5721号","（2019）豫1725民初1399号","（2019）陕0826民初956号","（2020）京0113民初18109号","（2020）川1024民初1265号","（2020）湘1003民初2131号","（2021）晋0426民初416号"]
for x in sel:
    paths.append(N + "/" + x + ".txt")
paths.append(N + "/selection.json")
for s in ["dataset_search.py","download_file.py","scan_judgments.py","extract_cases.py","curate_cases.py"]:
    paths.append(S + "/" + s)

missing = [p for p in paths if not os.path.exists(p)]
print("total", len(paths), "missing", len(missing))
for p in missing:
    print("MISSING", p)

total = 0
rows = []
for x in sel:
    p = N + "/" + x + ".txt"
    t = open(p, encoding="utf-8-sig").read()
    total += len(t)
    rows.append(f"{x}={len(t)}")
print("selected sum chars", total)
print("; ".join(rows))

data = {"files": paths, "missing": missing, "selected_chars_total": total, "selected_rows": rows}
open(B + "/scripts/verify/all_files_check.json", "w", encoding="utf-8").write(json.dumps(data, ensure_ascii=False, indent=1))
