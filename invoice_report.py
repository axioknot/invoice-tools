#!/usr/bin/env python3
"""集計CSVから可視化HTMLと通知文を作る。

使い方: python3 invoice_report.py 集計.csv 出力.html 通知文.txt
集計CSVと同じ場所にある _prefectures.csv と _summary.json を併せて読む。
出典: 国税庁適格請求書発行事業者公表サイト（国税庁）をもとに作成
HTMLの様式は分析基盤の共通レポートテンプレート（analysis-hub）に従う。
"""
import csv
import html as html_mod
import json
import os
import sys
import urllib.request

SOURCE_CREDIT = "出典: 国税庁適格請求書発行事業者公表サイト（国税庁）をもとに作成"


def render_page(title, kicker, h1, lede, body, foot):
    """共通レポートテンプレート（analysis-hub）でページを組み立てる。"""
    here = os.path.dirname(os.path.abspath(__file__))
    tpl_path = os.path.join(here, "..", "analysis-hub", "report_template.html")
    try:
        with open(tpl_path, encoding="utf-8") as f:
            tpl = f.read()
    except OSError:
        tpl = None
    if tpl is None:
        return ("<!DOCTYPE html>\n<html lang=\"ja\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                "<title>%s</title></head><body><h1>%s</h1>%s%s<footer>%s</footer></body></html>"
                % (title, h1, lede, body, foot))
    page = tpl
    for key, val in (("{{TITLE}}", title), ("{{KICKER}}", kicker), ("{{H1}}", h1),
                     ("{{LEDE}}", lede), ("{{BODY}}", body), ("{{FOOT}}", foot)):
        page = page.replace(key, val)
    return page


def section(no, label, title, inner):
    return ('<section class="sec"><div class="sec-head">'
            '<span class="sec-no">%s</span><span class="sec-label">%s</span><h2>%s</h2>'
            '</div>%s</section>' % (no, label, title, inner))


def svg_bars(monthly, months):
    w, h, pad = 960, 320, 44
    top = max((monthly.get(m, 0) for m in months), default=1)
    bw = (w - pad * 2) / max(len(months), 1)
    parts = ['<svg viewBox="0 0 %d %d" xmlns="http://www.w3.org/2000/svg" role="img">' % (w, h)]
    parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#8A877C"/>' % (pad, h - pad, w - pad, h - pad))
    for i, m in enumerate(months):
        v = monthly.get(m, 0)
        x = pad + i * bw
        bh = (h - pad * 2) * v / top
        parts.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#072A7C"><title>%s: %s件</title></rect>'
                     % (x + 1, h - pad - bh, bw - 2, bh, m, format(v, ",")))
        if i % 3 == 0:
            parts.append('<text x="%.1f" y="%d" font-size="12" text-anchor="middle" fill="#55534E">%s</text>'
                         % (x + bw / 2, h - pad + 16, m[2:]))
    parts.append("</svg>")
    return "".join(parts)


def main(src, html_out, notify_out):
    stem = os.path.splitext(src)[0]
    with open(stem + "_summary.json", encoding="utf-8") as f:
        summary = json.load(f)
    prefs = []
    with open(stem + "_prefectures.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            prefs.append({k: (v if k == "prefecture" else int(v)) for k, v in row.items()})

    monthly = summary["monthly_registrations"]
    months = sorted(monthly)
    stamp = summary["data_stamp"]
    stamp_month = "%s-%s" % (stamp[:4], stamp[4:6]) if len(stamp) == 8 else months[-1]
    # 登録年月日は効力の発生日で、将来の日付を指定した登録もある。
    # 見出しとグラフはデータ時点の月までに限り、将来分は別に数える。
    past_months = [m for m in months if m <= stamp_month]
    future_total = sum(n for m, n in monthly.items() if m > stamp_month)
    last, prev = past_months[-1], past_months[-2]
    st = summary["status"]
    match = summary["houjin_match"]
    stamp_disp = "%s-%s-%s" % (stamp[:4], stamp[4:6], stamp[6:8]) if len(stamp) == 8 else stamp

    lines = [
        "【インボイス登録・月次まとめ（法人）】",
        "データ時点: %s（全件データの公表日）" % stamp_disp,
        "登録総数: %s件（有効 %s件／取消 %s件／失効 %s件）" % (
            format(summary["latest_registrations"], ","),
            format(st["active"], ","), format(st["cancelled"], ","), format(st["expired"], ",")),
    ]
    d = monthly[last] - monthly[prev]
    lines.append("新規登録（登録年月日ベース）: %s は %s件（前月比 %s%s件）" % (
        last, format(monthly[last], ","), "+" if d >= 0 else "", format(d, ",")))
    if future_total:
        first_future = min(m for m in monthly if m > stamp_month)
        lines.append("将来の日付で登録される分: %s件（%s以降）" % (
            format(future_total, ","), first_future))
    top3 = summary["top_prefectures"][:3]
    lines.append("登録の多い都道府県: " + "、".join("%s %s件" % (p, format(n, ",")) for p, n in top3))
    lines.append("法人番号マスタとの照合: %s件中 %s件が一致（%s%%）" % (
        format(summary["latest_registrations"], ","),
        format(match["matched"], ","), match["rate_pct"]))
    lines.append(SOURCE_CREDIT)
    notify_text = "\n".join(lines)

    recent = past_months[-24:]
    chart = '<div class="chart">%s</div>' % svg_bars(monthly, recent)
    chart_note = ('<p class="note">登録年月日ベースの月次件数（最新履歴のみ）。直近24か月'
                  '（%s〜%s）を表示しています。制度開始（2023年10月1日）前に登録申請した法人も'
                  '登録年月日は2023年10月1日となるため、それ以前の月には現れません。'
                  '登録年月日は効力の発生日で、将来の日付を指定した登録が%s件あります'
                  '（グラフには含めていません）。</p>'
                  % (recent[0], last, format(future_total, ",")))
    body = section("01", "CHART", "月次の新規登録件数", chart + chart_note)

    trs = []
    for r in prefs[:20]:
        trs.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            html_mod.escape(r["prefecture"]), format(r["total"], ","),
            format(r["active"], ","), format(r["cancelled"], ","), format(r["expired"], ",")))
    gt = {k: sum(r[k] for r in prefs) for k in ("total", "active", "cancelled", "expired")}
    trs.append("<tr><td>全国計</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
        format(gt["total"], ","), format(gt["active"], ","),
        format(gt["cancelled"], ","), format(gt["expired"], ",")))
    pref_table = ('<div class="table-wrap"><table class="data"><thead><tr>'
                  "<th>都道府県</th><th>登録総数</th><th>有効</th><th>取消</th><th>失効</th>"
                  "</tr></thead><tbody>%s</tbody></table></div>" % "".join(trs))
    pref_note = ('<p class="note">本店又は主たる事務所の所在地の都道府県コードで集計し、'
                 '登録総数の多い順に上位20件と全国計を表示しています。「国外・不明」は、'
                 '国外事業者など都道府県コードを持たない登録です。</p>')
    body += section("02", "DATA", "都道府県別の登録状況", pref_table + pref_note)

    match_rows = "".join([
        "<tr><td>照合対象（最新履歴の法人登録）</td><td>%s件</td></tr>" % format(summary["latest_registrations"], ","),
        "<tr><td>法人番号マスタに一致</td><td>%s件（%s%%）</td></tr>" % (format(match["matched"], ","), match["rate_pct"]),
        "<tr><td>うち、マスタ側で未閉鎖</td><td>%s件</td></tr>" % format(match["matched_master_active"], ","),
        "<tr><td>一致しなかった登録</td><td>%s件</td></tr>" % format(match["unmatched"], ","),
    ])
    match_table = ('<div class="table-wrap"><table class="data"><thead><tr>'
                   "<th>項目</th><th>件数</th></tr></thead><tbody>%s</tbody></table></div>" % match_rows)
    match_note = ('<p class="note">法人の登録番号は「T＋法人番号13桁」のため、13桁部分を'
                  '法人番号マスタ（%s、%s件）と照合しました。一致しなかった登録には、'
                  '法人番号を持たない人格のない社団等、国外事業者、両データの時点差'
                  '（全件データの基準日とマスタの更新日のずれ）などが含まれ得ますが、'
                  '内訳は切り分けられていません。</p>'
                  % (html_mod.escape(match["master_file"]), format(match["master_numbers"], ",")))
    body += section("03", "DATA", "法人番号との照合", match_table + match_note)

    foot = "<p>%s</p>" % SOURCE_CREDIT
    page = render_page("インボイス登録の動向（法人・月次）", "INVOICE REGISTRY / MONTHLY",
                       "インボイス登録の動向（法人）", "", body, foot)
    with open(html_out, "w", encoding="utf-8") as f:
        f.write(page)
    with open(notify_out, "w", encoding="utf-8") as f:
        f.write(notify_text + "\n")
    print(notify_text)

    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if url:
        req = urllib.request.Request(url, data=json.dumps({"content": notify_text}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "invoice-tools/0.1"})
        urllib.request.urlopen(req, timeout=30)
        print("notified: discord webhook")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
