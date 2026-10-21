# -*- coding: utf-8 -*-
"""Extract readable text from a saved HTML file (stdlib only).

Usage: python -I extract_html.py <html_path> <txt_path>
"""
import sys, re, html


def decode(raw: bytes) -> str:
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:5000])
    encs = []
    if m:
        encs.append(m.group(1).decode('ascii', 'ignore').lower())
    encs += ['utf-8', 'gb18030']
    for enc in encs:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode('utf-8', 'replace')


def extract(doc: str) -> str:
    doc = re.sub(r'<!--.*?-->', '', doc, flags=re.S)
    doc = re.sub(r'<(script|style)\b.*?</\1>', '', doc, flags=re.S | re.I)
    # keep block boundaries
    doc = re.sub(r'<(br|/p|/div|/tr|/h\d|/li)\b[^>]*>', '\n', doc, flags=re.I)
    doc = re.sub(r'<[^>]+>', '', doc)
    doc = html.unescape(doc)
    doc = doc.replace('　', ' ').replace('\xa0', ' ')
    lines = [re.sub(r'[ \t]+', ' ', ln).strip() for ln in doc.splitlines()]
    lines = [ln for ln in lines if ln]
    return '\n'.join(lines)


def main() -> None:
    src, dst = sys.argv[1], sys.argv[2]
    text = extract(decode(open(src, 'rb').read()))
    with open(dst, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    markers = ['诉称', '辩称', '经审理查明', '本院认为', '判决如下',
               '案情简介', '调解过程', '调解结果', '案例点评', '争议焦点']
    print(f'{dst}: {len(text)} chars')
    print('markers:', {m: text.count(m) for m in markers if m in text})


if __name__ == '__main__':
    main()
