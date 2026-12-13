# TUYUL Quant Research Engine V1

[Baca kesimpulan dan analisis](results/INSIGHTS.md) · [Ranking dan grafik](results/REPORT.md) · [Jurnal holdout](results/journal.csv) · [Run terverifikasi](https://github.com/Risnook/tuyul-quant-research/actions/runs/49052677055)

Riset offline pullback meme coin Solana. Semua posisi, saldo, fee, dan hasil jual di sini merupakan simulasi. Tidak ada signer, API trading, pengiriman order, pemicu terjadwal atau perubahan pada collector lain.

## Cara menjalankan ulang

Di [Actions](https://github.com/Risnook/tuyul-quant-research/actions/workflows/research.yml) pilih **Run workflow**, branch main, lalu satu mode.

- **pilot** memeriksa metadata dan SHA-256, menguji kesetaraan 5.000 baris setelah ditulis ke Parquet, lalu mengekstrak seluruh tabel candle dan kelulusan bila tes berhasil.
- **audit** juga mengekstrak statistik token, indeks jam dan hari, menjalankan unit test, mengecek kualitas serta menulis Parquet bersih terpartisi tanggal UTC.
- **research** menambahkan pencarian parameter, validasi dan hasil di artefak tuyul. Masa simpan artefak satu hari. Salin hasil sebelum kedaluwarsa. Cache menyimpan tabel Parquet mentah per batch, sehingga run baru dapat melewatkan unduhan dan ekstraksi. Partisi bersih dibuat ulang di runner.

Batas satu job Linux adalah 18 menit. Kuota akun dipakai bersama repo lain. Setiap cache kosong memerlukan satu unduhan arsip, sehingga cold start langsung ke research dapat mengunduh dua kali. Periksa kuota sebelum pengulangan dalam jumlah besar.

Untuk reproduksi lokal gunakan Linux, Python 3.12, Docker, curl, dan ruang disk cukup. Mulai dari checkout bersih. Perintah berikut melakukan dua tahap ekstraksi. Verifikasi checksum tidak boleh dimatikan.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
mkdir -p out data
docker pull postgres:18-bookworm
chmod +x pg-read
PG_RESTORE=./pg-read python -u ingest.py
EXTRA=1 PG_RESTORE=./pg-read python -u ingest.py
cp data/*.json out/
python -m unittest -v
python -u research.py research
```

## Data dan batas cakupan

[Sumber MIT dari bryceweiner](https://huggingface.co/datasets/bryceweiner/fly-trader-seed/tree/90e6f020d2d16ba28d6e1aeb7ebdd889f43ebb07). File fly_trader_core.dump berukuran 2.293.529.251 byte. SHA-256 `f2e7f0f8d5b80c6d57e3a2053c5e2ee8e6be4106a959481e375d8154b4d43cfa`. pg_restore 18 hanya membaca TOC, skema dan blok COPY di dalam container tanpa jaringan. SQL sumber tidak dijalankan. Lima tabel yang dipakai ialah pump_minutes, corpus_tokens, token_stats (kolom terpilih), replay_hours dan mature_days. Hari dan jam di tabel indeks belum tentu mempunyai OHLC di arsip.

Kunci mint dan waktu UTC harus unik. Bar tidak sah, harga nonpositif, high/low terbalik, jumlah transaksi negatif, menit tidak bulat, dan kunci rangkap dikarantina dari analisis. Tidak mengisi candle kosong. Indikator dimulai ulang saat mint, pool atau kesinambungan menit berubah. Seluruh umur token diperiksa, tanpa syarat token masih hidup pada akhir sampel. Tidak ada jaminan bahwa semesta token penyedia bebas bias seleksi. Graduated_at dibulatkan ke atas ke menit UTC dan hanya dipakai sebagai proksi umur pascamigrasi. Market cap dan likuiditas USD berasal dari snapshot unik terakhir yang sudah ada di awal menit sinyal dengan usia maksimal 30 menit. Nilai kosong dibiarkan kosong.

## Formula screening

Keputusan dibuat sesudah close t. Untuk setiap mint dan strategi, ambil sinyal pertama lalu beri jeda 63 menit sejak sinyal itu, termasuk bila tidak ditemukan harga masuk. Aturan ini mencegah posisi tumpang tindih pada mint yang sama. Minimal 15 bar kontinu untuk semua model. Definisi lengkap ada di [signals.py](signals.py).

- **Dasar** memerlukan penurunan close dari high tertinggi 15 menit sebesar ≥15% dan volume 5 menit positif. Rebound memerlukan close di atas open dan close sebelumnya. Volume adalah jumlah SOL beli dan jual. Arus neto adalah selisih keduanya. Buy share memakai jumlah transaksi beli dibagi jumlah transaksi selama 15 menit.
- **Early Pullback** menambah rebound dan umur 14–59 menit pada dasar.
- **Adaptive Pullback** menambah rebound, penurunan ≥2 × ATR14/close, penyusutan volume 5 menit dibanding 5 menit sebelumnya dan arus 5 menit positif.
- **Smart Money Pullback** memakai dasar, netflow positif dan minimal 20% SOL pembelian 5 menit dari desil 9. [Definisi penyedia](https://github.com/bryceweiner/fly-trader/blob/distribution/fly_trader/train/flow.py) menempatkan desil 9 pada elemen ke-10 dan wallet tanpa skor pada elemen ke-11. Data agregat tidak membuktikan perubahan saldo wallet. Tidak ada tabel skor harian untuk mengaudit ulang tanggal pelatihan.
- **Volume Absorption** menambah arus negatif, buy share ≥60%, close ≥98% close tiga menit sebelumnya dan volume tidak menyusut.
- **Liquidity Sweep and Reclaim** menambah rebound dan low menembus minimum 10 menit sebelumnya lalu close kembali di atasnya.
- **Reversal Confirmation** menambah RSI sebelumnya di bawah 40, RSI naik dan close menembus high sebelumnya.
- **Breakout Retest** memerlukan koreksi ≥15% dua menit lalu, close berikutnya di atas high 10 menit sebelumnya, kemudian low menyentuh area sampai 3% di atas level breakout dan close tetap di atas level.
- **Pullback V2** berdiri sendiri. Periksa menit ke-15 sesudah kelulusan. Penurunan maksimum terurut ≥30%, close15 < close5 dan ≥20% open1, volume SOL 5 menit terakhir dalam [100,1000), buy share ≥70% dan arus 5 menit negatif. Puncak sebelumnya dibanding low kini, puncak berjalan juga dibanding close. Versi asli masuk open16 dan keluar close30. Hasil lama sudah memengaruhi pemilihan model ini.
- **Hybrid flow** menggabungkan dasar, rebound, buy share ≥55%, volume berkembang dan netflow positif. **Hybrid train** menggabungkan dasar dengan dua filter tunggal berperingkat tertinggi dari dua blok pertama. All pullbacks hanya memakai dasar.

RSI14 dan ATR14 memakai penghalusan Wilder dengan seed EMA dari observasi pertama. Stoch RSI memakai rentang 14 dan penghalusan K tiga bar. EMA 9/21 dan histogram MACD 12/26/9 dibandingkan dengan VWAP 15 menit yang diperkirakan dari volume SOL dan typical price. Durasi adalah jarak dari high pertama tertinggi dalam jendela. Jumlah pembelian mengukur aktivitas. Satu orang dapat memakai banyak wallet. Wash dan insider adalah label penyedia. Kolom buyers menjumlahkan hitungan per menit, tanpa deduplikasi lintas menit.

## Simulasi dan pemilihan model

Setiap periode dan model dimulai dari 200 USDC dengan nominal tetap 2, 4 atau 10 USDC. Ini setara 1%, 2% atau 5% modal awal. Tanpa leverage atau batas enam posisi. Biaya sudah dicadangkan. Jika dana tidak cukup, entri dilewatkan. Posisi ditutup lebih dahulu saat waktu pembukaan baru sama. Urutan seri mengikuti mint secara alfabetis. Harga SOL per token dianggap pada kurs SOL/USDC konstan.

Masuk pada open t+1 atau t+3 sesudah sinyal. Tanpa open kontinu, tidak ada posisi. Bila harga terputus sesudah masuk, pokok dan biaya dihapus pada menit pertama yang hilang. Ini skenario konservatif untuk gangguan data dan rug pull. Satu gap tidak membuktikan adanya rug pull. Uji time5/15/60 keluar di close terakhir tanpa SL. Bracket memakai TP +50% dan SL −10% maksimum 15 menit. Wide memakai TP +100% dan SL −25% maksimum 60 menit. Trail memakai penurunan 20% dari puncak yang sudah selesai maksimum 30 menit. Jika dua batas tersentuh bersamaan, SL menang. Open di bawah stop memakai harga open. TP dibatasi pada target. Satu harga OHLC belum membuktikan likuiditas.

Potongan dasar 5 poin persentase dari pokok per posisi mencakup asumsi gabungan fee dan slippage. Uji sensitivitas memakai 2, 5, 10 dan 15 poin serta skenario gagal jual 5% dan 10% berdasarkan hash mint dan menit masuk. Parameter ini asumsi penelitian. PF net = total laba dibagi nilai absolut total rugi. Ekspektasi memakai laba USDC per posisi. DD memakai ekuitas termasuk posisi terbuka pada close menit per menit. Risiko intramenit dapat lebih tinggi. ex1, ex3 dan ex5 mengeluarkan keuntungan terbaik dari jurnal yang sama tanpa mengalokasikan kembali kas.

Bagi menit pasar aktif secara kronologis dalam lima blok hampir sama panjang. Train memakai tiga blok, validasi blok keempat, holdout blok kelima. Harga historis yang sudah diketahui boleh menjadi warm-up. Label yang melintasi batas akhir periode disingkirkan berdasarkan lag dan horizon maksimum aturan tersebut. Walk-forward melatih pada blok 1–2 dan 1–3, lalu menilai blok berikutnya. Blok terakhir menilai pilihan yang dikunci lewat train dan validasi.

Bandingkan lag dan exit pada posisi 4 USDC. Skor = ex3 / (N × nominal) dikurangi 0,005 × DD dalam persen, 0,15 / akar jumlah mint, serta penalti 2 bila kurang dari 30 mint. Tanpa transaksi skor −1000. Pilih skor terburuk antara train dan validasi yang paling tinggi untuk tiap keluarga lalu urutkan menurut skor tersebut. Ukuran lain untuk sensitivitas. Pemilihan ini heuristik eksploratif. Banyak kombinasi, periode singkat dan penggunaan ulang data berarti hasil belum menjadi konfirmasi statistik.

## Membaca hasil

- REPORT.md, ranking.csv, journal.csv dan equity.csv memuat holdout model yang dikunci, satu model per keluarga. Ukuran transaksi antarstrategi tidak boleh dijumlahkan. benchmark.csv memakai V2 asli pada jendela penuh.
- grid.csv memuat train, validation dan dua fit walk-forward. design.csv memuat pemilihan filter untuk hybrid. lock.json mencatat batas waktu dalam menit Unix UTC dan konfigurasi pilihan. sensitivity.csv dan walk_forward.csv menguji kestabilan.
- events.csv dan outcomes.csv mengukur puncak teramati 15, 60 dan 240 menit dari open acuan. +200% berarti 3× harga awal, +1.000% berarti 11×. Kelompok target saling tumpang tindih. Failed berarti data lengkap, puncak <+50% dan close di bawah entry. Dump juga mensyaratkan close turun ≥50%. Jendela putus dicatat, target yang belum teramati tetap tidak diketahui.
- indicators.csv membandingkan rata-rata hasil 15 menit dengan dan tanpa tiap filter di antara observasi yang punya data, dalam poin persentase. Perbandingan ini bersifat marginal, dapat dipengaruhi faktor lain. File audit.json, nulls.csv, coverage.csv dan stats_by_day.csv menjelaskan cakupan.

## Syarat melanjutkan penelitian

Gunakan periode baru yang benar-benar belum disentuh dengan sinyal dan aturan terkunci. Rekam quote dua arah sesuai nominal, waktu respons, reserve, biaya jaringan, dampak harga dan kegagalan jual. Syarat minimum adalah 200 transaksi executable, PF net ≥1,5, ekspektasi positif, DD holdout ≤10%, hasil stabil lintas kondisi pasar dan paper trading minimal 30 hari. Mode live tidak tersedia.

## Diagnostik setelah aturan dikunci

[Kesimpulan V1](results/INSIGHTS.md) dan [grafik beserta ranking](results/REPORT.md) merangkum run yang diarsipkan. Untuk membuat ulang hanya analisis tambahan dari CSV, jalankan `python diagnostics.py out`. File uncertainty.csv memakai bootstrap blok satu jam relatif ke awal holdout, 5.000 replikasi dengan seed tetap. File by_prior_observation.csv membedakan mint yang terlihat sebelum holdout dari mint baru. File gap_sensitivity.csv memperlihatkan dampak asumsi rugi penuh saat quote hilang. File matched_horizon.csv membandingkan jendela 60 menit yang sama panjang tanpa mencocokkan umur atau likuiditas. Statistik ini deskriptif dan tidak mengubah model yang dipilih.
