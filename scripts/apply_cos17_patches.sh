#!/usr/bin/env bash
set -euo pipefail

# Apply ColorOS 17 Port (OP595DL1 / Android 17 / AOSP-LineageOS vendor) compatibility
# adjustments on top of `make O=out sweet_defconfig`, then run `olddefconfig` and
# verify all mandatory kernel options.

USE_PSI="${USE_PSI:-true}"
ZRAM_LZ4_DEFAULT="${ZRAM_LZ4_DEFAULT:-true}"
LOCALVERSION_TAG="${LOCALVERSION_TAG:--Seijaku-v2.0-Hyoga}"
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

# Preserve Stock/VantomKernel encryption & F2FS statfs support, keep uname -r free of '/',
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

echo " -> Enabling Droidspaces-OSS LXC/systemd/Docker container runtime options..."
scripts/config --file "${CFG}" \
  --enable SYSCTL \
  --enable SYSVIPC \
  --enable POSIX_MQUEUE \
  --enable NAMESPACES \
  --enable PID_NS \
  --enable UTS_NS \
  --enable IPC_NS \
  --enable NET_NS \
  --enable USER_NS \
  --enable SECCOMP \
  --enable SECCOMP_FILTER \
  --enable CGROUPS \
  --enable CGROUP_DEVICE \
  --enable CGROUP_SCHED \
  --enable FAIR_GROUP_SCHED \
  --enable CFS_BANDWIDTH \
  --enable CGROUP_FREEZER \
  --enable CGROUP_NET_PRIO \
  --enable CGROUP_PIDS \
  --enable CGROUP_CPUACCT \
  --enable MEMCG \
  --enable MEMCG_SWAP \
  --enable MEMCG_SWAP_ENABLED \
  --enable DEVTMPFS \
  --enable OVERLAY_FS \
  --enable BLK_DEV_LOOP \
  --enable EXT4_FS \
  --enable TMPFS_POSIX_ACL \
  --enable TMPFS_XATTR \
  --enable FUSE_FS \
  --enable TUN \
  --enable FW_LOADER \
  --enable FW_LOADER_USER_HELPER \
  --enable VETH \
  --enable BRIDGE \
  --enable BRIDGE_NETFILTER \
  --enable MACVLAN \
  --enable NETFILTER \
  --enable NETFILTER_ADVANCED \
  --enable NF_CONNTRACK \
  --enable IP_NF_IPTABLES \
  --enable IP_NF_FILTER \
  --enable NF_NAT \
  --enable NF_TABLES \
  --enable IP_NF_TARGET_MASQUERADE \
  --enable NF_NAT_MASQUERADE_IPV4 \
  --enable NETFILTER_XT_TARGET_TCPMSS \
  --enable NETFILTER_XT_MATCH_ADDRTYPE \
  --enable NF_CT_NETLINK \
  --enable NF_NAT_REDIRECT \
  --enable IP_ADVANCED_ROUTER \
  --enable IP_MULTIPLE_TABLES \
  --enable NF_CONNTRACK_IPV4 \
  --enable NF_NAT_IPV4 \
  --enable IP_NF_NAT \
  --enable IPV6 \
  --enable IPV6_MULTIPLE_TABLES \
  --enable IP6_NF_IPTABLES \
  --enable IP6_NF_FILTER \
  --enable IP6_NF_MANGLE \
  --enable IP6_NF_NAT \
  --enable IP6_NF_TARGET_MASQUERADE \
  --enable NF_CONNTRACK_IPV6 \
  --enable NF_NAT_IPV6 \
  --enable NF_NAT_MASQUERADE_IPV6 \
  --enable NETFILTER_XT_MATCH_COMMENT \
  --enable NETFILTER_XT_MATCH_STATE \
  --enable NETFILTER_XT_MATCH_CONNTRACK \
  --enable NETFILTER_XT_MATCH_MULTIPORT \
  --enable NETFILTER_XT_MATCH_HL \
  --enable IP_NF_TARGET_REJECT \
  --enable IP6_NF_TARGET_REJECT \
  --enable NETFILTER_XT_TARGET_LOG \
  --enable NETFILTER_XT_MATCH_RECENT \
  --enable NETFILTER_XT_MATCH_LIMIT \
  --enable NETFILTER_XT_MATCH_HASHLIMIT \
  --enable NETFILTER_XT_MATCH_OWNER \
  --enable NETFILTER_XT_MATCH_PKTTYPE \
  --enable NETFILTER_XT_MATCH_MARK \
  --enable NETFILTER_XT_TARGET_MARK \
  --enable IP_SET \
  --enable IP_SET_HASH_IP \
  --enable IP_SET_HASH_NET \
  --enable NETFILTER_XT_SET \
  --enable NETFILTER_NETLINK_QUEUE \
  --enable NETFILTER_NETLINK_LOG \
  --enable NETFILTER_XT_TARGET_NFLOG \
  --disable ANDROID_PARANOID_NETWORK

# Disable LOCALVERSION_AUTO/SHA if desired? Keep upstream behavior unless overridden,
# LOCALVERSION tag still identifies the COS17 build clearly.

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

# Android 17 framework / Binder / eBPF / ART / SELinux
assert_cfg "CONFIG_ANDROID_BINDER_IPC=y"
assert_cfg "CONFIG_ANDROID_BINDERFS=y"
assert_cfg "CONFIG_BPF_SYSCALL=y"
assert_cfg "CONFIG_CGROUP_BPF=y"
assert_cfg "CONFIG_USERFAULTFD=y"
assert_cfg "CONFIG_SECURITY_SELINUX=y"

# Root / SuSFS / NoMount on staging-buildout
if [[ "${KERNEL_BRANCH}" == "staging-buildout" ]]; then
  assert_cfg "CONFIG_KSU=y"
  assert_cfg "CONFIG_KSU_SUSFS=y"
  assert_cfg "CONFIG_NOMOUNT=y"
fi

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

# Droidspaces-OSS non-GKI container runtime requirements
assert_cfg "CONFIG_SYSVIPC=y"
assert_cfg "CONFIG_POSIX_MQUEUE=y"
assert_cfg "CONFIG_NAMESPACES=y"
assert_cfg "CONFIG_PID_NS=y"
assert_cfg "CONFIG_UTS_NS=y"
assert_cfg "CONFIG_IPC_NS=y"
assert_cfg "CONFIG_NET_NS=y"
assert_cfg "CONFIG_USER_NS=y"
assert_cfg "CONFIG_SECCOMP=y"
assert_cfg "CONFIG_SECCOMP_FILTER=y"
assert_cfg "CONFIG_CGROUPS=y"
assert_cfg "CONFIG_CGROUP_DEVICE=y"
assert_cfg "CONFIG_CGROUP_SCHED=y"
assert_cfg "CONFIG_FAIR_GROUP_SCHED=y"
assert_cfg "CONFIG_CFS_BANDWIDTH=y"
assert_cfg "CONFIG_CGROUP_FREEZER=y"
assert_cfg "CONFIG_CGROUP_NET_PRIO=y"
assert_cfg "CONFIG_CGROUP_PIDS=y"
assert_cfg "CONFIG_CGROUP_CPUACCT=y"
assert_cfg "CONFIG_MEMCG=y"
assert_cfg "CONFIG_MEMCG_SWAP=y"
assert_cfg "CONFIG_MEMCG_SWAP_ENABLED=y"
assert_cfg "CONFIG_DEVTMPFS=y"
assert_cfg "CONFIG_BLK_DEV_LOOP=y"
assert_cfg "CONFIG_EXT4_FS=y"
assert_cfg "CONFIG_TMPFS_POSIX_ACL=y"
assert_cfg "CONFIG_TMPFS_XATTR=y"
assert_cfg "CONFIG_FUSE_FS=y"
assert_cfg "CONFIG_TUN=y"
assert_cfg "CONFIG_VETH=y"
assert_cfg "CONFIG_BRIDGE=y"
assert_cfg "CONFIG_BRIDGE_NETFILTER=y"
assert_cfg "CONFIG_MACVLAN=y"
assert_cfg "CONFIG_NF_TABLES=y"
assert_cfg "CONFIG_NF_CT_NETLINK=y"
assert_cfg "CONFIG_NETFILTER_XT_MATCH_ADDRTYPE=y"
assert_cfg "CONFIG_IP_NF_TARGET_MASQUERADE=y"
assert_cfg "CONFIG_IP6_NF_NAT=y"
assert_cfg "CONFIG_IP6_NF_TARGET_MASQUERADE=y"
assert_cfg "CONFIG_IP_SET=y"
assert_cfg "CONFIG_IP_SET_HASH_IP=y"
assert_cfg "CONFIG_IP_SET_HASH_NET=y"
assert_cfg "CONFIG_NETFILTER_XT_SET=y"
assert_cfg "CONFIG_NETFILTER_XT_TARGET_LOG=y"
assert_cfg "CONFIG_NETFILTER_XT_MATCH_RECENT=y"

echo "==> All ColorOS 17 + Droidspaces-OSS config assertions passed!"
