#!/usr/bin/env bash
set -euo pipefail

# Apply ColorOS 17 Port (OP595DL1 / Android 17 / AOSP-LineageOS vendor) compatibility
# adjustments on top of `make O=out sweet_defconfig`, then run `olddefconfig` and
# verify all mandatory kernel options.

USE_PSI="${USE_PSI:-true}"
ZRAM_LZ4_DEFAULT="${ZRAM_LZ4_DEFAULT:-true}"
LOCALVERSION_TAG="${LOCALVERSION_TAG:--Nagomi}"
THINLTO="${THINLTO:-true}"
KERNEL_BRANCH="${KERNEL_BRANCH:-staging-buildout}"

CFG="out/.config"
if [[ ! -f "${CFG}" ]]; then
  echo "ERROR: ${CFG} not found. Run 'make O=out sweet_defconfig' first." >&2
  exit 1
fi

if [[ ! -x "scripts/config" ]]; then
  chmod +x scripts/config
fi

echo "==> Applying ColorOS 17 compatibility config adjustments..."

# Preserve encryption & F2FS statfs support, keep uname -r free of '/',
# enable tickless idle (NO_HZ_IDLE) for deep C2 rail-pc sleep, RCU NOCB offload,
# keep background foreground-services on Little cores (0-5) while top-app keeps 0-7,
# and enable minimal tracefs + gpu_mem_total tracing (heavy tracers disabled).
scripts/config --file "${CFG}" \
  --enable EXT4_ENCRYPTION \
  --enable F2FS_STAT_FS \
  --disable LOCALVERSION_SHA \
  --disable LOCALVERSION_AUTO \
  --set-str LOCALVERSION "${LOCALVERSION_TAG}" \
  --disable HZ_PERIODIC \
  --disable HZ_300 \
  --enable HZ_250 \
  --enable NO_HZ_IDLE \
  --disable CPU_IDLE_GOV_LADDER \
  --enable CPU_IDLE_GOV_MENU \
  --enable RCU_EXPERT \
  --enable RCU_NOCB_CPU \
  --enable RCU_NOCB_CPU_DEFAULT_ALL \
  --enable RCU_FAST_NO_HZ \
  --enable RCU_LAZY \
  --disable RCU_BOOST \
  --set-str CPUSET_FG "0-5" \
  --set-str CPUSET_FOREGROUND_WINDOW "0-5" \
  --set-str CPUSET_BG "2-3" \
  --set-str CPUSET_SYSTEM_BG "2-3" \
  --enable DEVFREQ_BOOST \
  --set-val DEVFREQ_INPUT_BOOST_DURATION_MS 24 \
  --set-val DEVFREQ_WAKE_BOOST_DURATION_MS 200 \
  --set-val DEVFREQ_CPU_LLCC_DDR_BW_BOOST_FREQ 1355 \
  --enable NET_SCH_FQ \
  --disable MMC_PERF_PROFILING \
  --disable MMC_TEST \
  --disable SCHED_AUTOGROUP \
  --enable MQ_IOSCHED_DEADLINE \
  --enable MQ_IOSCHED_KYBER \
  --enable WQ_POWER_EFFICIENT_DEFAULT \
  --disable SCHED_STACK_END_CHECK \
  --disable DEBUG_LIST \
  --disable BUG_ON_DATA_CORRUPTION \
  --enable SLUB_CPU_PARTIAL \
  --enable FTRACE \
  --enable ENABLE_DEFAULT_TRACERS \
  --enable TRACING \
  --enable EVENT_TRACING \
  --enable TRACE_GPU_MEM \
  --enable BPF_EVENTS \
  --disable STRIPPED_BPF_TRACE \
  --enable DISABLE_TRACE_PRINTK \
  --disable FUNCTION_TRACER \
  --disable FUNCTION_GRAPH_TRACER \
  --disable DYNAMIC_FTRACE \
  --disable IRQSOFF_TRACER \
  --disable PREEMPT_TRACER \
  --disable SCHED_TRACER \
  --disable HWLAT_TRACER \
  --disable FTRACE_SYSCALLS \
  --disable TRACER_SNAPSHOT \
  --disable STACK_TRACER \
  --disable BLK_DEV_IO_TRACE \
  --disable KPROBE_EVENTS \
  --disable UPROBE_EVENTS \
  --disable FTRACE_STARTUP_TEST

if [[ "${USE_PSI}" == "true" ]]; then
  echo " -> Enabling CONFIG_PSI and disabling CONFIG_ANDROID_SIMPLE_LMK (depends on !PSI)"
  scripts/config --file "${CFG}" \
    --disable ANDROID_SIMPLE_LMK \
    --enable PSI \
    --disable PSI_DEFAULT_DISABLED
else
  echo " -> Keeping CONFIG_ANDROID_SIMPLE_LMK (USE_PSI=false)"
fi

if [[ "${ZRAM_LZ4_DEFAULT}" == "true" ]]; then
  echo " -> Setting default ZRAM compressor to lz4 (keeping lz4/lz4kdr/zstd backends enabled)"
  scripts/config --file "${CFG}" \
    --enable ZRAM_BACKEND_LZ4 \
    --enable ZRAM_BACKEND_LZ4KDR \
    --enable ZRAM_BACKEND_ZSTD \
    --enable ZRAM_DEF_COMP_LZ4 \
    --disable ZRAM_DEF_COMP_LZ4KDR \
    --disable ZRAM_DEF_COMP_ZSTD \
    --set-str ZRAM_DEF_COMP "lz4"
fi

if [[ "${THINLTO}" == "false" ]]; then
  echo " -> Disabling Clang ThinLTO (mirrors local-build.patch)"
  scripts/config --file "${CFG}" \
    --disable LTO \
    --disable THINLTO \
    --disable LTO_CLANG \
    --enable LTO_NONE
fi

echo " -> Disabling KernelSU/FinaSU, SuSFS, and NoMount (non-root build)..."
scripts/config --file "${CFG}" \
  --disable KSU \
  --disable KSU_HOOK_TRACEPOINT \
  --disable KSU_HOOK_SUSFS_INLINE \
  --disable KSU_DYNAMIC_MANAGER \
  --disable KSU_SUSFS \
  --disable KSU_SUSFS_SUS_PATH \
  --disable KSU_SUSFS_SUS_MOUNT \
  --disable KSU_SUSFS_SUS_KSTAT \
  --disable KSU_SUSFS_SPOOF_UNAME \
  --disable KSU_SUSFS_ENABLE_LOG \
  --disable KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS \
  --disable KSU_SUSFS_SPOOF_CMDLINE_OR_BOOTCONFIG \
  --disable KSU_SUSFS_OPEN_REDIRECT \
  --disable KSU_SUSFS_SUS_MAP \
  --disable KSU_SUSFS_PRIORITY_UID_FILTER \
  --disable NOMOUNT

echo "==> Running make O=out olddefconfig..."
make O=out olddefconfig

echo "==> Verifying ColorOS 17 mandatory kernel config options..."

assert_cfg() {
  local expected="$1"
  if ! grep -Fxq "${expected}" "${CFG}"; then
    echo "ERROR: Required config line missing from ${CFG}: ${expected}" >&2
    local key="${expected%%=*}"
    key="${key#\# }"
    key="${key%% *}"
    grep -E "^(# )?${key}(=| )" "${CFG}" || echo "  (key ${key} absent)" >&2
    exit 1
  fi
}

assert_disabled() {
  local key="$1"
  if grep -Eq "^${key}=(y|m)$" "${CFG}"; then
    echo "ERROR: Config ${key} must be disabled in ${CFG}:" >&2
    grep -E "^${key}=" "${CFG}" >&2
    exit 1
  fi
}

# Filesystem & Storage (ColorOS 17 EROFS super partitions + F2FS userdata + FBE)
assert_cfg "CONFIG_EROFS_FS=y"
assert_cfg "CONFIG_EROFS_FS_ZIP=y"
assert_cfg "CONFIG_EROFS_FS_XATTR=y"
assert_cfg "CONFIG_EROFS_FS_SECURITY=y"
assert_cfg "CONFIG_F2FS_FS=y"
assert_cfg "CONFIG_F2FS_FS_ENCRYPTION=y"
assert_cfg "CONFIG_F2FS_FS_COMPRESSION=y"
assert_cfg "CONFIG_F2FS_FS_LZ4=y"
assert_cfg "CONFIG_BLK_INLINE_ENCRYPTION=y"
assert_cfg "CONFIG_FS_ENCRYPTION_INLINE_CRYPT=y"
assert_cfg "CONFIG_DM_DEFAULT_KEY=y"
assert_cfg "CONFIG_OVERLAY_FS=y"

# Android 17 framework / Binder / eBPF / Freezer / ART / SELinux
assert_cfg "CONFIG_ANDROID_BINDER_IPC=y"
assert_cfg "CONFIG_ANDROID_BINDERFS=y"
assert_cfg "CONFIG_BPF_SYSCALL=y"
assert_cfg "CONFIG_CGROUP_BPF=y"
assert_cfg "CONFIG_BPF_JIT=y"
assert_cfg "CONFIG_BPF_JIT_ALWAYS_ON=y"
assert_cfg "CONFIG_CGROUP_FREEZER=y"
assert_cfg "CONFIG_FREEZER=y"
assert_cfg "CONFIG_USERFAULTFD=y"
assert_cfg "CONFIG_SECURITY_SELINUX=y"
assert_cfg "CONFIG_ZRAM=y"

# Battery, fuel gauge, charge pump, DS28E16 auth, and USB PD stack matching current sweet ROM
assert_cfg "CONFIG_OF_BATTERYDATA=y"
assert_cfg "CONFIG_K6_CHARGE=y"
assert_cfg "CONFIG_QPNP_QG=y"
assert_cfg "CONFIG_QPNP_SMB5=y"
assert_cfg "CONFIG_BATT_VERIFY_BY_DS28E16=y"
assert_cfg "CONFIG_BQ2597X_CHARGE_PUMP=y"
assert_cfg "CONFIG_CHARGER_LN8000=y"
assert_cfg "CONFIG_USB_PD=y"
assert_cfg "CONFIG_USB_PD_POLICY=y"
assert_cfg "CONFIG_QPNP_USB_PDPHY=y"

# Non-root verification: ensure KernelSU/FinaSU, SuSFS, and NoMount are disabled
assert_disabled "CONFIG_KSU"
assert_disabled "CONFIG_KSU_HOOK_TRACEPOINT"
assert_disabled "CONFIG_KSU_HOOK_SUSFS_INLINE"
assert_disabled "CONFIG_KSU_DYNAMIC_MANAGER"
assert_disabled "CONFIG_KSU_SUSFS"
assert_disabled "CONFIG_KSU_SUSFS_PRIORITY_UID_FILTER"
assert_disabled "CONFIG_NOMOUNT"

# PSI / LMKD
if [[ "${USE_PSI}" == "true" ]]; then
  assert_cfg "CONFIG_PSI=y"
  assert_disabled "CONFIG_ANDROID_SIMPLE_LMK"
fi

# Keep uname -r clean without '/' from LOCALVERSION_SHA
assert_disabled "CONFIG_LOCALVERSION_SHA"
assert_disabled "CONFIG_LOCALVERSION_AUTO"

# Power saving & battery-drain fixes (tickless C2 menu idle, RCU NOCB+lazy, HZ_250, cpuset, balanced devfreq)
assert_cfg "CONFIG_NO_HZ_IDLE=y"
assert_cfg "CONFIG_NO_HZ_COMMON=y"
assert_disabled "CONFIG_HZ_PERIODIC"
assert_disabled "CONFIG_HZ_300"
assert_cfg "CONFIG_HZ_250=y"
assert_disabled "CONFIG_CPU_IDLE_GOV_LADDER"
assert_cfg "CONFIG_CPU_IDLE_GOV_MENU=y"
assert_cfg "CONFIG_RCU_NOCB_CPU=y"
assert_cfg "CONFIG_RCU_NOCB_CPU_DEFAULT_ALL=y"
assert_cfg "CONFIG_RCU_FAST_NO_HZ=y"
assert_cfg "CONFIG_RCU_LAZY=y"
assert_disabled "CONFIG_RCU_BOOST"
assert_cfg 'CONFIG_CPUSET_FG="0-5"'
assert_cfg 'CONFIG_CPUSET_FOREGROUND_WINDOW="0-5"'
assert_cfg 'CONFIG_CPUSET_BG="2-3"'
assert_cfg 'CONFIG_CPUSET_SYSTEM_BG="2-3"'
assert_cfg "CONFIG_DEVFREQ_BOOST=y"
assert_cfg "CONFIG_DEVFREQ_INPUT_BOOST_DURATION_MS=24"
assert_cfg "CONFIG_DEVFREQ_WAKE_BOOST_DURATION_MS=200"
assert_cfg "CONFIG_DEVFREQ_CPU_LLCC_DDR_BW_BOOST_FREQ=1355"
assert_cfg "CONFIG_NET_SCH_FQ=y"
assert_disabled "CONFIG_MMC_PERF_PROFILING"
assert_disabled "CONFIG_SCHED_AUTOGROUP"
assert_cfg "CONFIG_MQ_IOSCHED_DEADLINE=y"
assert_cfg "CONFIG_MQ_IOSCHED_KYBER=y"
assert_cfg "CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y"

# Active drain (v7): drop scheduler/list debug overhead, enable per-CPU SLUB partials
assert_disabled "CONFIG_SCHED_STACK_END_CHECK"
assert_cfg "CONFIG_SLUB_CPU_PARTIAL=y"

# TraceFS & gpu_mem_total tracepoint (prevents gpuservice 30s GpuMem::initialize stall -> PreCacheService SIGSEGV)
assert_cfg "CONFIG_FTRACE=y"
assert_cfg "CONFIG_ENABLE_DEFAULT_TRACERS=y"
assert_cfg "CONFIG_TRACING=y"
assert_cfg "CONFIG_EVENT_TRACING=y"
assert_cfg "CONFIG_TRACE_GPU_MEM=y"
assert_cfg "CONFIG_BPF_EVENTS=y"
assert_disabled "CONFIG_STRIPPED_BPF_TRACE"
assert_disabled "CONFIG_FUNCTION_TRACER"

# ZRAM default compressor
if [[ "${ZRAM_LZ4_DEFAULT}" == "true" ]]; then
  assert_cfg 'CONFIG_ZRAM_DEF_COMP="lz4"'
fi

echo "==> All ColorOS 17 config assertions passed!"
