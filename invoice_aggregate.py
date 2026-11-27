#!/usr/bin/env python3
"""インボイス公表データ（法人分・全件CSV）を集計し、法人番号マスタと照合する。

列の定義は国税庁「リソース定義書（ダウンロードファイル、Web-API）1.5版」
に基づく（CSVはヘッダなし・24列）:
  1=一連番号, 2=登録番号（T＋13桁）, 3=事業者処理区分, 4=訂正区分,
  5=人格区分, 6=国内外区分, 7=最新履歴（1=最新）, 8=登録年月日,
  9=更新年月日, 10=取消年月日, 11=失効年月日, 12=本店所在地（法人）,
  13=所在地都道府県コード（JIS）, 14=所在地市区町村コード,
  15〜17=所在地（公表申出）, 18=カナ, 19=氏名又は名称,
  20〜22=国内事業所所在地（国外事業者）, 23=主たる屋号, 24=通称・旧姓

集計は最新履歴（7列目=1）の行を「現在の登録簿」として数える。
全件データには履歴行（過去情報）も含まれるため、総行数とは分けて数える。
登録状況は、取消年月日・失効年月日の有無で 有効／取消／失効 に分ける。

法人番号との照合: 法人の登録番号の13桁は法人番号と一致する（国税庁の
制度説明）。法人番号マスタ（法人番号公表サイト全件）の番号集合と、
外部ソート＋マージジョインで照合する（メモリに全件を載せない）。
照合できないものには、人格のない社団等のうち法人番号を持たないもの、
国外事業者、マスタ側との時点差などが含まれ得る。内訳は切り分けられない
ため、レポートではその旨を明記する。

使い方: python3 invoice_aggregate.py 蓄積先ディレクトリ 法人番号ディレクトリ 出力.csv
出典: 国税庁適格請求書発行事業者公表サイト（国税庁）をもとに作成
"""
import csv
import glob
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone

PREFECTURES = [
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県",
    "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県",
    "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
    "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県",
    "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県", "山口県",
    "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県",
    "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
]
UNKNOWN_PREF = "国外・不明"


def pref_name(code):
    try:
        i = int(code)
    except (TypeError, ValueError):
        return UNKNOWN_PREF
    return PREFECTURES[i - 1] if 1 <= i <= 47 else UNKNOWN_PREF


def status_of(row):
    if row[9]:
        return "cancelled"
    if row[10]:
        return "expired"
    return "active"


def sorted_lines(path):
    """LC_ALL=C で外部ソートした行を1行ずつ返す（先頭のキーが昇順）。"""
    p = subprocess.Popen(["sort", path], stdout=subprocess.PIPE,
                         env={**os.environ, "LC_ALL": "C"},
                         text=True, encoding="utf-8")
    for line in p.stdout:
        yield line.rstrip("\n")
    p.wait()
    if p.returncode != 0:
        raise RuntimeError(f"sort failed: {path}")


def merge_match(invoice_sorted_path, master_sorted_path):
    """登録番号（13桁）の集合同士をマージジョインで照合する。

    master 側は "番号\t閉鎖フラグ" 形式。返すのは
    (照合できた件数, うちマスタ側で未閉鎖の件数)。
    """
    matched = matched_open = 0
    inv = sorted_lines(invoice_sorted_path)
    mas = sorted_lines(master_sorted_path)
    cur_m = next(mas, None)
    for num in inv:
        while cur_m is not None and cur_m.split("\t")[0] < num:
            cur_m = next(mas, None)
        if cur_m is not None and cur_m.split("\t")[0] == num:
            matched += 1
            if cur_m.split("\t")[1] == "0":
                matched_open += 1
    return matched, matched_open


def main(invoice_dir, houjin_dir, dst):
    csvs = sorted(glob.glob(os.path.join(invoice_dir, "h_all_*.csv")))
    if not csvs:
        raise RuntimeError(f"no invoice CSVs in {invoice_dir}")
    stamp_m = [s for s in csvs[0].split("_") if s.isdigit() and len(s) == 8]
    data_stamp = stamp_m[0] if stamp_m else "unknown"

    counts = Counter()          # (都道府県, 登録月) -> 件数（最新行）
    pref_status = Counter()     # (都道府県, 状態) -> 件数（最新行）
    monthly = Counter()         # 登録月 -> 件数（最新行）
    total_rows = latest_rows = 0

    tmp = tempfile.mkdtemp(prefix="invoice_agg_")
    inv_numbers_path = os.path.join(tmp, "invoice_numbers.txt")
    with open(inv_numbers_path, "w", encoding="utf-8") as num_f:
        for path in csvs:
            with open(path, encoding="utf-8-sig", newline="") as f:
                for row in csv.reader(f):
                    total_rows += 1
                    if len(row) < 24 or row[6] != "1":
                        continue
                    latest_rows += 1
                    pref = pref_name(row[12])
                    month = row[7][:7] if len(row[7]) >= 7 else "unknown"
                    counts[(pref, month)] += 1
                    pref_status[(pref, status_of(row))] += 1
                    monthly[month] += 1
                    num = row[1][1:] if row[1].startswith("T") else row[1]
                    num_f.write(num + "\n")
    print(f"invoice: total rows {total_rows}, latest rows {latest_rows}, files {len(csvs)}")

    # 法人番号マスタ側の番号一覧（番号\t閉鎖フラグ）を作る
    masters = sorted(glob.glob(os.path.join(houjin_dir, "00_zenkoku_all_*.csv")))
    if not masters:
        raise RuntimeError(f"no houjin master CSV in {houjin_dir}")
    master_path = masters[-1]
    master_numbers_path = os.path.join(tmp, "master_numbers.tsv")
    master_total = 0
    with open(master_path, encoding="utf-8", newline="") as f, \
            open(master_numbers_path, "w", encoding="utf-8") as out:
        for row in csv.reader(f):
            if len(row) < 30:
                continue
            master_total += 1
            out.write(row[1] + "\t" + ("1" if row[18] else "0") + "\n")
    print(f"houjin master: {master_total} numbers ({os.path.basename(master_path)})")

    matched, matched_open = merge_match(inv_numbers_path, master_numbers_path)
    unmatched = latest_rows - matched
    match = {
        "base": "最新履歴の法人登録（登録番号の13桁）",
        "matched": matched,
        "matched_master_active": matched_open,
        "unmatched": unmatched,
        "rate_pct": round(matched / latest_rows * 100, 2) if latest_rows else 0,
        "master_file": os.path.basename(master_path),
        "master_numbers": master_total,
    }
    print(f"match: {matched}/{latest_rows} ({match['rate_pct']}%), master-active {matched_open}")

    with open(dst, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["prefecture", "registration_month", "count"])
        for (pref, month), n in sorted(counts.items()):
            w.writerow([pref, month, n])

    stem = os.path.splitext(dst)[0]
    pref_path = stem + "_prefectures.csv"
    prefs = sorted({p for (p, _) in pref_status})
    with open(pref_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["prefecture", "total", "active", "cancelled", "expired"])
        for pref in sorted(prefs, key=lambda p: -sum(pref_status[(p, s)] for s in ("active", "cancelled", "expired"))):
            a = pref_status[(pref, "active")]
            c = pref_status[(pref, "cancelled")]
            e = pref_status[(pref, "expired")]
            w.writerow([pref, a + c + e, a, c, e])

    summary = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "data_stamp": data_stamp,
        "source_files": [os.path.basename(p) for p in csvs],
        "total_rows_including_history": total_rows,
        "latest_registrations": latest_rows,
        "status": {
            "active": sum(n for (_, s), n in pref_status.items() if s == "active"),
            "cancelled": sum(n for (_, s), n in pref_status.items() if s == "cancelled"),
            "expired": sum(n for (_, s), n in pref_status.items() if s == "expired"),
        },
        "monthly_registrations": dict(sorted(monthly.items())),
        "houjin_match": match,
    }
    # 上位都道府県（登録総数の多い順）
    totals = Counter()
    for (pref, _), n in counts.items():
        totals[pref] += n
    summary["top_prefectures"] = [[p, n] for p, n in totals.most_common(10)]
    with open(stem + "_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"wrote {dst}, {pref_path}, {stem}_summary.json")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
