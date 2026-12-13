"""Read-only diagnostics after parameter lock. Does not tune or generate signals."""
import json
from pathlib import Path
import numpy as np
import pandas as pd

def summarize(folder='out'):
    path=Path(folder)
    def read(name):
        return pd.read_csv(path/(name+'.csv'))
    bounds=json.loads((path/'lock.json').read_text())['bounds']
    journal=read('journal')
    rank=read('ranking')
    events=read('events')
    original=read('benchmark')
    cfg=rank.iloc[0]
    rows=[]
    for label,left,right in [('train',bounds[0],bounds[3]),('validation',bounds[3],bounds[4]),
                             ('holdout',bounds[4],bounds[5]),('pooled',bounds[0],bounds[5])]:
        j=original[(original.signal>=left)&(original.signal+16<=right)]
        v=j.pnl
        loss=-v[v<0].sum()
        rows.append(dict(stage=label,n=len(j),wins=(v>0).sum(),net=v.sum(),expectancy=v.mean(),
                         PF=v[v>0].sum()/loss if loss else np.nan,ex1=v.sum()-v.nlargest(1).clip(lower=0).sum()))
    v2=pd.DataFrame(rows)
    v2.to_csv(path/'v2_fixed.csv',index=False)
    vh=v2.iloc[2]
    rng=np.random.default_rng(20261213)
    intervals=[]
    for name in rank.strategy:
        g=journal[journal.strategy==name]
        # Conditional on the executed simulation journal. Preserve within-hour clusters.
        blocks=g.groupby((g.entry-bounds[4])//60).pnl.agg(['sum','size'])
        if len(blocks)>=5:
            k=rng.integers(0,len(blocks),size=(5000,len(blocks)))
            boot=blocks['sum'].to_numpy()[k].sum(1)/blocks['size'].to_numpy()[k].sum(1)
            lo,hi=np.quantile(boot,[.025,.975])
        else:
            lo=hi=np.nan
        intervals.append(dict(strategy=name,active_hours=len(blocks),lo=lo,hi=hi,
                 net_before_cost=(g.gross-1).sum()*4,net=g.pnl.sum(),gap_losses=g[g.reason=='gap'].pnl.sum()))
    band=pd.DataFrame(intervals)
    band.to_csv(path/'uncertainty.csv',index=False)
    full=events[events.minutes60==60]
    groups={'pump200':full[full.max60>=2],'dump':full[(full.max60<.5)&(full.close60<=-.5)]}
    rec=[]
    for name,g in groups.items():
        for col in events.columns[:24]:
            rec.append(dict(group=name,variable=col,n=g[col].count(),mints=g[g[col].notna()].mint.nunique(),
                         q25=g[col].quantile(.25),median=g[col].median(),q75=g[col].quantile(.75)))
    comparison=pd.DataFrame(rec)
    comparison.to_csv(path/'matched_horizon.csv',index=False)
    # Same-horizon descriptive strata. Never used for model selection.
    e=events[(events.ts>=bounds[4])&(events.ts+16<=bounds[5])].copy()
    e['pessimistic']=e.close15.fillna(-1)-.05
    e['observed']=e.close15-.05
    by=[]
    for col,condition in [('stoch',e.stoch<20),('depth',e.depth>=.3),('age',e.age>=60),
                          ('atr',e.atr<.10),('smart_decile9',e.smart_decile9>=.2),('buyshare',e.buyshare>=.65)]:
        for value in [True,False]:
            a=e[e[col].notna()&(condition==value)]
            by.append(dict(indicator=col,passes=value,n=len(a),complete=a.observed.count(),
                       mean_gap_loss=a.pessimistic.mean(),observed_only=a.observed.mean()))
    strat=pd.DataFrame(by)
    strat.to_csv(path/'gap_sensitivity.csv',index=False)
    if 'seen_before_holdout' in journal:
        journal.groupby(['strategy','seen_before_holdout']).agg(n=('mint','size'),mints=('mint','nunique'),
            net=('pnl','sum'),expectancy=('pnl','mean')).to_csv(path/'by_prior_observation.csv')
    rows=read('outcomes').query('horizon==60').set_index('group')
    sh=strat.iloc[0]
    sn=strat.iloc[1]
    w=read('walk_forward')
    br=band.iloc[0]
    stress=read('sensitivity')
    stress=stress[(stress.strategy==cfg.strategy)&(stress['size']==4)]
    lines=['# Keputusan riset TUYUL V1','',
        '**Belum ada kandidat yang memenuhi syarat.** Pertahankan mode riset offline. Tidak ada order atau bukti fill.','',
        f"Pilihan train dan validasi adalah {cfg.strategy}. Pada holdout terdapat {cfg.n} posisi dari {cfg['unique']} mint, neto {cfg.net:+.2f} USDC dari modal 200, PF {cfg.PF:.2f} dan drawdown {cfg.dd_pct:.2f}%. Tanpa tiga laba terbesar, neto menjadi {cfg.ex3:+.2f} USDC.",'',
        f"Estimasi per posisi {cfg.expectancy:+.3f} USDC. Rentang bootstrap 95% [{br.lo:+.3f}, {br.hi:+.3f}] memakai {br.active_hours} blok jam aktif dan 5.000 resampling. Perhitungan ini bersyarat pada jurnal dan tidak mengulang alokasi modal. Sedikit blok, korelasi lintas jam dan banyak pengujian membatasi interpretasinya.",'',
        f"Tanpa potongan biaya pada jurnal yang sama, neto {br.net_before_cost:+.2f} USDC. Skenario biaya 2 poin menghasilkan {stress.iloc[1].net:+.2f} USDC. Skenario 10 poin dan 5% risiko gagal jual menghasilkan {stress.iloc[3].net:+.2f} USDC.",'',
        'Laba tiga evaluasi walk-forward secara berurutan adalah '+', '.join(f'{n:+.2f}' for n in w.net)+' USDC. Setiap evaluasi memakai modal baru.','',
        '## Mengapa V2 terlihat bagus','',
        f"V2 asli keluar setelah 15 menit. Seluruh arsip memberi {v2.iloc[3].net:+.2f} USDC dari {int(v2.iloc[3].n)} posisi. Holdout hanya memberi {vh.net:+.2f} USDC dari {int(vh.n)} posisi. Setelah satu pemenang terbesar dihilangkan, hasil holdout menjadi {vh.ex1:+.2f} USDC. Varian V2 pada ranking.csv memakai exit pilihan validasi yang dapat berbeda dari V2 asli.",'',
        '## Perbandingan setelah koreksi','',
        f"Ada {len(events)} observasi dengan open acuan. Hanya {len(full)} memiliki 60 candle lanjutan berurutan. {len(events)-len(full)} sisanya terputus atau mencapai ujung arsip. Angka puncak yang teramati mencakup jendela parsial. Satu observasi dapat melewati beberapa target.",'',
        '| Target | Tersentuh selama pengamatan | Tersentuh di jendela lengkap |','|---|---:|---:|']
    for key,r in rows.iloc[:5].iterrows():
        lines.append(f"| {key} | {int(r.events)} | {int(r.complete_events)} |")
    lines+=['',f"Perbandingan berikut hanya memakai jendela lengkap. Kelompok pump sempat mencapai 3× ({len(groups['pump200'])} kasus). Kelompok dump tidak mencapai +50% dan ditutup turun minimal 50% ({len(groups['dump'])} kasus). Nilai adalah median setiap fitur yang tersedia. Jumlah sampel tiap baris ada di matched_horizon.csv.",'',
           '| Variabel | Pump +200% | Dump |','|---|---:|---:|']
    for key,label in [('depth','Kedalaman (fraksi)'),('age','Usia dari kelulusan (menit)'),('volume','Volume 5 menit (SOL)'),('volratio','Rasio volume 5 menit terhadap 5 menit sebelumnya'),('netflow','Netflow 5 menit (SOL)'),('rsi','RSI'),('stoch','Stoch RSI K')]:
        lines.append('| '+label+' | '+' | '.join(f'{g[key].median():.3f}' for g in groups.values())+' |')
    lines+=['','Usia dan kelengkapan sangat berbeda antarkelompok. Gunakan perbedaan ini untuk merumuskan hipotesis baru pada data berikutnya. Sampel lengkap cenderung menonjolkan token yang terus aktif.', '',
        '## Stoch RSI dan data putus','',
        f"Pada holdout dengan waktu keluar 15 menit, K < 20 menghasilkan rata-rata {sh.mean_gap_loss:.2%} ({sh.n} observasi), dibanding {sn.mean_gap_loss:.2%} ({sn.n} observasi) untuk K ≥ 20. Data putus dihitung rugi pokok plus biaya. Jika hanya harga keluar yang teramati dipakai, hasil menjadi {sh.observed_only:.2%} dan {sn.observed_only:.2%}. Seleksi berdasarkan kelengkapan masa depan tidak dapat dipakai saat entry.",'',
        'Market cap dan likuiditas USD tidak memiliki pasangan snapshot yang memenuhi syarat pada sampel indikator holdout. Nilai smart money mewakili belanja desil 9. Perubahan saldo, identitas pemilik, wash trading riil dan rug pull tidak dapat diverifikasi independen.','',
        '[Tabel hasil dan grafik](REPORT.md) · [Aturan dan cara reproduksi](../README.md)']
    (path/'INSIGHTS.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__':
    import sys
    summarize(sys.argv[1] if len(sys.argv)>1 else 'out')
