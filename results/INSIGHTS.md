# Keputusan riset TUYUL V1

**Belum ada kandidat yang memenuhi syarat.** Pertahankan mode riset offline. Tidak ada order atau bukti fill.

Pilihan train dan validasi adalah Hybrid train. Pada holdout terdapat 61 posisi dari 50 mint, neto -20.84 USDC dari modal 200, PF 0.45 dan drawdown 12.52%. Tanpa tiga laba terbesar, neto menjadi -26.24 USDC.

Estimasi per posisi -0.342 USDC. Rentang bootstrap 95% [-0.600, -0.046] memakai 13 blok jam aktif dan 5.000 resampling. Perhitungan ini bersyarat pada jurnal dan tidak mengulang alokasi modal. Sedikit blok, korelasi lintas jam dan banyak pengujian membatasi interpretasinya.

Tanpa potongan biaya pada jurnal yang sama, neto -8.64 USDC. Skenario biaya 2 poin menghasilkan -13.52 USDC. Skenario 10 poin dan 5% risiko gagal jual menghasilkan -54.95 USDC.

Laba tiga evaluasi walk-forward secara berurutan adalah -25.91, -47.22, -20.84 USDC. Setiap evaluasi memakai modal baru.

## Mengapa V2 terlihat bagus

V2 asli keluar setelah 15 menit. Seluruh arsip memberi +70.68 USDC dari 11 posisi. Holdout hanya memberi +5.21 USDC dari 3 posisi. Setelah satu pemenang terbesar dihilangkan, hasil holdout menjadi -4.94 USDC. Varian V2 pada ranking.csv memakai exit pilihan validasi yang dapat berbeda dari V2 asli.

## Perbandingan setelah koreksi

Ada 1949 observasi dengan open acuan. Hanya 438 memiliki 60 candle lanjutan berurutan. 1511 sisanya terputus atau mencapai ujung arsip. Angka puncak yang teramati mencakup jendela parsial. Satu observasi dapat melewati beberapa target.

| Target | Tersentuh selama pengamatan | Tersentuh di jendela lengkap |
|---|---:|---:|
| peak +50% | 351 | 149 |
| peak +100% | 162 | 78 |
| peak +200% | 67 | 44 |
| peak +300% | 30 | 24 |
| peak +1000% | 6 | 2 |

Perbandingan berikut hanya memakai jendela lengkap. Kelompok pump sempat mencapai 3× (44 kasus). Kelompok dump tidak mencapai +50% dan ditutup turun minimal 50% (38 kasus). Nilai adalah median setiap fitur yang tersedia. Jumlah sampel tiap baris ada di matched_horizon.csv.

| Variabel | Pump +200% | Dump |
|---|---:|---:|
| Kedalaman (fraksi) | 0.328 | 0.244 |
| Usia dari kelulusan (menit) | 13.000 | 160.500 |
| Volume 5 menit (SOL) | 308.089 | 196.556 |
| Rasio volume 5 menit terhadap 5 menit sebelumnya | 0.838 | 1.180 |
| Netflow 5 menit (SOL) | -3.869 | -21.820 |
| RSI | 49.181 | 40.881 |
| Stoch RSI K | 30.070 | 31.587 |

Usia dan kelengkapan sangat berbeda antarkelompok. Gunakan perbedaan ini untuk merumuskan hipotesis baru pada data berikutnya. Sampel lengkap cenderung menonjolkan token yang terus aktif.

## Stoch RSI dan data putus

Pada holdout dengan waktu keluar 15 menit, K < 20 menghasilkan rata-rata -41.85% (49 observasi), dibanding -66.07% (97 observasi) untuk K ≥ 20. Data putus dihitung rugi pokok plus biaya. Jika hanya harga keluar yang teramati dipakai, hasil menjadi -8.31% dan -8.17%. Seleksi berdasarkan kelengkapan masa depan tidak dapat dipakai saat entry.

Market cap dan likuiditas USD tidak memiliki pasangan snapshot yang memenuhi syarat pada sampel indikator holdout. Nilai smart money mewakili belanja desil 9. Perubahan saldo, identitas pemilik, wash trading riil dan rug pull tidak dapat diverifikasi independen.

[Tabel hasil dan grafik](REPORT.md) · [Aturan dan cara reproduksi](../README.md)
