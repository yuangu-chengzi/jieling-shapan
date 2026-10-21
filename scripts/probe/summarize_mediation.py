# -*- coding: utf-8 -*-
"""Summarize saved mediation case texts: section markers + length.

Usage: python -I summarize_mediation.py <dir> <out.json>
Reads *.txt (skips names starting with '_'), writes UTF-8 JSON.
"""
import sys, os, json, re

MARKERS = [
    '案情简介', '调解过程', '调解结果', '案例点评', '案件点评',
    '基本案情', '处理方式方法', '处理结果', '解纷依据', '解纷要旨',
    '诉称', '辩称', '经审理查明', '本院认为', '判决如下',
]
# header-ish lines that merely repeat the title should not count
def main() -> None:
    src, out = sys.argv[1], sys.argv[2]
    rows = []
    for name in sorted(os.listdir(src)):
        if not name.endswith('.txt') or name.startswith('_'):
            continue
        path = os.path.join(src, name)
        text = open(path, encoding='utf-8', errors='replace').read()
        cjk = len(re.findall(r'[一-鿿]', text))
        present = {m: text.count(m) for m in MARKERS if m in text}
        rows.append({'file': name, 'cjk_chars': cjk,
                     'sections': present, 'lines': text.count('\n') + 1})
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print(f'wrote {len(rows)} rows to {out}')


if __name__ == '__main__':
    main()
