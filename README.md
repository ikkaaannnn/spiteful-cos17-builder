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
   - **Goodix GT9896 (`gt9896`)**: Mendaftarkan `power_supply` notifier tanpa syarat saat probe (mencegah race condition ketika `battery` psy belum siap saat boot), beralih ke `power_supply_is_system_supplied()` (+ fallback `POWER_SUPPLY_STATUS_CHARGING`/`FULL`), memeriksa status tulis I2C perintah `0x4160` (`0x06`/`0x07`) dengan retry, menyinkronkan ulang mode charger setelah `goodix_send_config()` & `goodix_ts_stage2_init()` pasca-boot agar tidak tertimpa saat reboot, serta memaksa sinkronisasi ulang saat layar menyala (`goodix_ts_resume`).
   - **FocalTech FT3658U (`k6_focaltech_3658u`)**: Menambahkan retry tulis register `FTS_REG_CHARGER_MODE_EN` (`0x8B`), sinkronisasi awal saat probe, dan reset state `charger_mode` sebelum `queue_work` di `fts_ts_resume` agar register `0x8B` selalu ditulis ulang setelah hardware reset.
   - **Filter Deadzone, Karantina Storm Multi-Slot & Auto-Recalibrate Reset (`gt9896` & `k6_focaltech_3658u`)**: Menambahkan filter deadzone micro-jitter (`≤ 6 px` di `gt9896`, `≤ 3 px` di `k6_focaltech_3658u`), penolakan klaster kolom vertikal (`≥ 3` kontak simultan dalam pita X `≤ 120 px` dengan Y `≥ 200 px`), gerbang stabilitas multi-frame + detektor storm 2,5 detik pada `goodix_ts_report_finger()` (menolak kedipan 1 frame, lonjakan mustahil, pembalikan arah pinball, serta menahan sentuhan baru hingga panel tenang ≥ 350 ms dan ≥ 3 frame stabil saat badai noise), serta memicu reset IC otomatis (`goodix_storm_reset_handler`, jeda minimal 45 detik) untuk kalibrasi ulang baseline kapasitif saat terjadi storm berkepanjangan.

6. **Profil Daily Use, Balanced Gaming & Efisiensi Baterai (`schedutil`, RCU, CPUIdle, GPU, Thermal DTS, Devfreq, Network, Charging)**
   - **Efisiensi Baterai & Deep Sleep**: Mengaktifkan `RCU_NOCB_CPU_DEFAULT_ALL` + `RCU_LAZY` (mematikan `RCU_BOOST`), `CPU_IDLE_GOV_MENU`, `HZ_250` (`TICK_USEC` = `4000` µs selaras `schedutil`), menonaktifkan `MMC_PERF_PROFILING`/`MMC_TEST`, serta menambahkan blokir wakelock Wi-Fi idle (`qcom_rx_wakelock`, `wlan_rx_wake`, `wlan_ctrl_wake`, `wlan_txfl_wake`) di `boeffla_wl_blocker.h`.
   - **Scheduler, Devfreq & Network**: Membuang margin ganda `1.25x` di `map_util_freq`, menyetel `schedutil` `rate_limit_us` ke `4000` µs, pembulatan OPP terdekat (`< 45%` ke OPP bawah untuk mencegah core terkunci di clock puncak), membatasi plafon `iowait_boost` ke `37.5%`, menyetel `DEVFREQ_BOOST` hemat daya (`24 ms` input / `200 ms` wake / `1355` MB/s DDR-LLCC), mengaktifkan `CONFIG_NET_SCH_FQ` untuk mendampingi `BBRPlus`, serta membatasi cpuset background (`CPUSET_BG` / `CPUSET_SYSTEM_BG`) ke core hemat daya `2-3`.
   - **GPU & Thermal Trip Points**: Menyetel `qcom,idle-timeout` Adreno 618 ke `48` ms, trip suhu CPU dan GPU ke `78°C`, skin (`gold`/`skin_gpu`/`silver`) ke `41°C`/`42°C`/`43°C`, serta `batt_trip0..2` ke `40°C`/`42°C`/`44°C` agar performa gaming tetap stabil tanpa overheat.
   - **Thermal Clamp & Kontrol Suhu Charging (`smb5-lib.c`, `step-chg-jeita.c`, `pd_policy_manager`)**:
     - Menyesuaikan batas level termal berbasis suhu baterai di `smb5-lib.c` agar fast charging berjalan penuh di bawah `39.5°C` dan mulai di-clamp bertahap hingga `44.5°C`.
     - Menyetel ambang batas panas charge pump 33W (`JEITA_WARM_THR` / `JEITA_BYPASS_WARM_THR`) ke `44.0°C` (aktif kembali di `42.0°C`, stok `48.0°C`) dan mempertahankan batas handoff `capacity > 90%` di `pd_policy_manager`.
     - Menambahkan pembatasan arus pengisian bertahap di tingkat kernel pada `step-chg-jeita.c` (`>= 41.0°C` maks `4.5 A`, `>= 42.5°C` maks `3.5 A`, `>= 44.0°C` maks `2.5 A`, `>= 45.5°C` maks `1.8 A`) agar pengisian 33W tidak melambat di suhu tropis normal.
   - **Proteksi Overcharge (`step-chg-jeita.c`, `OVERCHARGE_VOTER`)**:
     - Memutus pengisian daya otomatis (`CHG_DISABLE` + `CP_DISABLE`) saat mencapai `100%` atau tegangan `>= 4.46 V` dengan hysteresis `5%` (baru mengisi kembali saat turun ke `95%` dan `< 4.40 V`), sambil menjaga suplai daya sistem lewat USB.
     - Menurunkan float voltage ke `4.35 V` saat baterai panas (`>= 44.5°C`) serta membatasi plafon float voltage di `4.45 V`.
     - Mendukung batas kapasitas kustom (misalnya `80%`) lewat `/sys/module/step_chg_jeita/parameters/charge_limit` (rentang `50..100`, default `100`).
   - **Dukungan Smart Charging, Custom Charging Limit & Bypass Charging dengan Threshold ColorOS 17 (`smb5-lib.c`, `qpnp-smb5.c`, `step-chg-jeita.c`)**:
     - Menyediakan bridge sysfs `/sys/class/oplus_chg/battery/{mmi_charging_enable,stop_charging_enable,cool_down,bcc_current}` (dengan skala `cool_down` terkalibrasi: `<= 10` tanpa clamp, `11..20 -> 3.0 A`, `> 20 -> 2.0 A`) yang terhubung langsung ke votable `CHG_DISABLE`, `CP_DISABLE`, dan `FCC`.
     - Menyediakan kontrol **Bypass Charging dengan Threshold** di `/sys/class/oplus_chg/battery/{bypass_chg_enable,bypass_threshold,bypass_status}` (`0` = off, `1` = one-shot auto-off saat kabel dicabut seperti UI ColorOS, `2` = persisten; threshold `20..100%`, default `80%`, hysteresis `2%`) menggunakan `BYPASS_CHG_VOTER` agar suplai daya langsung ke sistem tanpa mengisi baterai begitu threshold tercapai.
     - Menyinkronkan `POWER_SUPPLY_PROP_BQ_INPUT_SUSPEND` dengan `chg_disable_votable` dan memicu `power_supply_changed(batt_psy)` pada toggle `CHARGING_ENABLED`, sehingga charge pump 33W LN8000 maupun SMB5 ikut berhenti mengisi saat fitur Smart Charging, Custom Charging Limit, atau Bypass Charging aktif.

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
4. Setelah selesai (~8–12 menit), download artifact **`Seijaku_v2.0_Hyoga_sweet_...zip`** dari halaman run GitHub Actions.

---

## Catatan Penting Saat Flashing & Migrasi Root

- **Backup `boot` terlebih dahulu** sebelum flashing (melalui OrangeFox/TWRP atau pastikan file `boot.img` cadangan aman).
- Flash file zip hasil build melalui custom recovery (OrangeFox/TWRP).
- **Migrasi Manager Root (SukiSU-Nova → BakaSU):**
  - Kernel Anda saat ini menggunakan **SukiSU-Nova** (`ksud 3.0.0`), sedangkan branch `staging-buildout` dari `tbyool` menggunakan **BakaSU** (`Baka-SU/BakaSU`).
  - Setelah boot dengan kernel baru, install manager **`BakaSU_v4.2.0-rc3_35285-arm64-v8a-release.apk`** (sudah ada di `d:\RedmiNote10Pro`) dan cek status root serta modul **`/data/adb/modules/nomount`**.
  - Jika terjadi kendala boot atau root tidak terdeteksi, restore kembali `boot.img` backup lewat recovery/fastboot.
