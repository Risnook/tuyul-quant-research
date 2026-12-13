from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

def render(t,examples,curves,rank,bm,audit,bounds,pair):
    path=Path('out')
    plt.rcParams.update({'axes.spines.top':False,'axes.spines.right':False,'font.size':10,'axes.titleweight':'bold'})
    fig,ax=plt.subplots(figsize=(10,4),layout='constrained')
    for name in rank.strategy.iloc[:3]:
        c=curves[curves.strategy==name]
        if len(c):
            ax.plot((c.ts-bounds[4])/60,c.equity,label=name,lw=1.6)
    ax.axhline(200,color='gray',ls='--',lw=.8)
    ax.set(title='Holdout  /  Tiga peringkat teratas dari train dan validasi',xlabel='Jam sejak awal holdout (UTC)',ylabel='Ekuitas simulasi (USDC)')
    ax.legend(fontsize=8)
    ax.grid(alpha=.2)
    fig.savefig(path/'equity.png',dpi=150)
    plt.close(fig)
    fig,axes=plt.subplots(2,1,figsize=(10,6),layout='constrained')
    for ax,(title,i),color in zip(axes,examples.items(),['#037766','#b43625']):
        x=np.arange(-15,60)
        ax.plot(x,100*(t.c[i+x]/t.o[i]-1),color=color,lw=1.7)
        ax.fill_between(x,100*(t.l[i+x]/t.o[i]-1),100*(t.h[i+x]/t.o[i]-1),color=color,alpha=.16)
        ax.axvline(0,ls='--',lw=.9,color='#52565b')
        ax.axhline(0,lw=.5,color='#52565b')
        ax.set_title(title+'   /   '+str(pd.Timestamp(int(t.ts[i]),unit='m',tz='UTC'))[:16]+' UTC'+'\n'+t.mint[i],fontsize=10)
        ax.set(
               ylabel='Perubahan (%)',xlabel='Menit dari open acuan')
        ax.grid(alpha=.2)
    fig.savefig(path/'examples.png',dpi=150)
    plt.close(fig)
    dates=[str(pd.Timestamp(x,unit='m',tz='UTC'))[:16] for x in bounds]
    lines=['# TUYUL Quant Research Engine V1','',
        '**Keputusan — belum ada strategi tervalidasi.** Semua transaksi adalah replay harga. Jumlah eksekusi terverifikasi 0 dari syarat 200. Data ini pernah dipakai untuk eksplorasi V2. Uji terakhir tetap bersifat retrospektif.','',
        f"Data mencakup {audit['clean']:,} bar valid dari {audit['mints']:,} mint. Sebanyak {audit['gaps']:,} jeda memutus rangkaian per mint. Lihat coverage.csv dan audit.json.",'',
        '## Urutan strategi yang dikunci sebelum evaluasi akhir','',
        f'Train dimulai {dates[0]} UTC, validasi {dates[3]}, holdout {dates[4]} hingga sebelum {dates[5]}. Hybrid train memakai {pair[0]} dan {pair[1]}.', '',
        'Angka di tabel berikut hanya untuk holdout. Modal awal 200 USDC, posisi tetap 4 USDC. Ekspektasi dan laba bersih dalam USDC. DD memakai ekuitas penutupan per menit. PF kosong jika tidak ada sampel.','',
        '| Strategi | Lag | Exit | N | Win % | PF | Ekspektasi | DD % | Neto | Tanpa 3 terbaik |',
        '|---|---:|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in rank.itertuples():
        lines.append(f'| {r.strategy} | {r.lag} | {r.rule} | {r.n} | {r.win_pct:.1f} | {r.PF:.2f} | {r.expectancy:.3f} | {r.dd_pct:.1f} | {r.net:+.2f} | {r.ex3:+.2f} |'.replace('nan','—'))
    lines+=['','![Kurva](equity.png)','','## Pembanding dan contoh harga','',
        f"V2 asli, open berikutnya dan keluar 15 menit, menghasilkan {bm['n']} posisi dengan neto {bm['net']:+.2f} USDC di seluruh arsip yang memenuhi batas waktu. Lihat benchmark.csv.",'',
        'Kedua contoh berasal dari kelompok pullback umum dengan 60 menit lanjutan lengkap. Dipilih berdasarkan median puncak di tiap kelompok. Area berwarna menunjukkan low hingga high. Harga puncak hanya menunjukkan batas atas yang teramati.','',
        '![Contoh](examples.png)','','## Batas interpretasi','',
        'Biaya dan slippage diasumsikan 5 poin persentase per posisi. Kurs SOL terhadap USDC dianggap konstan. Saat bar keluar hilang, simulasi kehilangan pokok beserta biaya. Uji sensitivitas juga menghapus hasil jual secara deterministik. Tidak ada rekaman order, rute, latensi atau konfirmasi fill.', '',
        'Hindari penggunaan riil. Perlu data baru lintas kondisi pasar, minimal 200 transaksi yang dapat dieksekusi, PF net minimal 1,5, ekspektasi positif, DD holdout maksimal 10% dan paper trading minimal 30 hari. Belum ada paper trading V1.']
    (path/'REPORT.md').write_text('\n'.join(lines)+'\n')
