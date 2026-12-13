# TUYUL Quant Research Engine V1

**Keputusan — belum ada strategi tervalidasi.** Semua transaksi adalah replay harga. Jumlah eksekusi terverifikasi 0 dari syarat 200. Data ini pernah dipakai untuk eksplorasi V2. Uji terakhir tetap bersifat retrospektif.

Data mencakup 1,033,011 bar valid dari 28,721 mint. Sebanyak 377,142 jeda memutus rangkaian per mint. Lihat coverage.csv dan audit.json.

## Urutan strategi yang dikunci sebelum evaluasi akhir

Train dimulai 2026-09-14 02:58 UTC, validasi 2026-09-20 07:07, holdout 2026-09-20 20:09 hingga sebelum 2026-09-21 09:11. Hybrid train memakai ema dan vwap.

Angka di tabel berikut hanya untuk holdout. Modal awal 200 USDC, posisi tetap 4 USDC. Ekspektasi dan laba bersih dalam USDC. DD memakai ekuitas penutupan per menit. PF kosong jika tidak ada sampel.

| Strategi | Lag | Exit | N | Win % | PF | Ekspektasi | DD % | Neto | Tanpa 3 terbaik |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| Hybrid train | 1 | bracket | 61 | 16.4 | 0.45 | -0.342 | 12.5 | -20.84 | -26.24 |
| Breakout Retest | 3 | bracket | 36 | 27.8 | 0.50 | -0.262 | 4.8 | -9.42 | -14.82 |
| Smart Money Pullback proxy | 1 | bracket | 71 | 16.9 | 0.18 | -0.815 | 28.9 | -57.88 | -63.28 |
| Hybrid flow | 1 | bracket | 56 | 19.6 | 0.47 | -0.284 | 8.8 | -15.93 | -21.33 |
| Volume Absorption | 3 | bracket | 62 | 16.1 | 0.22 | -0.532 | 17.5 | -33.00 | -38.40 |
| Early Pullback | 1 | bracket | 128 | 15.6 | 0.23 | -0.848 | 55.2 | -108.49 | -113.89 |
| Adaptive Pullback | 3 | time5 | 91 | 22.0 | 0.39 | -0.625 | 35.0 | -56.92 | -87.29 |
| Liquidity Sweep and Reclaim | 3 | time5 | 76 | 26.3 | 0.20 | -0.798 | 30.7 | -60.67 | -69.84 |
| Reversal Confirmation | 3 | time5 | 126 | 23.8 | 0.51 | -0.522 | 33.3 | -65.73 | -112.91 |
| All pullbacks | 3 | time5 | 165 | 19.4 | 0.19 | -1.193 | 98.4 | -196.89 | -228.92 |
| Pullback V2 | 1 | time5 | 3 | 33.3 | 1.05 | 0.074 | 2.3 | +0.22 | -4.21 |

![Kurva](equity.png)

## Pembanding dan contoh harga

V2 asli, open berikutnya dan keluar 15 menit, menghasilkan 11 posisi dengan neto +70.68 USDC di seluruh arsip yang memenuhi batas waktu. Lihat benchmark.csv.

Kedua contoh berasal dari kelompok pullback umum dengan 60 menit lanjutan lengkap. Dipilih berdasarkan median puncak di tiap kelompok. Area berwarna menunjukkan low hingga high. Harga puncak hanya menunjukkan batas atas yang teramati.

![Contoh](examples.png)

## Batas interpretasi

Biaya dan slippage diasumsikan 5 poin persentase per posisi. Kurs SOL terhadap USDC dianggap konstan. Saat bar keluar hilang, simulasi kehilangan pokok beserta biaya. Uji sensitivitas juga menghapus hasil jual secara deterministik. Tidak ada rekaman order, rute, latensi atau konfirmasi fill.

Hindari penggunaan riil. Perlu data baru lintas kondisi pasar, minimal 200 transaksi yang dapat dieksekusi, PF net minimal 1,5, ekspektasi positif, DD holdout maksimal 10% dan paper trading minimal 30 hari. Belum ada paper trading V1.
