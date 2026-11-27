#!/usr/bin/env python3
"""国税庁 適格請求書発行事業者公表サイトの全件データ（法人分・CSV）を取得する。

取得経路は、公式の「全件データのダウンロード」
（https://www.invoice-kohyo.nta.go.jp/download/zenken）のみを使う。
申請不要で、毎月初稼働日に前月末時点の全件が公開される。
当サイトの利用規約により、検索機能へのスクレイピングは明示的に禁止
されているため、検索画面には一切アクセスしない。

対象は法人分のみ。個人分は、個人事業者の氏名・登録番号が個人情報に
当たり得るため取得しない。人格のない社団等分も今回は対象外とする。

ダウンロードはページ内の doDownload(管理番号, 人格区分, 形式) を再現する
通常の手順（GET /download/zenken/dlfile?...）で行い、分割ファイルは
1件ずつ間隔を空けて順に取得する。

使い方: python3 invoice_collect.py [出力先ディレクトリ]
出力先には zip と展開した CSV、および runs.jsonl（取得記録）を置く。
データの利用条件は公共データ利用規約（第1.0版）に準拠する。
利用時は出典の記載と、編集・加工した旨の記載が必要。
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone

BASE = "https://www.invoice-kohyo.nta.go.jp"
PAGE = BASE + "/download/zenken"
UA = "invoice-tools/0.1 (public data accumulation; contact: accounts@axioknot.com)"
SLEEP_SEC = 1.0

# 人格区分コード（ダウンロードページの doDownload 第2引数）
KIND_CORP = "2"   # 法人
# 形式コード（同 第3引数）: 01=CSV, 11=XML, 21=JSON
TYPE_CSV = "01"


def fetch_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "ignore")


def wareki_to_iso(m):
    year = 2018 + int(m.group(1))  # 令和N年 = 2018+N 年
    return "%04d%02d%02d" % (year, int(m.group(2)), int(m.group(3)))


def find_corp_csv_links(html):
    """CSV形式テーブルから法人行の doDownload 引数を表示順に返す。"""
    tbl = re.search(r'<table id="DLtableCsv">.*?</table>', html, re.S)
    if not tbl:
        raise RuntimeError("DLtableCsv not found")
    for row in re.split(r"<tr", tbl.group(0))[1:]:
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", row))
        if "法人" not in text or "人格のない" in text:
            continue
        links = re.findall(r"doDownload\('(\d+)','(\d+)','(\d+)'\)", row)
        corp = [no for (no, kind, typ) in links if kind == KIND_CORP and typ == TYPE_CSV]
        if corp:
            return corp
    raise RuntimeError("corporate CSV links not found")


def find_update_stamp(html):
    """CSV形式セクション付近の「令和Y年M月D日」を YYYYMMDD にして返す。"""
    sec = html.find('id="csv-filtyp"')
    region = html[sec:sec + 3000] if sec >= 0 else html
    m = re.search(r"令和(\d+)年(\d{1,2})月(\d{1,2})日", region)
    return wareki_to_iso(m) if m else "unknown"


def download_one(no, out_dir):
    q = urllib.parse.urlencode({"dlFilKanriNo": no, "jinkakukbn": KIND_CORP, "type": TYPE_CSV})
    url = BASE + "/download/zenken/dlfile?" + q
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        disp = r.headers.get("Content-Disposition", "")
        m = re.search(r"filename\*?=(?:UTF-8'')?[\"']?([^\"';]+)", disp)
        name = m.group(1) if m else f"dlfile_{no}.zip"
        out = os.path.join(out_dir, name)
        n = 0
        with open(out, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                n += len(chunk)
    print(f"saved {n} bytes -> {out}")
    return out, n


def extract_csvs(zip_path, out_dir):
    names = []
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.filename.lower().endswith(".csv"):
                z.extract(info, out_dir)
                names.append(info.filename)
    return names


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    html = fetch_text(PAGE)
    stamp = find_update_stamp(html)
    links = find_corp_csv_links(html)
    print(f"update stamp: {stamp}, corporate CSV files: {len(links)}")

    files = []
    total = 0
    for i, no in enumerate(links):
        if i:
            time.sleep(SLEEP_SEC)
        path, n = download_one(no, out_dir)
        csvs = extract_csvs(path, out_dir)
        files.append({"file_no": no, "zip": os.path.basename(path), "bytes": n, "csv": csvs})
        total += n

    rec = {
        "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "source": PAGE,
        "route": "official_download (zenken, corporate CSV)",
        "update_stamp": stamp,
        "files": files,
        "total_bytes": total,
    }
    with open(os.path.join(out_dir, "runs.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"done: {len(files)} zips, {total} bytes total")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
