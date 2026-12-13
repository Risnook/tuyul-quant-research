"""Exploratory audit of the profitable-closed subset, separate from primary ranking."""
import numpy as np
import pandas as pd

def run_diagnostics(out,grid,main_rank,evaluate):
    keys=['strategy','lag','tp','sl','trail','activation']
    g=pd.DataFrame(grid)
    pairs=g.groupby(keys).agg(ok=('eligible','min'),lower_net=('realised','min'),
            worse_score=('score','min'),lower_stress=('stress','min')).reset_index()
    candidates=pairs.loc[pairs.ok&(pairs.lower_net>0)].sort_values('worse_score',ascending=False)
    candidates.to_csv(out/'profitable_fit.csv',index=False)
    primary=main_rank[0][2]
    checks=[]
    for stage in ('train','validation','holdout','full'):
        for cost in (.0,.02,.05,.10):
            checks.append(evaluate(primary,stage,cost)[0])
    checks=pd.DataFrame(checks)
    checks.to_csv(out/'primary_cost.csv',index=False)
    if not len(candidates):return
    rows=[]
    chosen=[]
    for rank,r in enumerate(candidates.itertuples(),1):
        cfg=(r.strategy,r.lag,(r.tp,r.sl,r.trail,r.activation))
        for stage in ('full','holdout'):
            m,j=evaluate(cfg,stage)
            rows.append(dict(subset_rank=rank,**m))
            if rank==1:
                j['stage']=stage
                j['position']=4.
                j['gross_exit']=j.gross.where(j.net.notna())
                j.rename(columns={'gross':'last_mark_multiple','duration':'duration_observed_min'},inplace=True)
                j['entry_utc']=pd.to_datetime(j.entry,unit='m',utc=True)
                j['exit_utc']=pd.to_datetime(j.exit.astype(float),unit='m',utc=True)
                chosen.append(j)
    table=pd.DataFrame(rows)
    table.to_csv(out/'trailing_comparison.csv',index=False)
    pd.concat(chosen,ignore_index=True).to_csv(out/'trailing_journal.csv',index=False)
    full=table[table.stage=='full']
    name=full.iloc[0].strategy
    lines=['','## Pemeriksaan tambahan setelah hasil utama','',
      f'Dari {int(pairs.ok.sum())} konfigurasi yang memenuhi ambang sampel, {len(candidates)} memiliki neto positif pada posisi tertutup di train dan validasi. Evaluasi tambahan ini bersifat eksploratif. Pemilihan awal tidak berubah. Urutan dalam kelompok tetap memakai skor train dan validasi.','',
      f"Semua {len(candidates)} konfigurasi ini memakai trailing 15% setelah kenaikan 25%, tanpa SL awal." if ((candidates.trail==.15)&(candidates.activation==.25)&(candidates.sl==0)).all() else 'Lihat profitable_fit.csv untuk aturan setiap kandidat.', '',
      f"Pada seluruh arsip, {int((full.realised>0).sum())} dari {len(full)} mencatat neto tertutup positif, {int((full.marked>0).sum())} masih positif saat memasukkan harga terakhir posisi terbuka, dan {int((full.stress>0).sum())} tetap positif bila semua posisi unknown bernilai nol.",'',
      f'Kandidat pertama kelompok ini adalah **{name}** dengan entry open t+{int(full.iloc[0].lag)}. Hanya posisi yang melewati aktivasi trailing dapat mencatat exit. Hal ini dapat menaikkan win rate dan PF posisi tertutup karena posisi yang tidak pernah mencapai ambang bisa tetap unknown.','',
      '| Periode | Masuk | Tutup | Unknown | Neto tutup | Terkunci | Mark neto | Stres nol | DD mark % |','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in rows[:2]:
        lines.append("| {stage} | {n} | {closed} | {unknown} | {realised:.2f} | {locked:.2f} | {marked:.2f} | {stress:.2f} | {dd_marked:.2f} |".format(**r))
    lines+=['','## Biaya dan hasil kandidat utama di seluruh arsip','',
       '| Potongan total | Tutup | Unknown | Neto tutup | PF | DD mark % |',
       '|---|---:|---:|---:|---:|---:|']
    for t in checks[checks.stage=='full'].itertuples():
        lines.append(f'| {t.cost:.0%} | {t.closed} | {t.unknown} | {t.realised:.2f} | {t.PF:.3f} | {t.dd_marked:.2f} |')
    lines+=['','Biaya dalam model dibebankan terhadap pokok setiap posisi. Skenario ini tidak mengukur biaya aktual on-chain. Harga terakhir dapat kedaluwarsa sehingga tidak menjamin modal bisa dipulihkan.']
    with (out/'V3.md').open('a') as f:
        f.write('\n'.join(lines)+'\n')
