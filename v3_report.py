"""Render the selected configuration, all families and explicit censoring sensitivity."""
import pandas as pd
import numpy as np

FORMULA={
'pullback_all':'D ≥ 15% dan V > 0',
'shallow_volume':'15% ≤ D < 30% dan volume sedang',
'depth_volume':'koreksi inti',
'depth_volume_buy':'koreksi inti dan B ≥ 70%',
'orderflow':'koreksi inti, B ≥ 70% dan F < 0',
'orderflow_light':'koreksi inti, B ≥ 70% dan jual ringan',
'orderflow_relaxed':'koreksi inti, B ≥ 65% dan F < 0',
'orderflow_shallow':'15% ≤ D < 30%, volume sedang, B ≥ 70% dan F < 0',
'contraction':'koreksi inti, B ≥ 70%, F < 0 dan volume menyusut',
'low_atr':'koreksi inti, B ≥ 70%, F < 0 dan ATR14/close < 10%',
'reserve':'koreksi inti, B ≥ 70%, F < 0 dan cadangan ≥ 100 SOL',
'reclaim':'koreksi inti, jual ringan dan rebound',
'rebound_light':'D ≥ 15%, volume sedang, jual ringan, rebound dan B ≥ 60%',
'contract_rebound':'D ≥ 15%, volume sedang, volume menyusut, rebound dan B ≥ 60%',
'liquid_rebound':'D ≥ 15%, cadangan ≥ 100 SOL, ATR14/close < 10%, rebound dan F > 0',
'shallow_flow':'15% ≤ D < 30%, B ≥ 60%, F > 0 dan volume menyusut',
'stoch_reclaim':'D ≥ 15%, Stoch RSI K < 20, F > 0 dan rebound'}

def num(x):
    if pd.isna(x):return '—'
    if np.isinf(x):return '∞'
    return f'{x:.3f}'.replace('.',',')

def rule(r):
    tp=f'TP +{r.tp:.0%}' if r.tp else 'tanpa TP'
    sl=f'SL −{r.sl:.0%}' if r.sl else 'tanpa SL tetap'
    trail=f'trailing {r.trail:.0%} aktif setelah +{r.activation:.0%}' if r.trail else 'tanpa trailing'
    return f'open t+{int(r.lag)}, {tp}, {sl}, {trail}'

def report(path,notes,s,j,stress,audit):
    winner=s[s['rank']==1]
    w=winner[winner.stage=='holdout'].iloc[0]
    assert set(s.strategy)==set(FORMULA)
    h=s[s.stage=='holdout']
    lines=['# TUYUL • Adaptive Pullback V3','',
      '**Status riset eksploratif.** Semua hasil berasal dari simulasi harga dalam SOL dengan kurs SOL/USDC konstan. Belum ada bukti eksekusi. Holdout pernah digunakan dalam V1.','',
      f"Arsip memuat {audit['clean']} candle sah dari {audit['mints']} mint. Dari {notes['configs']} kombinasi, {notes['eligible_configs']} memenuhi ambang ukuran sampel dan kelengkapan di train serta validasi.",'',
      f"## Kandidat peringkat pertama — {w.strategy}",'',
      f"Gunakan {FORMULA[w.strategy]}. Saat syarat berubah dari tidak terpenuhi menjadi terpenuhi, simulasi menggunakan {rule(w)}. Tanpa batas umur, batas durasi atau cooldown waktu. Satu posisi per mint.",'',
      'D adalah penurunan close dari high tertinggi 15 menit. V adalah volume SOL 5 menit. Volume sedang berarti 100 ≤ V < 1.000. Koreksi inti berarti 30% ≤ D ≤ 60% dengan volume sedang. B adalah porsi transaksi beli selama 15 menit. F adalah SOL beli dikurangi SOL jual selama 5 menit. Jual ringan berarti −10% ≤ F/V < 0. Rebound memerlukan close di atas open dan close sebelumnya. Volume menyusut berarti V di bawah volume 5 menit sebelumnya.', '',
      '## Hasil kandidat terkunci','',
      '| Periode | Masuk | Tutup | Menang | Kalah | Unknown | WR % | PF | Neto USDC | E per tutup | DD bertanda % | DD tertutup % |',
      '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in winner.itertuples():
        lines.append(f'| {r.stage} | {r.n} | {r.closed} | {r.wins} | {r.losses} | {r.unknown} | {num(r.win_pct)} | {num(r.PF)} | {num(r.realised)} | {num(r.expectancy_closed)} | {num(r.dd_marked)} | {num(r.dd_closed)} |')
    lines+=['','Full menjalankan satu portofolio tanpa reset di batas periode. Tiap periode terpisah memulai ulang modal 200 USDC, ukuran 4 USDC, dan biaya total 5 poin persentase per posisi. Jangan menjumlahkan hasil antarperiode. DD bertanda menilai posisi pada close setiap menit dan memakai harga terakhir bila data terputus. DD tertutup memakai laba kumulatif dari penutupan saja.', '',
        '## Dampak ketidakpastian','',
        '| Periode | Gap atau akhir seri | Batas periode | Terkunci USDC | Neto pada mark | Stres nol | Tanpa 1 terbaik | Tanpa 3 terbaik |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in winner.itertuples():
        lines.append(f'| {r.stage} | {r.gaps} | {r.boundary} | {num(r.locked)} | {num(r.marked)} | {num(r.stress)} | {num(r.without_best)} | {num(r.without_three)} |')
    lines+=['','Unknown berarti harga keluar tidak diketahui. Modal dan biaya tetap terkunci. WR, PF, ekspektasi dan neto hanya memakai posisi tertutup. Stres nol mengasumsikan seluruh posisi unknown kehilangan pokok dan biaya. Harga terakhir dapat kedaluwarsa. Skenario tanpa pemenang mempertahankan jurnal lain dan tidak mengalokasikan ulang modal.', '',
       '## Holdout menurut urutan train dan validasi','',
       '| Strategi | Aturan | Tutup | Unknown | WR % | PF | Neto | E | DD % |',
       '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in h.itertuples():
        lines.append(f'| {r.strategy} | {rule(r)} | {r.closed} | {r.unknown} | {num(r.win_pct)} | {num(r.PF)} | {num(r.realised)} | {num(r.expectancy_closed)} | {num(r.dd_marked)} |')
    lines+=['','## Sensitivitas kandidat pertama pada holdout','',
        '| Biaya | Lag | Tutup | Unknown | Neto USDC | PF | Stres nol |','|---|---:|---:|---:|---:|---:|---:|']
    for r in stress[stress['rank']==1].itertuples():
        lines.append(f'| {r.cost:.0%} | {r.lag} | {r.closed} | {r.unknown} | {num(r.realised)} | {num(r.PF)} | {num(r.stress)} |')
    lines+=['','## Batas waktu UTC','']
    for stage,(a,b) in notes['bounds'].items():
        lines.append(f"- {stage} mulai {pd.Timestamp(a,unit='m')} sampai sebelum {pd.Timestamp(b,unit='m')}.")
    lines+=['','## Syarat entry tiap keluarga','']+[f'- {k} — {v}.' for k,v in FORMULA.items()]
    lines+=['','## Metode pemilihan','',
       'Prioritas untuk kombinasi dengan ≥20 penutupan, ≥15 mint berbeda yang masuk dan ≥50% posisi terselesaikan pada masing-masing train dan validasi. Skor periode = (neto tanpa satu laba terbesar − modal terkunci termasuk biaya) / (4 × jumlah masuk) − 0,15 / akar jumlah mint − 0,0025 × DD bertanda dalam persen. Gunakan skor yang lebih rendah dari train dan validasi. Nilai kosong ditandai garis. Kandidat terbaik relatif masih dapat merugi.', '',
       'Data OHLC tidak menyertakan urutan intramenit. Stop menang jika TP dan stop tersentuh di candle sama. Jika open sudah di bawah stop, replay memakai open. Trailing memakai puncak candle yang sudah selesai. Sinyal tanpa open kontinu dicatat sebagai no_entry. Jeda data tidak membuktikan rug pull. Tidak ada transaksi riil, quote dua arah, verifikasi sellability, atau bukti fill.']
    (path/'V3.md').write_text('\n'.join(lines)+'\n')
    winner.to_csv(path/'v3_selected.csv',index=False)
    j[j.strategy==w.strategy].to_csv(path/'v3_selected_journal.csv',index=False)
