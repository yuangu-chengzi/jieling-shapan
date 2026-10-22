# -*- coding: utf-8 -*-
"""单独跑一个金标准案子，打印完整评估。开发用。

用法：D:/python/python.exe -I scripts/show_one_case.py E_mixed
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(r"D:\agent-project\jieling-shapan")
sys.path.insert(0, str(ROOT / "ai"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.assess import assess
from app.llm import MaaSClient
from app.render import render_case_md
from app.schema import CaseContext
from app.translate import analyse

target = sys.argv[1] if len(sys.argv) > 1 else "E_mixed"
data = json.loads((ROOT / "ai/cases/gold_cases.json").read_text(encoding="utf-8"))
case = next(c for c in data["cases"] if c["case_id"] == target)

ctx = CaseContext(
    case_id=case["case_id"], summary=case["summary"],
    payer=case["payer"], receiver=case["receiver"], parties=case["parties"],
    forbid_terms=case.get("forbid_terms", []),
    allowed_appellations=case.get("allowed_appellations", {}),
    party_gender=case.get("party_gender", {}),
)

client = MaaSClient.from_env(ROOT / ".env")
utters = []
for s in case["statements"]:
    r = analyse(client, ctx, s["party"], s["text"])
    if r.analysis:
        utters.append((s["party"], r.analysis))

ca = assess(utters, ctx)
print(render_case_md(ca))
