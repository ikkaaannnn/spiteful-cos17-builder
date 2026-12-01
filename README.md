# Spiteful Kernel Builder for ColorOS 17 Port (`sweet` / `OP595DL1`)

Repository ini menyiapkan build otomatis via **GitHub Actions (`ubuntu-latest`)** untuk meng-compile kernel [`tbyool/android_kernel_xiaomi_sm6150`](https://github.com/tbyool/android_kernel_xiaomi_sm6150) (default branch `staging-buildout`: **BakaSU + SuSFS v2.4.0 + NoMount**) agar kompatibel penuh dengan **ColorOS 17 Port** di Redmi Note 10 Pro (`sweet` / `OP595DL1`).

## Penyesuaian Kompatibilitas ColorOS 17 Port

1. **Menggunakan base AOSP (`staging-buildout`) bukan `MIUI-buildout`**
   - Port ColorOS 17 di device Anda memakai vendor AOSP/LineageOS (`Redmi/sweet_global/...`, display HAL `vendor.qti.hardware.display.allocator-service`, fingerprint `android.hardware.biometrics.fingerprint-service.xiaomi`), serta kernel `VantomKernel_COS17` yang berjalan saat ini juga berbasis AOSP.
   - Branch `staging-buildout` sudah membawa **EROFS + zip/xattr/security**, **F2FS compression/encryption/inlinecrypt**, **BinderFS**, **eBPF**, **BakaSU**, **SuSFS v2.4.0**, dan **NoMount**.

2. **Mengaktifkan `CONFIG_PSI=y` (dan menonaktifkan `CONFIG_ANDROID_SIMPLE_LMK`)**
   - Di kernel `tbyool`, `CONFIG_ANDROID_SIMPLE_LMK` memiliki dependency `depends on !PSI` sehingga `CONFIG_PSI` dimatikan.
   - Android 17 `lmkd` dan modul tuning performa di device Anda menggunakan `/proc/pressure/memory` (PSI). `scripts/apply_cos17_patches.sh` mengaktifkan `CONFIG_PSI=y` secara default (bisa diubah lewat input `use_psi` di workflow).

3. **Menyamakan `CONFIG_ZRAM_DEF_COMP="lz4"` + `EXT4_ENCRYPTION` + `F2FS_STAT_FS`**
   - Default ZRAM compressor diset ke `lz4` agar cocok dengan skrip inisialisasi ZRAM 4 GB di device, sementara backend `lz4kdr` dan `zstd` tetap tersedia.

4. **AnyKernel3 khusus ColorOS 17 (`anykernel/anykernel.sh`)**
   - Menambahkan `device.name3=OP595DL1` (karena ColorOS 17 melaporkan `ro.product.device=OP595DL1`).
   - Menyetel `supported.versions=14-17` (karena ColorOS 17 melaporkan Android `17`).
   - Memakai `split_boot;` + `flash_boot;` + `PATCH_VBMETA_FLAG=auto;` agar ramdisk & fstab ColorOS 17 tidak rusak/tertulis ulang.
   - Default `include_dtbo=false` (mempertahankan `dtbo` bawaan ROM ColorOS 17 untuk mencegah bootloop display/touch driver).

5. **Perbaikan Layar Jitter / Ghost Touch saat Charging (`gt9896` & `k6_focaltech_3658u`)**
   - **Goodix GT9896 (`gt9896`)**: Mendaftarkan `power_supply` notifier tanpa syarat saat probe (mencegah race condition ketika `battery` psy belum siap saat boot), beralih ke `power_supply_is_system_supplied()` (+ fallback `POWER_SUPPLY_STATUS_CHARGING`/`FULL`), memeriksa status tulis I2C perintah `0x4160` (`0x06`/`0x07`) dengan retry, serta memaksa sinkronisasi ulang mode charger saat layar menyala (`goodix_ts_resume`).
   - **FocalTech FT3658U (`k6_focaltech_3658u`)**: Menambahkan retry tulis register `FTS_REG_CHARGER_MODE_EN` (`0x8B`), sinkronisasi awal saat probe, dan reset state `charger_mode` sebelum `queue_work` di `fts_ts_resume` agar register `0x8B` selalu ditulis ulang setelah hardware reset.
   - **Filter Deadzone Micro-Jitter Aktif (≤ 3 px saat Charging)**: Meredam osilasi koordinat jari yang diam akibat ripple pengisi daya cepat pada kedua driver tanpa memengaruhi sentuhan saat tidak sedang charging.

---

## Cara Push ke GitHub & Menjalankan Build

1. Buat repository kosong baru di akun GitHub **`ikkaaannnn`** (misalnya bernama `spiteful-cos17-builder`) tanpa README/.gitignore.
2. Push folder ini dari PowerShell/Command Prompt:

```powershell
cd d:\RedmiNote10Pro\spiteful-cos17-builder
git remote add origin https://github.com/ikkaaannnn/spiteful-cos17-builder.git
git push -u origin main
```

3. Setelah `git push`, workflow **`Build Spiteful Kernel for ColorOS 17`** akan otomatis berjalan (atau buka tab **Actions** → **Build Spiteful Kernel for ColorOS 17** → **Run workflow** untuk memilih opsi seperti `toolchain`, `use_psi`, `include_dtbo`, atau `create_release`).
4. Setelah selesai (~8–12 menit), download artifact **`Seijaku_v1.0_Hyoga_sweet_...zip`** dari halaman run GitHub Actions.

---

## Catatan Penting Saat Flashing & Migrasi Root

- **Backup `boot` terlebih dahulu** sebelum flashing (melalui OrangeFox/TWRP atau pastikan file `boot.img` cadangan aman).
- Flash file zip hasil build melalui custom recovery (OrangeFox/TWRP).
- **Migrasi Manager Root (SukiSU-Nova → BakaSU):**
  - Kernel Anda saat ini menggunakan **SukiSU-Nova** (`ksud 3.0.0`), sedangkan branch `staging-buildout` dari `tbyool` menggunakan **BakaSU** (`Baka-SU/BakaSU`).
  - Setelah boot dengan kernel baru, install manager **`BakaSU_v4.2.0-rc3_35285-arm64-v8a-release.apk`** (sudah ada di `d:\RedmiNote10Pro`) dan cek status root serta modul **`/data/adb/modules/nomount`**.
  - Jika terjadi kendala boot atau root tidak terdeteksi, restore kembali `boot.img` backup lewat recovery/fastboot.
