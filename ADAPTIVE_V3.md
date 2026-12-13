# TUYUL • Adaptive Pullback V3

[Hasil dan formula](results_v3/V3.md) · [Jurnal kandidat](results_v3/v3_selected_journal.csv) · [Hasil tiap strategi](results_v3/adaptive_summary.csv) · [Sensitivitas](results_v3/adaptive_sensitivity.csv)

## Cara mengulang pengujian

1. Buka [Adaptive Pullback V3](https://github.com/Risnook/tuyul-quant-research/actions/workflows/adaptive-v3.yml) pada Actions.
2. Pilih **Run workflow** dan branch **research/pullback-adaptive-v3**. Job hanya berjalan di branch ini dan repo privat Risnook/tuyul-quant-research. Salinan workflow di main mendaftarkan tombol manual.
3. Unduh artefak adaptive-pullback-v3 dalam dua hari. Jalankan `python verify_v3.py direktori-hasil` sesudah mengekstraknya untuk mengecek hasil dari CSV.

Tidak ada jadwal, perdagangan atau akses wallet. Satu job Linux dibatasi 18 menit. Workflow memakai kembali dua cache V1 dengan revisi arsip yang sama. Jika salah satu cache sudah kedaluwarsa, runner dapat mengunduh ulang dump untuk tahapan itu. [README V1](README.md) mendokumentasikan lingkungan, SHA-256, ekstraksi dan format tabel. Untuk V3 pada lingkungan lokal yang sudah berisi data, gunakan tiga perintah berikut dari akar repo.

```bash
python -m unittest -v
python -u adaptive_pullback.py
python verify_v3.py out
```

## Apa yang berubah dari kode awal

Versi awal ada di [6f254ee](https://github.com/Risnook/tuyul-quant-research/blob/6f254ee8e36fe019aac4ed3491c4bda76e4e53f5/adaptive_pullback.py).

- Posisi berstatus unknown sudah dikeluarkan dari PnL realisasi di kode awal. Versi ini juga mengosongkan waktu dan harga jual di jurnal, menyimpan waktu akhir pengamatan, serta membedakan jeda atau akhir seri dari batas evaluasi. Modal unknown tetap terkunci. Sinyal tanpa open kontinu, tanpa kas, atau dengan posisi aktif dicatat terpisah.
- Batas evaluasi dihitung dari lima blok menit aktif secara kronologis. Tiga blok pertama untuk train, blok keempat untuk validation dan terakhir untuk holdout. Tiap evaluasi memulai portofolio sendiri. Mode full memakai semua menit tanpa memaksa posisi keluar saat periode berubah.
- Seluruh 11 aturan awal dipertahankan. Ada 6 varian tambahan, 24 konfigurasi exit termasuk 20 konfigurasi awal dan dua pilihan waktu masuk. Total 816 kombinasi. Filter umur dan exit berbasis waktu tidak digunakan. Dibutuhkan 15 candle berurutan untuk menghitung indikator. Sinyal dipicu ketika syarat pertama kali benar lalu entry di open menit berikutnya atau satu menit setelahnya. Seluruh lag harus berada pada rangkaian menit dan pool yang sama.
- Jumlah mint, penutupan, laba tanpa pemenang terbesar, risiko modal terkunci dan drawdown memengaruhi urutan. File adaptive_notes.json merekam pilihan sebelum evaluasi holdout. Setiap strategi yang ditampilkan di holdout memiliki satu konfigurasi tetap. Skenario biaya dan tambahan lag satu menit hanya mengukur sensitivitas.
- Waktu di jurnal dalam menit Unix UTC. Kolom last_obs adalah batas akhir eksklusif candle terakhir yang diamati. Kolom exit memakai batas akhir candle pemicu keluar. OHLC tidak menunjukkan detik eksekusi. Kolom marked_pnl mempertahankan nilai observasi terakhir dan dapat kedaluwarsa. Kolom pnl kosong pada unknown. Nilai free adalah kas setelah semua penutupan yang teramati dan pencadangan posisi unknown.
- Jurnal berisi seluruh keluarga untuk full dan holdout serta train dan validation untuk kandidat pertama. Jangan menjumlahkan tahap atau strategi berbeda. Snapshot arsip sudah digunakan V1 sehingga tidak dapat membuktikan kemampuan generalisasi pada periode baru.
