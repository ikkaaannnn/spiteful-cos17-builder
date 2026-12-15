#!/usr/bin/env python3
"""Compatibility patches for integrating FinaSU (GKI 2.0) into tbyool SM6150 (Linux 4.14.357)."""

import pathlib
import sys


def _replace_once(text: str, old: str | tuple[str, ...], new: str, label: str) -> str:
    """Replace `old` with `new` exactly once, skipping if already applied."""
    if new in text:
        print(f"   - {label}: already patched; skipping")
        return text
    candidates = (old,) if isinstance(old, str) else old
    for cand in candidates:
        if text.count(cand) == 1:
            print(f"   - {label}: patched")
            return text.replace(cand, new, 1)
    total_found = sum(text.count(c) for c in candidates)
    print(
        f"ERROR: {label}: expected 1 occurrence of target, found {total_found}",
        file=sys.stderr,
    )
    sys.exit(1)


def _patch_file(path: pathlib.Path, replacements: list[tuple[str | tuple[str, ...], str, str]]) -> None:
    """Apply ordered (old, new, label) replacements to `path`."""
    if not path.is_file():
        print(f"ERROR: {path} not found", file=sys.stderr)
        sys.exit(1)
    text = path.read_text(encoding="utf-8")
    for old, new, label in replacements:
        text = _replace_once(text, old, new, label)
    path.write_text(text, encoding="utf-8")


def patch_exec_preinit() -> None:
    """Wire FinaSU preinit hooks into fs/exec.c for SUSFS inline builds."""
    exec_path = pathlib.Path("fs/exec.c")
    if not exec_path.is_file():
        print("-> fs/exec.c not present; skipping preinit hook patch")
        return

    print("-> Patching fs/exec.c for FinaSU preinit runner hooks...")
    _patch_file(
        exec_path,
        [
            (
                "extern int ksu_handle_post_execveat_sucompat(int *fd, struct filename **filename_ptr, void *argv,\n"
                "\t\t\tvoid *envp, int *flags, int *retval);\n"
                "#endif",
                "extern int ksu_handle_post_execveat_sucompat(int *fd, struct filename **filename_ptr, void *argv,\n"
                "\t\t\tvoid *envp, int *flags, int *retval);\n"
                "extern int ksu_setup_preinit_file(struct filename **filename_ptr, struct user_arg_ptr *argv_user);\n"
                "extern int ksu_preinit_handle_post_execveat(int *fd, struct filename **filename_ptr, void *argv_user,\n"
                "\t\t\tvoid *envp_user, int *flags, int *retval, int *preinit_fd);\n"
                "#endif",
                "fs/exec.c FinaSU preinit extern declarations",
            ),
            (
                "#ifdef CONFIG_KSU_SUSFS\n"
                "\tbool is_su_session = false;\n"
                "#endif // #ifdef CONFIG_KSU_SUSFS",
                "#ifdef CONFIG_KSU_SUSFS\n"
                "\tbool is_su_session = false;\n"
                "\tint preinit_fd = 0;\n"
                "#endif // #ifdef CONFIG_KSU_SUSFS",
                "fs/exec.c preinit_fd local state",
            ),
            (
                "orig_flow:\n"
                "#endif",
                "orig_flow:\n"
                "\tif (unlikely(current->pid == 1 && fd == AT_FDCWD && !(flags & AT_EMPTY_PATH) &&\n"
                "\t\t     !IS_ERR_OR_NULL(filename)))\n"
                "\t\tpreinit_fd = ksu_setup_preinit_file(&filename, &argv);\n"
                "retry_preinit:\n"
                "#endif",
                "fs/exec.c ksu_setup_preinit_file entry hook",
            ),
            (
                "\t/* execve succeeded */\n"
                "\tcurrent->fs->in_exec = 0;\n"
                "\tcurrent->in_execve = 0;\n"
                "\tmembarrier_execve(current);\n"
                "\tacct_update_integrals(current);\n"
                "\ttask_numa_free(current, false);\n"
                "\tfree_bprm(bprm);",
                "\t/* execve succeeded */\n"
                "\tcurrent->fs->in_exec = 0;\n"
                "\tcurrent->in_execve = 0;\n"
                "\tmembarrier_execve(current);\n"
                "\tacct_update_integrals(current);\n"
                "\ttask_numa_free(current, false);\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "\tif (unlikely(preinit_fd > 0))\n"
                "\t\t(void)ksu_preinit_handle_post_execveat(&fd, &filename, &argv, &envp, &flags, &retval, &preinit_fd);\n"
                "\tif (unlikely(is_su_session))\n"
                "\t\t(void)ksu_handle_post_execveat_sucompat(&fd, &filename, &argv, &envp, &flags, &retval);\n"
                "#endif\n"
                "\tfree_bprm(bprm);",
                "fs/exec.c preinit and sucompat post-execve hooks on execve success",
            ),
            (
                "out_unmark:\n"
                "\tcurrent->fs->in_exec = 0;\n"
                "\tcurrent->in_execve = 0;\n"
                "\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "\tif (unlikely(is_su_session))\n"
                "\t\t(void)ksu_handle_post_execveat_sucompat(&fd, &filename, &argv, &envp, &flags, &retval);\n"
                "#endif // #ifdef CONFIG_KSU_SUSFS",
                "out_unmark:\n"
                "\tcurrent->fs->in_exec = 0;\n"
                "\tcurrent->in_execve = 0;\n"
                "\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "\tif (unlikely(preinit_fd > 0) &&\n"
                "\t    ksu_preinit_handle_post_execveat(&fd, &filename, &argv, &envp, &flags, &retval, &preinit_fd)) {\n"
                "\t\tfile = NULL;\n"
                "\t\tfree_bprm(bprm);\n"
                "\t\tbprm = NULL;\n"
                "\t\tkfree(pathbuf);\n"
                "\t\tpathbuf = NULL;\n"
                "\t\tif (displaced) {\n"
                "\t\t\treset_files_struct(displaced);\n"
                "\t\t\tdisplaced = NULL;\n"
                "\t\t}\n"
                "\t\tgoto retry_preinit;\n"
                "\t}\n"
                "\tif (unlikely(is_su_session))\n"
                "\t\t(void)ksu_handle_post_execveat_sucompat(&fd, &filename, &argv, &envp, &flags, &retval);\n"
                "#endif // #ifdef CONFIG_KSU_SUSFS",
                "fs/exec.c preinit retry on runner failure",
            ),
            (
                "out_ret:\n"
                "\tif (filename)\n"
                "\t\tputname(filename);",
                "out_ret:\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "\tif (unlikely(preinit_fd > 0))\n"
                "\t\t(void)ksu_preinit_handle_post_execveat(&fd, &filename, &argv, &envp, &flags, &retval, &preinit_fd);\n"
                "#endif\n"
                "\tif (filename)\n"
                "\t\tputname(filename);",
                "fs/exec.c preinit filename cleanup on early exit",
            ),
        ],
    )


def _patch_kconfig_and_core(root: pathlib.Path) -> None:
    _patch_file(
        root / "Kconfig",
        [
            (
                "config KSU\n"
                "\ttristate \"KernelSU function support\"\n"
                "\tdepends on KPROBES && EXT4_FS",
                "config KSU\n"
                "\ttristate \"KernelSU function support\"\n"
                "\tdepends on EXT4_FS",
                "FinaSU Kconfig remove global KPROBES dep for inline mode",
            ),
            (
                "config KSU_HOOK_TRACEPOINT\n"
                "\tbool \"Tracepoint\"\n"
                "\tdepends on HAVE_SYSCALL_TRACEPOINTS",
                "config KSU_HOOK_TRACEPOINT\n"
                "\tbool \"Tracepoint\"\n"
                "\tdepends on HAVE_SYSCALL_TRACEPOINTS && KPROBES",
                "FinaSU Kconfig keep KPROBES dep on tracepoint backend",
            ),
        ],
    )

    _patch_file(
        root / "core/init.c",
        [
            (
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 13, 0)\n"
                "MODULE_IMPORT_NS(\"VFS_internal_I_am_really_a_filesystem_and_am_NOT_a_driver\");\n"
                "MODULE_IMPORT_NS(\"ANDROID_GKI_VFS_internal_I_am_really_a_filesystem_and_am_NOT_a_driver\");\n"
                "#else\n"
                "MODULE_IMPORT_NS(VFS_internal_I_am_really_a_filesystem_and_am_NOT_a_driver);\n"
                "#endif",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 13, 0)\n"
                "MODULE_IMPORT_NS(\"VFS_internal_I_am_really_a_filesystem_and_am_NOT_a_driver\");\n"
                "MODULE_IMPORT_NS(\"ANDROID_GKI_VFS_internal_I_am_really_a_filesystem_and_am_NOT_a_driver\");\n"
                "#elif LINUX_VERSION_CODE >= KERNEL_VERSION(5, 4, 0)\n"
                "MODULE_IMPORT_NS(VFS_internal_I_am_really_a_filesystem_and_am_NOT_a_driver);\n"
                "#endif",
                "FinaSU core/init.c MODULE_IMPORT_NS version guard",
            ),
        ],
    )

    _patch_file(
        root / "include/util.h",
        [
            (
                "#if defined(__aarch64__)\n"
                "#define KSU_SYS_PREFIX(name) __arm64_sys_##name\n"
                "#elif defined(__x86_64__)\n"
                "#define KSU_SYS_PREFIX(name) __x64_sys_##name\n"
                "#elif defined(__riscv)\n"
                "#define KSU_SYS_PREFIX(name) __riscv_sys_##name\n"
                "#else // wire up your arch here.\n"
                "static_assert(1 == 0, \"Unsupported architecture!\");\n"
                "#define KSU_SYS_PREFIX(name) sys_##name\n"
                "#endif\n"
                "\n"
                "/**\n"
                " * ksyscall: call syscalls from kernelspace\n"
                " * - tries to copy unistd's syscall()\n"
                " *\n"
                " * usage: ksyscall(close, fd);\n"
                " */\n"
                "#define __ksyscall(name, a, b, c, d, e, f)                                                                             \\\n"
                "    ({                                                                                                                 \\\n"
                "        extern long KSU_SYS_PREFIX(name)(const struct pt_regs *);                                                      \\\n"
                "        struct pt_regs __ksu_regs = { 0 };                                                                             \\\n"
                "        PT_REGS_SYSCALL_PARM1(&__ksu_regs) = (unsigned long)(a);                                                       \\\n"
                "        PT_REGS_PARM2(&__ksu_regs) = (unsigned long)(b);                                                               \\\n"
                "        PT_REGS_PARM3(&__ksu_regs) = (unsigned long)(c);                                                               \\\n"
                "        PT_REGS_SYSCALL_PARM4(&__ksu_regs) = (unsigned long)(d);                                                       \\\n"
                "        PT_REGS_PARM5(&__ksu_regs) = (unsigned long)(e);                                                               \\\n"
                "        PT_REGS_PARM6(&__ksu_regs) = (unsigned long)(f);                                                               \\\n"
                "        (long)KSU_SYS_PREFIX(name)(&__ksu_regs);                                                                       \\\n"
                "    })\n"
                "\n"
                "// https://elixir.bootlin.com/musl/v1.2.6/source/src/internal/syscall.h#L45\n"
                "#define ksyscall_0(name) __ksyscall(name, 0, 0, 0, 0, 0, 0)\n"
                "#define ksyscall_1(name, a) __ksyscall(name, a, 0, 0, 0, 0, 0)\n"
                "#define ksyscall_2(name, a, b) __ksyscall(name, a, b, 0, 0, 0, 0)\n"
                "#define ksyscall_3(name, a, b, c) __ksyscall(name, a, b, c, 0, 0, 0)\n"
                "#define ksyscall_4(name, a, b, c, d) __ksyscall(name, a, b, c, d, 0, 0)\n"
                "#define ksyscall_5(name, a, b, c, d, e) __ksyscall(name, a, b, c, d, e, 0)\n"
                "#define ksyscall_6(name, a, b, c, d, e, f) __ksyscall(name, a, b, c, d, e, f)",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 19, 0)\n"
                "#if defined(__aarch64__)\n"
                "#define KSU_SYS_PREFIX(name) __arm64_sys_##name\n"
                "#elif defined(__x86_64__)\n"
                "#define KSU_SYS_PREFIX(name) __x64_sys_##name\n"
                "#elif defined(__riscv)\n"
                "#define KSU_SYS_PREFIX(name) __riscv_sys_##name\n"
                "#else // wire up your arch here.\n"
                "static_assert(1 == 0, \"Unsupported architecture!\");\n"
                "#define KSU_SYS_PREFIX(name) sys_##name\n"
                "#endif\n"
                "\n"
                "/**\n"
                " * ksyscall: call syscalls from kernelspace\n"
                " * - tries to copy unistd's syscall()\n"
                " *\n"
                " * usage: ksyscall(close, fd);\n"
                " */\n"
                "#define __ksyscall(name, a, b, c, d, e, f)                                                                             \\\n"
                "    ({                                                                                                                 \\\n"
                "        extern long KSU_SYS_PREFIX(name)(const struct pt_regs *);                                                      \\\n"
                "        struct pt_regs __ksu_regs = { 0 };                                                                             \\\n"
                "        PT_REGS_SYSCALL_PARM1(&__ksu_regs) = (unsigned long)(a);                                                       \\\n"
                "        PT_REGS_PARM2(&__ksu_regs) = (unsigned long)(b);                                                               \\\n"
                "        PT_REGS_PARM3(&__ksu_regs) = (unsigned long)(c);                                                               \\\n"
                "        PT_REGS_SYSCALL_PARM4(&__ksu_regs) = (unsigned long)(d);                                                       \\\n"
                "        PT_REGS_PARM5(&__ksu_regs) = (unsigned long)(e);                                                               \\\n"
                "        PT_REGS_PARM6(&__ksu_regs) = (unsigned long)(f);                                                               \\\n"
                "        (long)KSU_SYS_PREFIX(name)(&__ksu_regs);                                                                       \\\n"
                "    })\n"
                "\n"
                "// https://elixir.bootlin.com/musl/v1.2.6/source/src/internal/syscall.h#L45\n"
                "#define ksyscall_0(name) __ksyscall(name, 0, 0, 0, 0, 0, 0)\n"
                "#define ksyscall_1(name, a) __ksyscall(name, a, 0, 0, 0, 0, 0)\n"
                "#define ksyscall_2(name, a, b) __ksyscall(name, a, b, 0, 0, 0, 0)\n"
                "#define ksyscall_3(name, a, b, c) __ksyscall(name, a, b, c, 0, 0, 0)\n"
                "#define ksyscall_4(name, a, b, c, d) __ksyscall(name, a, b, c, d, 0, 0)\n"
                "#define ksyscall_5(name, a, b, c, d, e) __ksyscall(name, a, b, c, d, e, 0)\n"
                "#define ksyscall_6(name, a, b, c, d, e, f) __ksyscall(name, a, b, c, d, e, f)\n"
                "#else\n"
                "#define KSU_SYS_PREFIX(name) sys_##name\n"
                "#define ksyscall_0(name) ({ extern typeof(KSU_SYS_PREFIX(name)) KSU_SYS_PREFIX(name); (long)KSU_SYS_PREFIX(name)(); })\n"
                "#define ksyscall_1(name, a) ({ extern typeof(KSU_SYS_PREFIX(name)) KSU_SYS_PREFIX(name); (long)KSU_SYS_PREFIX(name)(a); })\n"
                "#define ksyscall_2(name, a, b) ({ extern typeof(KSU_SYS_PREFIX(name)) KSU_SYS_PREFIX(name); (long)KSU_SYS_PREFIX(name)(a, b); })\n"
                "#define ksyscall_3(name, a, b, c) ({ extern typeof(KSU_SYS_PREFIX(name)) KSU_SYS_PREFIX(name); (long)KSU_SYS_PREFIX(name)(a, b, c); })\n"
                "#define ksyscall_4(name, a, b, c, d) ({ extern typeof(KSU_SYS_PREFIX(name)) KSU_SYS_PREFIX(name); (long)KSU_SYS_PREFIX(name)(a, b, c, d); })\n"
                "#define ksyscall_5(name, a, b, c, d, e) ({ extern typeof(KSU_SYS_PREFIX(name)) KSU_SYS_PREFIX(name); (long)KSU_SYS_PREFIX(name)(a, b, c, d, e); })\n"
                "#define ksyscall_6(name, a, b, c, d, e, f) ({ extern typeof(KSU_SYS_PREFIX(name)) KSU_SYS_PREFIX(name); (long)KSU_SYS_PREFIX(name)(a, b, c, d, e, f); })\n"
                "#endif",
                "FinaSU util.h direct C ksyscall on < 4.19",
            ),
        ],
    )


def _patch_hooks_and_headers(root: pathlib.Path) -> None:
    _patch_file(
        root / "hook/syscall_hook.h",
        [
            (
                "#include <asm/syscall.h>\n\n"
                "#if defined(__x86_64__)\n"
                "typedef sys_call_ptr_t syscall_fn_t;\n"
                "#elif defined(__riscv)\n"
                "typedef long (*syscall_fn_t)(const struct pt_regs *);\n"
                "#endif",
                "#include <linux/version.h>\n"
                "#include <asm/syscall.h>\n\n"
                "struct pt_regs;\n\n"
                "#if defined(__x86_64__)\n"
                "typedef sys_call_ptr_t syscall_fn_t;\n"
                "#elif defined(__riscv) || (defined(__aarch64__) && LINUX_VERSION_CODE < KERNEL_VERSION(4, 19, 0))\n"
                "typedef long (*syscall_fn_t)(const struct pt_regs *);\n"
                "#endif",
                "FinaSU hook/syscall_hook.h define syscall_fn_t on arm64 < 4.19",
            ),
        ],
    )

    _patch_file(
        root / "hook/arm64/patch_memory.c",
        [
            (
                "#include \"linux/uaccess.h\"",
                "#include <linux/version.h>\n"
                "#include \"linux/uaccess.h\"\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 8, 0)\n"
                "#include <asm/pgtable.h>\n"
                "#define copy_to_kernel_nofault(dst, src, size) probe_kernel_write((dst), (src), (size))\n"
                "#endif\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(4, 18, 0)\n"
                "#ifndef __pte_to_phys\n"
                "#define __pte_to_phys(pte) ((unsigned long)pte_pfn(pte) << PAGE_SHIFT)\n"
                "#endif\n"
                "#ifndef __pmd_to_phys\n"
                "#define __pmd_to_phys(pmd) ((unsigned long)pmd_pfn(pmd) << PAGE_SHIFT)\n"
                "#endif\n"
                "#ifndef __pud_to_phys\n"
                "#define __pud_to_phys(pud) ((unsigned long)pud_pfn(pud) << PAGE_SHIFT)\n"
                "#endif\n"
                "#endif",
                "FinaSU patch_memory.c copy_to_kernel_nofault & __*_to_phys < 4.18 compat",
            ),
            (
                "#if defined(pud_leaf)\n"
                "    if (pud_leaf(*pud)) {\n"
                "        return __pud_to_phys(*pud) + ((addr & ~PUD_MASK));\n"
                "    }\n"
                "#endif\n\n"
                "    pmd = pmd_offset(pud, addr);\n"
                "#if defined(pmd_leaf)\n"
                "    if (pmd_leaf(*pmd)) {\n"
                "        return __pmd_to_phys(*pmd) + ((addr & ~PMD_MASK));\n"
                "    }\n"
                "#endif",
                "#if defined(pud_leaf)\n"
                "    if (pud_leaf(*pud)) {\n"
                "        return __pud_to_phys(*pud) + ((addr & ~PUD_MASK));\n"
                "    }\n"
                "#elif defined(pud_sect) || LINUX_VERSION_CODE < KERNEL_VERSION(5, 6, 0)\n"
                "    if (pud_sect(*pud)) {\n"
                "        return __pud_to_phys(*pud) + ((addr & ~PUD_MASK));\n"
                "    }\n"
                "#endif\n\n"
                "    pmd = pmd_offset(pud, addr);\n"
                "#if defined(pmd_leaf)\n"
                "    if (pmd_leaf(*pmd)) {\n"
                "        return __pmd_to_phys(*pmd) + ((addr & ~PMD_MASK));\n"
                "    }\n"
                "#elif defined(pmd_sect) || LINUX_VERSION_CODE < KERNEL_VERSION(5, 6, 0)\n"
                "    if (pmd_sect(*pmd)) {\n"
                "        return __pmd_to_phys(*pmd) + ((addr & ~PMD_MASK));\n"
                "    }\n"
                "#endif",
                "FinaSU patch_memory.c handle pud_sect/pmd_sect < 5.6",
            ),
            (
                "#define ksu_flush_icache(start, end) __flush_icache_range(start, end)",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 19, 0)\n"
                "#define ksu_flush_icache(start, end) __flush_icache_range(start, end)\n"
                "#else\n"
                "#define ksu_flush_icache(start, end) flush_icache_range(start, end)\n"
                "#endif",
                "FinaSU patch_memory.c flush_icache_range on < 4.19",
            ),
        ],
    )

    _patch_file(
        root / "feature/sucompat.c",
        [
            (
                "#include <linux/pgtable.h>",
                "#include <linux/version.h>\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 8, 0)\n"
                "#include <linux/pgtable.h>\n"
                "#else\n"
                "#include <asm/pgtable.h>\n"
                "#endif",
                "FinaSU sucompat.c <linux/pgtable.h> < 5.8 fallback",
            ),
        ],
    )

    _patch_file(
        root / "sulog/event.c",
        [
            (
                "#include <linux/minmax.h>",
                "#include <linux/version.h>\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "#include <linux/minmax.h>\n"
                "#else\n"
                "#include <linux/kernel.h>\n"
                "#endif",
                "FinaSU sulog/event.c guard <linux/minmax.h>",
            ),
        ],
    )

    _patch_file(
        root / "preinit/runner/nolibc/sys/mount.h",
        [
            (
                "#include <linux/mount.h>",
                "#if __has_include(<linux/mount.h>)\n"
                "#include <linux/mount.h>\n"
                "#else\n"
                "#include <linux/fs.h>\n"
                "#endif",
                "FinaSU nolibc sys/mount.h 4.14 <linux/fs.h> fallback",
            ),
        ],
    )

    _patch_file(
        root / "hook/init_module_filter.c",
        [
            (
                "#include <linux/uaccess.h>",
                "#include <linux/uaccess.h>\n#include <linux/version.h>",
                "FinaSU init_module_filter.c include version.h",
            ),
            (
                "void __init ksu_init_module_filter_init(void)\n"
                "{\n"
                "    if (!filter_enabled())",
                "void __init ksu_init_module_filter_init(void)\n"
                "{\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(4, 19, 0)\n"
                "    if (filter_enabled())\n"
                "        pr_info(\"init_module_filter: skipped on kernel < 4.19 (no pt_regs syscall wrappers)\\n\");\n"
                "    return;\n"
                "#endif\n"
                "    if (!filter_enabled())",
                "FinaSU init_module_filter.c guard < 4.19 syscall table ABI",
            ),
        ],
    )

    _patch_file(
        root / "feature/netisolate.c",
        [
            (
                "int __init ksu_netisolate_init(void)\n"
                "{\n"
                "    mutex_lock(&ni_lifecycle_lock);",
                "int __init ksu_netisolate_init(void)\n"
                "{\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(4, 19, 0)\n"
                "    pr_info(\"netisolate: unavailable on kernel < 4.19 (no pt_regs syscall wrappers)\\n\");\n"
                "    return -EOPNOTSUPP;\n"
                "#endif\n"
                "    mutex_lock(&ni_lifecycle_lock);",
                "FinaSU netisolate.c guard < 4.19 syscall table ABI",
            ),
        ],
    )

    _patch_file(
        root / "feature/avc_spoof.c",
        [
            (
                "void __init ksu_avc_spoof_init(void)\n"
                "{\n"
                "    int ret = register_kprobe(&avc_spoof_probe);",
                "void __init ksu_avc_spoof_init(void)\n"
                "{\n"
                "    int ret;\n\n"
                "    if (!IS_ENABLED(CONFIG_KPROBES)) {\n"
                "        pr_info(\"avc_spoof: kprobes disabled, using SUSFS native AVC spoofing\\n\");\n"
                "        return;\n"
                "    }\n"
                "    ret = register_kprobe(&avc_spoof_probe);",
                "FinaSU avc_spoof.c skip gracefully without CONFIG_KPROBES",
            ),
        ],
    )


def _patch_fs_and_taskwork(root: pathlib.Path) -> None:
    _patch_file(
        root / "feature/kernel_umount.c",
        [
            (
                "#include <linux/printk.h>",
                "#include <linux/printk.h>\n"
                "#include <linux/ratelimit.h>",
                "FinaSU kernel_umount.c include <linux/ratelimit.h>",
            ),
        ],
    )

    _patch_file(
        root / "infra/su_mount_ns.c",
        [
            (
                "#include <uapi/linux/mount.h>",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 15, 0)\n"
                "#include <uapi/linux/mount.h>\n"
                "#endif",
                "FinaSU su_mount_ns.c guard <uapi/linux/mount.h>",
            ),
            (
                "extern int path_mount(const char *dev_name, struct path *path, const char *type_page, unsigned long flags,\n"
                "                      void *data_page);",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 9, 0)\n"
                "extern int path_mount(const char *dev_name, struct path *path, const char *type_page, unsigned long flags,\n"
                "                      void *data_page);\n"
                "#else\n"
                "#include <linux/uaccess.h>\n"
                "extern long do_mount(const char *dev_name, const char __user *dir_name, const char *type_page,\n"
                "                     unsigned long flags, void *data_page);\n"
                "static int ksu_path_mount_compat(const char *dev_name, struct path *path, const char *type_page,\n"
                "                                 unsigned long flags, void *data_page)\n"
                "{\n"
                "    char buf[384] = { 0 };\n"
                "    char *realpath = d_path(path, buf, sizeof(buf) - 1);\n"
                "    mm_segment_t old_fs;\n"
                "    long ret;\n\n"
                "    if (IS_ERR_OR_NULL(realpath) || realpath == buf)\n"
                "        return IS_ERR(realpath) ? PTR_ERR(realpath) : -ENOENT;\n"
                "    old_fs = get_fs();\n"
                "    set_fs(KERNEL_DS);\n"
                "    ret = do_mount(dev_name, (const char __user *)realpath, type_page, flags, data_page);\n"
                "    set_fs(old_fs);\n"
                "    return (int)ret;\n"
                "}\n"
                "#define path_mount ksu_path_mount_compat\n"
                "#endif",
                "FinaSU su_mount_ns.c path_mount < 5.9 compat via do_mount",
            ),
        ],
    )

    _patch_file(
        root / "infra/file_wrapper.c",
        [
            (
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 1, 0)\n"
                "static int ksu_wrapper_iopoll(struct kiocb *kiocb, struct io_comp_batch *icb, unsigned int v)\n"
                "{\n"
                "    struct ksu_file_wrapper *data = kiocb->ki_filp->private_data;\n"
                "    struct file *orig = data->orig;\n"
                "    kiocb->ki_filp = orig;\n"
                "    return orig->f_op->iopoll(kiocb, icb, v);\n"
                "}\n"
                "#else\n"
                "static int ksu_wrapper_iopoll(struct kiocb *kiocb, bool spin)\n"
                "{\n"
                "    struct ksu_file_wrapper *data = kiocb->ki_filp->private_data;\n"
                "    struct file *orig = data->orig;\n"
                "    kiocb->ki_filp = orig;\n"
                "    return orig->f_op->iopoll(kiocb, spin);\n"
                "}\n"
                "#endif",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 1, 0)\n"
                "static int ksu_wrapper_iopoll(struct kiocb *kiocb, struct io_comp_batch *icb, unsigned int v)\n"
                "{\n"
                "    struct ksu_file_wrapper *data = kiocb->ki_filp->private_data;\n"
                "    struct file *orig = data->orig;\n"
                "    kiocb->ki_filp = orig;\n"
                "    return orig->f_op->iopoll(kiocb, icb, v);\n"
                "}\n"
                "#elif LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "static int ksu_wrapper_iopoll(struct kiocb *kiocb, bool spin)\n"
                "{\n"
                "    struct ksu_file_wrapper *data = kiocb->ki_filp->private_data;\n"
                "    struct file *orig = data->orig;\n"
                "    kiocb->ki_filp = orig;\n"
                "    return orig->f_op->iopoll(kiocb, spin);\n"
                "}\n"
                "#endif",
                "FinaSU file_wrapper.c guard ksu_wrapper_iopoll < 5.1",
            ),
            (
                "    p->ops.iopoll = fp->f_op->iopoll ? ksu_wrapper_iopoll : NULL;",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "    p->ops.iopoll = fp->f_op->iopoll ? ksu_wrapper_iopoll : NULL;\n"
                "#endif",
                "FinaSU file_wrapper.c guard f_op->iopoll assignment < 5.1",
            ),
            (
                "static loff_t ksu_wrapper_remap_file_range(struct file *file_in, loff_t pos_in, struct file *file_out, loff_t pos_out,\n"
                "                                           loff_t len, unsigned int remap_flags)\n"
                "{\n"
                "    if (remap_flags & REMAP_FILE_DEDUP) {\n"
                "        struct ksu_file_wrapper *data = file_out->private_data;\n"
                "        struct file *orig = data->orig;\n"
                "        return orig->f_op->remap_file_range(file_in, pos_in, orig, pos_out, len, remap_flags);\n"
                "    } else {\n"
                "        struct ksu_file_wrapper *data = file_in->private_data;\n"
                "        struct file *orig = data->orig;\n"
                "        return orig->f_op->remap_file_range(orig, pos_in, file_out, pos_out, len, remap_flags);\n"
                "    }\n"
                "}",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 20, 0)\n"
                "static loff_t ksu_wrapper_remap_file_range(struct file *file_in, loff_t pos_in, struct file *file_out, loff_t pos_out,\n"
                "                                           loff_t len, unsigned int remap_flags)\n"
                "{\n"
                "    if (remap_flags & REMAP_FILE_DEDUP) {\n"
                "        struct ksu_file_wrapper *data = file_out->private_data;\n"
                "        struct file *orig = data->orig;\n"
                "        return orig->f_op->remap_file_range(file_in, pos_in, orig, pos_out, len, remap_flags);\n"
                "    } else {\n"
                "        struct ksu_file_wrapper *data = file_in->private_data;\n"
                "        struct file *orig = data->orig;\n"
                "        return orig->f_op->remap_file_range(orig, pos_in, file_out, pos_out, len, remap_flags);\n"
                "    }\n"
                "}\n"
                "#endif",
                "FinaSU file_wrapper.c guard remap_file_range < 4.20",
            ),
            (
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 12, 0)\n"
                "    p->ops.fop_flags = fp->f_op->fop_flags;\n"
                "#else\n"
                "    p->ops.mmap_supported_flags = fp->f_op->mmap_supported_flags;\n"
                "#endif",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 12, 0)\n"
                "    p->ops.fop_flags = fp->f_op->fop_flags;\n"
                "#elif LINUX_VERSION_CODE >= KERNEL_VERSION(4, 15, 0)\n"
                "    p->ops.mmap_supported_flags = fp->f_op->mmap_supported_flags;\n"
                "#endif",
                "FinaSU file_wrapper.c guard mmap_supported_flags < 4.15",
            ),
            (
                "    p->ops.remap_file_range = fp->f_op->remap_file_range ? ksu_wrapper_remap_file_range : NULL;",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 20, 0)\n"
                "    p->ops.remap_file_range = fp->f_op->remap_file_range ? ksu_wrapper_remap_file_range : NULL;\n"
                "#endif",
                "FinaSU file_wrapper.c guard f_op->remap_file_range assignment",
            ),
            (
                "static struct inode *ksu_anon_inode_make_secure_inode(const char *name, const struct inode *context_inode)\n"
                "{\n"
                "    struct inode *inode;\n"
                "    const struct qstr qname = QSTR_INIT(name, strlen(name));\n"
                "    int error;\n\n"
                "    if (unlikely(!anon_inode_mnt)) {\n"
                "        return ERR_PTR(-ENODEV);\n"
                "    }\n\n"
                "    inode = alloc_anon_inode(anon_inode_mnt->mnt_sb);\n"
                "    if (IS_ERR(inode))\n"
                "        return inode;\n"
                "    inode->i_flags &= ~S_PRIVATE;\n"
                "    error = security_inode_init_security_anon(inode, &qname, context_inode);\n"
                "    if (error) {\n"
                "        iput(inode);\n"
                "        return ERR_PTR(error);\n"
                "    }\n"
                "    return inode;\n"
                "}\n\n"
                "static struct file *ksu_anon_inode_create_getfile_compat(const char *name, const struct file_operations *fops,\n"
                "                                                         void *priv, int flags, const struct inode *context_inode)\n"
                "{\n"
                "    struct inode *inode;\n"
                "    struct file *file;\n\n"
                "    if (fops->owner && !try_module_get(fops->owner))\n"
                "        return ERR_PTR(-ENOENT);\n\n"
                "    inode = ksu_anon_inode_make_secure_inode(name, context_inode);\n"
                "    if (IS_ERR(inode)) {\n"
                "        file = ERR_CAST(inode);\n"
                "        goto err;\n"
                "    }\n\n"
                "    file = alloc_file_pseudo(inode, anon_inode_mnt, name, flags & (O_ACCMODE | O_NONBLOCK), fops);\n"
                "    if (IS_ERR(file))\n"
                "        goto err_iput;\n\n"
                "    file->f_mapping = inode->i_mapping;\n\n"
                "    file->private_data = priv;\n\n"
                "    return file;\n\n"
                "err_iput:\n"
                "    iput(inode);\n"
                "err:\n"
                "    module_put(fops->owner);\n"
                "    return file;\n"
                "}",
                "static struct inode *ksu_anon_inode_make_secure_inode(const char *name, const struct inode *context_inode)\n"
                "{\n"
                "    struct inode *inode;\n"
                "    const struct qstr qname __maybe_unused = QSTR_INIT(name, strlen(name));\n"
                "    int error __maybe_unused;\n\n"
                "    if (unlikely(!anon_inode_mnt)) {\n"
                "        return ERR_PTR(-ENODEV);\n"
                "    }\n\n"
                "    inode = alloc_anon_inode(anon_inode_mnt->mnt_sb);\n"
                "    if (IS_ERR(inode))\n"
                "        return inode;\n"
                "    inode->i_flags &= ~S_PRIVATE;\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 19, 0)\n"
                "    error = security_inode_init_security_anon(inode, &qname, context_inode);\n"
                "    if (error) {\n"
                "        iput(inode);\n"
                "        return ERR_PTR(error);\n"
                "    }\n"
                "#endif\n"
                "    return inode;\n"
                "}\n\n"
                "static struct file *ksu_anon_inode_create_getfile_compat(const char *name, const struct file_operations *fops,\n"
                "                                                         void *priv, int flags, const struct inode *context_inode)\n"
                "{\n"
                "    struct inode *inode;\n"
                "    struct file *file;\n\n"
                "    if (fops->owner && !try_module_get(fops->owner))\n"
                "        return ERR_PTR(-ENOENT);\n\n"
                "    inode = ksu_anon_inode_make_secure_inode(name, context_inode);\n"
                "    if (IS_ERR(inode)) {\n"
                "        file = ERR_CAST(inode);\n"
                "        goto err;\n"
                "    }\n\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 19, 0)\n"
                "    file = alloc_file_pseudo(inode, anon_inode_mnt, name, flags & (O_ACCMODE | O_NONBLOCK), fops);\n"
                "    if (IS_ERR(file))\n"
                "        goto err_iput;\n"
                "#else\n"
                "    {\n"
                "        struct qstr this = QSTR_INIT(name, strlen(name));\n"
                "        struct path path;\n\n"
                "        path.dentry = d_alloc_pseudo(anon_inode_mnt->mnt_sb, &this);\n"
                "        if (!path.dentry) {\n"
                "            file = ERR_PTR(-ENOMEM);\n"
                "            goto err_iput;\n"
                "        }\n"
                "        if (!mntget(anon_inode_mnt)) {\n"
                "            dput(path.dentry);\n"
                "            file = ERR_PTR(-EINVAL);\n"
                "            goto err_iput;\n"
                "        }\n"
                "        path.mnt = anon_inode_mnt;\n"
                "        d_instantiate(path.dentry, inode);\n"
                "        file = alloc_file(&path, OPEN_FMODE(flags), fops);\n"
                "        if (IS_ERR(file)) {\n"
                "            path_put(&path);\n"
                "            goto err;\n"
                "        }\n"
                "        file->f_flags = flags & (O_ACCMODE | O_NONBLOCK);\n"
                "    }\n"
                "#endif\n\n"
                "    file->f_mapping = inode->i_mapping;\n"
                "    file->private_data = priv;\n"
                "    return file;\n\n"
                "err_iput:\n"
                "    iput(inode);\n"
                "err:\n"
                "    module_put(fops->owner);\n"
                "    return file;\n"
                "}",
                "FinaSU file_wrapper.c alloc_file + d_alloc_pseudo < 4.19 compat",
            ),
        ],
    )

    _patch_file(
        root / "infra/seccomp_cache.c",
        [
            (
                "struct action_cache {",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 11, 0)\nstruct action_cache {",
                "FinaSU seccomp_cache.c guard < 5.11 (start)",
            ),
            (
                "#ifdef SECCOMP_ARCH_COMPAT\n"
                "    if (nr >= 0 && nr < SECCOMP_ARCH_COMPAT_NR) {\n"
                "        set_bit(nr, filter->cache.allow_compat);\n"
                "    }\n"
                "#endif\n"
                "}",
                "#ifdef SECCOMP_ARCH_COMPAT\n"
                "    if (nr >= 0 && nr < SECCOMP_ARCH_COMPAT_NR) {\n"
                "        set_bit(nr, filter->cache.allow_compat);\n"
                "    }\n"
                "#endif\n"
                "}\n"
                "#endif",
                "FinaSU seccomp_cache.c guard < 5.11 (provided by kernel/seccomp.c)",
            ),
        ],
    )

    _patch_file(
        root / "policy/app_profile.c",
        [
            (
                "#if NEED_BACKPORT_COMPAT\n"
                "static bool has_call_to_spin_lock = false;\n"
                "#endif",
                "#if NEED_BACKPORT_COMPAT\n"
                "static bool has_call_to_spin_lock = false;\n"
                "#endif\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 11, 0)\n"
                "static inline void ksu_seccomp_filter_release_compat(struct task_struct *tsk)\n"
                "{\n"
                "    put_seccomp_filter(tsk);\n"
                "}\n"
                "#define seccomp_filter_release ksu_seccomp_filter_release_compat\n"
                "#endif",
                "FinaSU app_profile.c use put_seccomp_filter on < 5.11",
            ),
        ],
    )

    _patch_file(
        root / "runtime/ksud_integration.c",
        [
            (
                "#include <linux/stat.h>",
                "#include <linux/stat.h>\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 8, 0)\n"
                "static long ksu_copy_from_user_nofault(void *dst, const void __user *src, size_t size)\n"
                "{\n"
                "    unsigned long n;\n"
                "    mm_segment_t old_fs = get_fs();\n\n"
                "    if (!access_ok(VERIFY_READ, src, size))\n"
                "        return -EFAULT;\n"
                "    set_fs(USER_DS);\n"
                "    pagefault_disable();\n"
                "    n = __copy_from_user_inatomic(dst, src, size);\n"
                "    pagefault_enable();\n"
                "    set_fs(old_fs);\n"
                "    return n ? -EFAULT : 0;\n"
                "}\n\n"
                "static long ksu_copy_to_user_nofault(void __user *dst, const void *src, size_t size)\n"
                "{\n"
                "    unsigned long n;\n"
                "    mm_segment_t old_fs = get_fs();\n\n"
                "    if (!access_ok(VERIFY_WRITE, dst, size))\n"
                "        return -EFAULT;\n"
                "    set_fs(USER_DS);\n"
                "    pagefault_disable();\n"
                "    n = __copy_to_user_inatomic(dst, src, size);\n"
                "    pagefault_enable();\n"
                "    set_fs(old_fs);\n"
                "    return n ? -EFAULT : 0;\n"
                "}\n"
                "#define copy_from_user_nofault ksu_copy_from_user_nofault\n"
                "#define copy_to_user_nofault ksu_copy_to_user_nofault\n"
                "#endif",
                "FinaSU ksud_integration.c copy_*_user_nofault < 5.8 compat",
            ),
        ],
    )

    _patch_file(
        root / "manager/pkg_observer.c",
        [
            (
                "#include <linux/version.h>",
                "#include <linux/version.h>\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 10, 0)\n"
                "#ifndef TWA_RESUME\n"
                "#define TWA_RESUME true\n"
                "#endif\n"
                "#endif",
                "FinaSU pkg_observer.c TWA_RESUME compat",
            ),
            (
                (
                    "static int ksu_handle_inode_event(struct fsnotify_mark *mark, u32 mask, struct inode *inode, struct inode *dir,\n"
                    "                                  const struct qstr *file_name, u32 cookie)\n"
                    "{\n"
                    "    if (!file_name)\n"
                    "        return 0;\n"
                    "    if (mask & FS_ISDIR)\n"
                    "        return 0;\n"
                    "    if (file_name->len == 13 && !memcmp(file_name->name, \"packages.list\", 13)) {\n"
                    "        pr_info(\"packages.list detected: %d\\n\", mask);\n"
                    "        ksu_defer_track_throne();\n"
                    "    }\n"
                    "    return 0;\n"
                    "}\n\n"
                    "static void ksu_free_mark(struct fsnotify_mark *mark)\n"
                    "{\n"
                    "    kfree(mark);\n"
                    "}\n\n"
                    "static const struct fsnotify_ops ksu_ops = {\n"
                    "    .handle_inode_event = ksu_handle_inode_event,\n"
                    "    .free_mark = ksu_free_mark,\n"
                    "};",
                    "static int ksu_handle_inode_event(struct fsnotify_mark *mark, u32 mask, struct inode *inode, struct inode *dir,\n"
                    "                                  const struct qstr *file_name, u32 cookie)\n"
                    "{\n"
                    "    if (!file_name)\n"
                    "        return 0;\n"
                    "    if (mask & FS_ISDIR)\n"
                    "        return 0;\n"
                    "    if (file_name->len == 13 && !memcmp(file_name->name, \"packages.list\", 13)) {\n"
                    "        pr_info(\"packages.list detected: %d\\n\", mask);\n"
                    "        ksu_defer_track_throne();\n"
                    "    }\n"
                    "    return 0;\n"
                    "}\n\n"
                    "static const struct fsnotify_ops ksu_ops = {\n"
                    "    .handle_inode_event = ksu_handle_inode_event,\n"
                    "};",
                ),
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 9, 0)\n"
                "static int ksu_handle_inode_event(struct fsnotify_mark *mark, u32 mask, struct inode *inode, struct inode *dir,\n"
                "                                  const struct qstr *file_name, u32 cookie)\n"
                "{\n"
                "    if (!file_name)\n"
                "        return 0;\n"
                "    if (mask & FS_ISDIR)\n"
                "        return 0;\n"
                "    if (file_name->len == 13 && !memcmp(file_name->name, \"packages.list\", 13)) {\n"
                "        pr_info(\"packages.list detected: %d\\n\", mask);\n"
                "        ksu_defer_track_throne();\n"
                "    }\n"
                "    return 0;\n"
                "}\n\n"
                "static void ksu_free_mark(struct fsnotify_mark *mark)\n"
                "{\n"
                "    kfree(mark);\n"
                "}\n\n"
                "static const struct fsnotify_ops ksu_ops = {\n"
                "    .handle_inode_event = ksu_handle_inode_event,\n"
                "    .free_mark = ksu_free_mark,\n"
                "};\n"
                "#else\n"
                "static int ksu_handle_event(struct fsnotify_group *group, struct inode *inode,\n"
                "                            struct fsnotify_mark *inode_mark, struct fsnotify_mark *vfsmount_mark,\n"
                "                            u32 mask, const void *data, int data_type, const unsigned char *file_name,\n"
                "                            u32 cookie, struct fsnotify_iter_info *iter_info)\n"
                "{\n"
                "    if (!file_name || (mask & FS_ISDIR))\n"
                "        return 0;\n"
                "    if (!strcmp((const char *)file_name, \"packages.list\")) {\n"
                "        pr_info(\"packages.list detected: %d\\n\", mask);\n"
                "        ksu_defer_track_throne();\n"
                "    }\n"
                "    return 0;\n"
                "}\n\n"
                "static void ksu_free_mark(struct fsnotify_mark *mark)\n"
                "{\n"
                "    kfree(mark);\n"
                "}\n\n"
                "static const struct fsnotify_ops ksu_ops = {\n"
                "    .handle_event = ksu_handle_event,\n"
                "    .free_mark = ksu_free_mark,\n"
                "};\n"
                "#endif",
                "FinaSU pkg_observer.c fsnotify_ops.handle_event < 5.9 compat",
            ),
            (
                "    if (fsnotify_add_inode_mark(m, inode, 0)) {",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 18, 0)\n"
                "    if (fsnotify_add_inode_mark(m, inode, 0)) {\n"
                "#else\n"
                "    if (fsnotify_add_mark(m, inode, NULL, 0)) {\n"
                "#endif",
                "FinaSU pkg_observer.c fsnotify_add_mark < 4.18 compat",
            ),
        ],
    )

    _patch_file(
        root / "policy/allowlist.c",
        [
            (
                "#include <linux/task_work.h>",
                "#include <linux/task_work.h>\n"
                "#include <linux/version.h>\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 10, 0)\n"
                "#ifndef TWA_RESUME\n"
                "#define TWA_RESUME true\n"
                "#endif\n"
                "#endif\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 4, 0)\n"
                "#ifndef fallthrough\n"
                "#define fallthrough __attribute__((__fallthrough__))\n"
                "#endif\n"
                "#endif",
                "FinaSU allowlist.c TWA_RESUME and fallthrough compat",
            ),
        ],
    )

    _patch_file(
        root / "manager/dynamic_manager.c",
        [
            (
                "#include <linux/task_work.h>",
                "#include <linux/task_work.h>\n"
                "#include <linux/version.h>\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 10, 0)\n"
                "#ifndef TWA_RESUME\n"
                "#define TWA_RESUME true\n"
                "#endif\n"
                "#endif",
                "FinaSU dynamic_manager.c TWA_RESUME compat",
            ),
        ],
    )

    _patch_file(
        root / "supercall/supercall.c",
        [
            (
                "#include <linux/task_work.h>",
                "#include <linux/task_work.h>\n"
                "#include <linux/version.h>\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 10, 0)\n"
                "#ifndef TWA_RESUME\n"
                "#define TWA_RESUME true\n"
                "#endif\n"
                "#endif",
                "FinaSU supercall.c TWA_RESUME compat",
            ),
        ],
    )


def _patch_selinux_legacy(root: pathlib.Path) -> None:
    _patch_file(
        root / "include/ksu.h",
        [
            (
                "#include <linux/workqueue.h>\n",
                "#include <linux/version.h>\n#include <linux/workqueue.h>\n",
                "FinaSU ksu.h include version.h",
            ),
            (
                "extern struct selinux_policy *backup_sepolicy;",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "extern struct selinux_policy *backup_sepolicy;\n"
                "#else\n"
                "extern struct policydb *backup_policydb;\n"
                "extern struct sidtab *backup_sidtab;\n"
                "#endif",
                "FinaSU ksu.h backup_policydb/backup_sidtab < 5.10 decls",
            ),
        ],
    )

    _patch_file(
        root / "selinux/sepolicy.h",
        [
            (
                "#include <linux/types.h>",
                "#include <linux/types.h>\n#include <linux/version.h>",
                "FinaSU sepolicy.h include version.h",
            ),
            (
                "struct selinux_policy *ksu_dup_sepolicy(struct selinux_policy *old_pol);\n\n"
                "void ksu_destroy_sepolicy(struct selinux_policy *orig);",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "struct selinux_policy *ksu_dup_sepolicy(struct selinux_policy *old_pol);\n\n"
                "void ksu_destroy_sepolicy(struct selinux_policy *orig);\n"
                "#else\n"
                "int ksu_dup_policydb(struct policydb *old_db, struct policydb *new_db);\n\n"
                "void ksu_destroy_policydb(struct policydb *db);\n"
                "#endif",
                "FinaSU sepolicy.h policydb dup/destroy < 5.10 decls",
            ),
        ],
    )

    _patch_file(
        root / "selinux/sepolicy.c",
        [
            (
                "#include <linux/version.h>",
                "#include <linux/version.h>\n"
                "#include <linux/mm.h>\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 1, 0)\n"
                "#include <linux/flex_array.h>\n"
                "#endif\n"
                "#include \"security.h\"",
                "FinaSU sepolicy.c include mm.h, flex_array.h, and security.h",
            ),
            (
                "    for (i = 0; i < db->te_avtab.nslot; i++) {\n"
                "        prev = NULL;\n"
                "        for (n = db->te_avtab.htable[i]; n; prev = n, n = n->next) {\n"
                "            if (n != node)\n"
                "                continue;\n\n"
                "            if (prev)\n"
                "                prev->next = n->next;\n"
                "            else\n"
                "                db->te_avtab.htable[i] = n->next;\n\n"
                "            if (db->te_avtab.nel > 0)\n"
                "                db->te_avtab.nel--;\n\n"
                "            if (n->key.specified & AVTAB_XPERMS)\n"
                "                // specified and driver are u8, perms.p holds 8 u32s\n"
                "                shrink_size += sizeof(n->datum.u.xperms->specified) + sizeof(n->datum.u.xperms->driver) +\n"
                "                               sizeof(n->datum.u.xperms->perms.p);\n"
                "            else\n"
                "                // data is u32\n"
                "                shrink_size += sizeof(n->datum.u.data);\n"
                "            n->next = NULL;\n"
                "            removed.htable[0] = n;\n"
                "            removed.nel = 1;\n"
                "            avtab_destroy(&removed);\n"
                "            if (db->len >= shrink_size)\n"
                "                db->len -= shrink_size;\n"
                "            return true;\n"
                "        }\n"
                "    }",
                "    for (i = 0; i < db->te_avtab.nslot; i++) {\n"
                "        prev = NULL;\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "        for (n = db->te_avtab.htable[i]; n; prev = n, n = n->next) {\n"
                "#else\n"
                "        for (n = flex_array_get_ptr(db->te_avtab.htable, i); n; prev = n, n = n->next) {\n"
                "#endif\n"
                "            if (n != node)\n"
                "                continue;\n\n"
                "            if (prev)\n"
                "                prev->next = n->next;\n"
                "            else\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "                db->te_avtab.htable[i] = n->next;\n"
                "#else\n"
                "                flex_array_put_ptr(db->te_avtab.htable, i, n->next, GFP_KERNEL | __GFP_ZERO);\n"
                "#endif\n\n"
                "            if (db->te_avtab.nel > 0)\n"
                "                db->te_avtab.nel--;\n\n"
                "            if (n->key.specified & AVTAB_XPERMS)\n"
                "                shrink_size += sizeof(n->datum.u.xperms->specified) + sizeof(n->datum.u.xperms->driver) +\n"
                "                               sizeof(n->datum.u.xperms->perms.p);\n"
                "            else\n"
                "                shrink_size += sizeof(n->datum.u.data);\n"
                "            n->next = NULL;\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "            removed.htable[0] = n;\n"
                "#else\n"
                "            flex_array_put_ptr(removed.htable, 0, n, GFP_KERNEL | __GFP_ZERO);\n"
                "#endif\n"
                "            removed.nel = 1;\n"
                "            avtab_destroy(&removed);\n"
                "            if (db->len >= shrink_size)\n"
                "                db->len -= shrink_size;\n"
                "            return true;\n"
                "        }\n"
                "    }",
                "FinaSU sepolicy.c avtab flex_array htable < 5.1",
            ),
            (
                "static bool add_filename_trans(struct policydb *db, const char *s, const char *t, const char *c, const char *d,\n"
                "                               const char *o)\n"
                "{\n"
                "    struct type_datum *src, *tgt, *def;\n"
                "    struct class_datum *cls;\n"
                "    struct filename_trans_key *new_key = NULL;\n"
                "    int rc;\n\n"
                "    src = symtab_search(&db->p_types, s);\n"
                "    if (src == NULL) {\n"
                "        pr_warn(\"source type %s does not exist\\n\", s);\n"
                "        return false;\n"
                "    }\n"
                "    tgt = symtab_search(&db->p_types, t);\n"
                "    if (tgt == NULL) {\n"
                "        pr_warn(\"target type %s does not exist\\n\", t);\n"
                "        return false;\n"
                "    }\n"
                "    cls = symtab_search(&db->p_classes, c);\n"
                "    if (cls == NULL) {\n"
                "        pr_warn(\"class %s does not exist\\n\", c);\n"
                "        return false;\n"
                "    }\n"
                "    def = symtab_search(&db->p_types, d);\n"
                "    if (def == NULL) {\n"
                "        pr_warn(\"default type %s does not exist\\n\", d);\n"
                "        return false;\n"
                "    }\n\n"
                "    struct filename_trans_key key;\n"
                "    key.ttype = tgt->value;\n"
                "    key.tclass = cls->value;\n"
                "    key.name = (char *)o;\n\n"
                "    struct filename_trans_datum *last = NULL;\n\n"
                "    struct filename_trans_datum *trans = policydb_filenametr_search(db, &key);\n"
                "    while (trans) {\n"
                "        if (ebitmap_get_bit(&trans->stypes, src->value - 1)) {\n"
                "            // Duplicate, overwrite existing data and return\n"
                "            trans->otype = def->value;\n"
                "            return true;\n"
                "        }\n"
                "        if (trans->otype == def->value)\n"
                "            break;\n"
                "        last = trans;\n"
                "        trans = trans->next;\n"
                "    }\n\n"
                "    if (trans == NULL) {\n"
                "        trans = (struct filename_trans_datum *)kcalloc(1, sizeof(*trans), GFP_KERNEL);\n"
                "        if (!trans) {\n"
                "            pr_err(\"add_filename_trans: alloc filename_trans_datum failed\\n\");\n"
                "            goto out;\n"
                "        }\n"
                "        new_key = (struct filename_trans_key *)kzalloc(sizeof(*new_key), GFP_KERNEL);\n"
                "        if (!new_key) {\n"
                "            pr_err(\"add_filename_trans: alloc filename_trans_key failed\\n\");\n"
                "            goto free_trans;\n"
                "        }\n"
                "        *new_key = key;\n"
                "        new_key->name = kstrdup(key.name, GFP_KERNEL);\n"
                "        if (!new_key->name) {\n"
                "            pr_err(\"add_filename_trans: kstrdup name failed\\n\");\n"
                "            goto free_key;\n"
                "        }\n"
                "        trans->next = last;\n"
                "        trans->otype = def->value;\n"
                "        rc = hashtab_insert(&db->filename_trans, new_key, trans, filenametr_key_params);\n"
                "        if (rc) {\n"
                "            pr_err(\"add_filename_trans: hashtab_insert failed: %d\\n\", rc);\n"
                "            goto free_name;\n"
                "        }\n"
                "    }\n\n"
                "    db->compat_filename_trans_count++;\n"
                "    return ebitmap_set_bit(&trans->stypes, src->value - 1, 1) == 0;\n\n"
                "free_name:\n"
                "    kfree(new_key->name);\n"
                "free_key:\n"
                "    kfree(new_key);\n"
                "free_trans:\n"
                "    kfree(trans);\n"
                "out:\n"
                "    return false;\n"
                "}",
                "static bool add_filename_trans(struct policydb *db, const char *s, const char *t, const char *c, const char *d,\n"
                "                               const char *o)\n"
                "{\n"
                "    struct type_datum *src, *tgt, *def;\n"
                "    struct class_datum *cls;\n"
                "    int rc;\n\n"
                "    src = symtab_search(&db->p_types, s);\n"
                "    if (src == NULL) {\n"
                "        pr_warn(\"source type %s does not exist\\n\", s);\n"
                "        return false;\n"
                "    }\n"
                "    tgt = symtab_search(&db->p_types, t);\n"
                "    if (tgt == NULL) {\n"
                "        pr_warn(\"target type %s does not exist\\n\", t);\n"
                "        return false;\n"
                "    }\n"
                "    cls = symtab_search(&db->p_classes, c);\n"
                "    if (cls == NULL) {\n"
                "        pr_warn(\"class %s does not exist\\n\", c);\n"
                "        return false;\n"
                "    }\n"
                "    def = symtab_search(&db->p_types, d);\n"
                "    if (def == NULL) {\n"
                "        pr_warn(\"default type %s does not exist\\n\", d);\n"
                "        return false;\n"
                "    }\n\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 7, 0)\n"
                "    {\n"
                "        struct filename_trans_key *new_key = NULL;\n"
                "        struct filename_trans_key key;\n"
                "        struct filename_trans_datum *last = NULL;\n"
                "        struct filename_trans_datum *trans;\n\n"
                "        key.ttype = tgt->value;\n"
                "        key.tclass = cls->value;\n"
                "        key.name = (char *)o;\n\n"
                "        trans = policydb_filenametr_search(db, &key);\n"
                "        while (trans) {\n"
                "            if (ebitmap_get_bit(&trans->stypes, src->value - 1)) {\n"
                "                trans->otype = def->value;\n"
                "                return true;\n"
                "            }\n"
                "            if (trans->otype == def->value)\n"
                "                break;\n"
                "            last = trans;\n"
                "            trans = trans->next;\n"
                "        }\n\n"
                "        if (trans == NULL) {\n"
                "            trans = (struct filename_trans_datum *)kcalloc(1, sizeof(*trans), GFP_KERNEL);\n"
                "            if (!trans)\n"
                "                return false;\n"
                "            new_key = (struct filename_trans_key *)kzalloc(sizeof(*new_key), GFP_KERNEL);\n"
                "            if (!new_key) {\n"
                "                kfree(trans);\n"
                "                return false;\n"
                "            }\n"
                "            *new_key = key;\n"
                "            new_key->name = kstrdup(key.name, GFP_KERNEL);\n"
                "            if (!new_key->name) {\n"
                "                kfree(new_key);\n"
                "                kfree(trans);\n"
                "                return false;\n"
                "            }\n"
                "            trans->next = last;\n"
                "            trans->otype = def->value;\n"
                "            rc = hashtab_insert(&db->filename_trans, new_key, trans, filenametr_key_params);\n"
                "            if (rc) {\n"
                "                kfree(new_key->name);\n"
                "                kfree(new_key);\n"
                "                kfree(trans);\n"
                "                return false;\n"
                "            }\n"
                "        }\n\n"
                "        db->compat_filename_trans_count++;\n"
                "        return ebitmap_set_bit(&trans->stypes, src->value - 1, 1) == 0;\n"
                "    }\n"
                "#else\n"
                "    {\n"
                "        struct filename_trans key = {\n"
                "            .stype = src->value,\n"
                "            .ttype = tgt->value,\n"
                "            .tclass = cls->value,\n"
                "            .name = (char *)o,\n"
                "        };\n"
                "        struct filename_trans_datum *trans = hashtab_search(db->filename_trans, &key);\n\n"
                "        if (trans) {\n"
                "            trans->otype = def->value;\n"
                "            return true;\n"
                "        }\n\n"
                "        trans = kzalloc(sizeof(*trans), GFP_KERNEL);\n"
                "        if (!trans)\n"
                "            return false;\n"
                "        struct filename_trans *new_key = kzalloc(sizeof(*new_key), GFP_KERNEL);\n"
                "        if (!new_key) {\n"
                "            kfree(trans);\n"
                "            return false;\n"
                "        }\n"
                "        *new_key = key;\n"
                "        new_key->name = kstrdup(key.name, GFP_KERNEL);\n"
                "        if (!new_key->name) {\n"
                "            kfree(new_key);\n"
                "            kfree(trans);\n"
                "            return false;\n"
                "        }\n"
                "        trans->otype = def->value;\n"
                "        rc = hashtab_insert(db->filename_trans, new_key, trans);\n"
                "        if (rc) {\n"
                "            kfree(new_key->name);\n"
                "            kfree(new_key);\n"
                "            kfree(trans);\n"
                "            return false;\n"
                "        }\n"
                "        db->len += sizeof(u32) * 5 + strlen(new_key->name);\n"
                "        return ebitmap_set_bit(&db->filename_trans_ttypes, tgt->value, 1) == 0;\n"
                "    }\n"
                "#endif\n"
                "}",
                "FinaSU sepolicy.c add_filename_trans < 5.7 compat",
            ),
            (
                "    struct ebitmap *new_type_attr_map_array =\n"
                "        ksu_kvrealloc(db->type_attr_map_array, value * sizeof(struct ebitmap), (value - 1) * sizeof(struct ebitmap));\n\n"
                "    if (!new_type_attr_map_array) {\n"
                "        pr_err(\"add_type: alloc type_attr_map_array failed\\n\");\n"
                "        return false;\n"
                "    }\n\n"
                "    struct type_datum **new_type_val_to_struct = ksu_kvrealloc(\n"
                "        db->type_val_to_struct, sizeof(*db->type_val_to_struct) * value, sizeof(*db->type_val_to_struct) * (value - 1));\n\n"
                "    if (!new_type_val_to_struct) {\n"
                "        pr_err(\"add_type: alloc type_val_to_struct failed\\n\");\n"
                "        return false;\n"
                "    }\n\n"
                "    char **new_val_to_name_types =\n"
                "        ksu_kvrealloc(db->sym_val_to_name[SYM_TYPES], sizeof(char *) * value, sizeof(char *) * (value - 1));\n"
                "    if (!new_val_to_name_types) {\n"
                "        pr_err(\"add_type: alloc val_to_name failed\\n\");\n"
                "        return false;\n"
                "    }\n\n"
                "    db->type_attr_map_array = new_type_attr_map_array;\n"
                "    ebitmap_init(&db->type_attr_map_array[value - 1]);\n"
                "    ebitmap_set_bit(&db->type_attr_map_array[value - 1], value - 1, 1);\n\n"
                "    db->type_val_to_struct = new_type_val_to_struct;\n"
                "    db->type_val_to_struct[value - 1] = type;\n\n"
                "    db->sym_val_to_name[SYM_TYPES] = new_val_to_name_types;\n"
                "    db->sym_val_to_name[SYM_TYPES][value - 1] = key;",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "    struct ebitmap *new_type_attr_map_array =\n"
                "        ksu_kvrealloc(db->type_attr_map_array, value * sizeof(struct ebitmap), (value - 1) * sizeof(struct ebitmap));\n\n"
                "    if (!new_type_attr_map_array) {\n"
                "        pr_err(\"add_type: alloc type_attr_map_array failed\\n\");\n"
                "        return false;\n"
                "    }\n\n"
                "    struct type_datum **new_type_val_to_struct = ksu_kvrealloc(\n"
                "        db->type_val_to_struct, sizeof(*db->type_val_to_struct) * value, sizeof(*db->type_val_to_struct) * (value - 1));\n\n"
                "    if (!new_type_val_to_struct) {\n"
                "        pr_err(\"add_type: alloc type_val_to_struct failed\\n\");\n"
                "        return false;\n"
                "    }\n\n"
                "    char **new_val_to_name_types =\n"
                "        ksu_kvrealloc(db->sym_val_to_name[SYM_TYPES], sizeof(char *) * value, sizeof(char *) * (value - 1));\n"
                "    if (!new_val_to_name_types) {\n"
                "        pr_err(\"add_type: alloc val_to_name failed\\n\");\n"
                "        return false;\n"
                "    }\n\n"
                "    db->type_attr_map_array = new_type_attr_map_array;\n"
                "    ebitmap_init(&db->type_attr_map_array[value - 1]);\n"
                "    ebitmap_set_bit(&db->type_attr_map_array[value - 1], value - 1, 1);\n\n"
                "    db->type_val_to_struct = new_type_val_to_struct;\n"
                "    db->type_val_to_struct[value - 1] = type;\n\n"
                "    db->sym_val_to_name[SYM_TYPES] = new_val_to_name_types;\n"
                "    db->sym_val_to_name[SYM_TYPES][value - 1] = key;\n"
                "#else\n"
                "    {\n"
                "        struct flex_array *new_type_attr_map_array =\n"
                "            flex_array_alloc(sizeof(struct ebitmap), db->p_types.nprim, GFP_KERNEL | __GFP_ZERO);\n"
                "        struct flex_array *new_type_val_to_struct =\n"
                "            flex_array_alloc(sizeof(struct type_datum *), db->p_types.nprim, GFP_KERNEL | __GFP_ZERO);\n"
                "        struct flex_array *new_val_to_name_types =\n"
                "            flex_array_alloc(sizeof(char *), db->symtab[SYM_TYPES].nprim, GFP_KERNEL | __GFP_ZERO);\n"
                "        struct flex_array *old_fa;\n"
                "        void *old_elem;\n"
                "        int j;\n\n"
                "        if (!new_type_attr_map_array || !new_type_val_to_struct || !new_val_to_name_types) {\n"
                "            if (new_type_attr_map_array)\n"
                "                flex_array_free(new_type_attr_map_array);\n"
                "            if (new_type_val_to_struct)\n"
                "                flex_array_free(new_type_val_to_struct);\n"
                "            if (new_val_to_name_types)\n"
                "                flex_array_free(new_val_to_name_types);\n"
                "            return false;\n"
                "        }\n"
                "        if (flex_array_prealloc(new_type_attr_map_array, 0, db->p_types.nprim, GFP_KERNEL | __GFP_ZERO) ||\n"
                "            flex_array_prealloc(new_type_val_to_struct, 0, db->p_types.nprim, GFP_KERNEL | __GFP_ZERO) ||\n"
                "            flex_array_prealloc(new_val_to_name_types, 0, db->symtab[SYM_TYPES].nprim, GFP_KERNEL | __GFP_ZERO)) {\n"
                "            flex_array_free(new_type_attr_map_array);\n"
                "            flex_array_free(new_type_val_to_struct);\n"
                "            flex_array_free(new_val_to_name_types);\n"
                "            return false;\n"
                "        }\n"
                "        for (j = 0; j < db->type_attr_map_array->total_nr_elements; j++) {\n"
                "            old_elem = flex_array_get(db->type_attr_map_array, j);\n"
                "            if (old_elem)\n"
                "                flex_array_put(new_type_attr_map_array, j, old_elem, GFP_KERNEL | __GFP_ZERO);\n"
                "        }\n"
                "        for (j = 0; j < db->type_val_to_struct_array->total_nr_elements; j++) {\n"
                "            old_elem = flex_array_get_ptr(db->type_val_to_struct_array, j);\n"
                "            if (old_elem)\n"
                "                flex_array_put_ptr(new_type_val_to_struct, j, old_elem, GFP_KERNEL | __GFP_ZERO);\n"
                "        }\n"
                "        for (j = 0; j < db->symtab[SYM_TYPES].nprim; j++) {\n"
                "            old_elem = flex_array_get_ptr(db->sym_val_to_name[SYM_TYPES], j);\n"
                "            if (old_elem)\n"
                "                flex_array_put_ptr(new_val_to_name_types, j, old_elem, GFP_KERNEL | __GFP_ZERO);\n"
                "        }\n"
                "        old_fa = db->type_attr_map_array;\n"
                "        db->type_attr_map_array = new_type_attr_map_array;\n"
                "        if (old_fa)\n"
                "            flex_array_free(old_fa);\n"
                "        ebitmap_init(flex_array_get(db->type_attr_map_array, value - 1));\n"
                "        ebitmap_set_bit(flex_array_get(db->type_attr_map_array, value - 1), value - 1, 1);\n\n"
                "        old_fa = db->type_val_to_struct_array;\n"
                "        db->type_val_to_struct_array = new_type_val_to_struct;\n"
                "        if (old_fa)\n"
                "            flex_array_free(old_fa);\n"
                "        flex_array_put_ptr(db->type_val_to_struct_array, value - 1, type, GFP_KERNEL | __GFP_ZERO);\n\n"
                "        old_fa = db->sym_val_to_name[SYM_TYPES];\n"
                "        db->sym_val_to_name[SYM_TYPES] = new_val_to_name_types;\n"
                "        if (old_fa)\n"
                "            flex_array_free(old_fa);\n"
                "        flex_array_put_ptr(db->sym_val_to_name[SYM_TYPES], value - 1, key, GFP_KERNEL | __GFP_ZERO);\n"
                "    }\n"
                "#endif",
                "FinaSU sepolicy.c add_type flex_array < 5.1",
            ),
            (
                "static void add_typeattribute_raw(struct policydb *db, struct type_datum *type, struct type_datum *attr)\n"
                "{\n"
                "    struct ebitmap *sattr = &db->type_attr_map_array[type->value - 1];",
                "static void add_typeattribute_raw(struct policydb *db, struct type_datum *type, struct type_datum *attr)\n"
                "{\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "    struct ebitmap *sattr = &db->type_attr_map_array[type->value - 1];\n"
                "#else\n"
                "    struct ebitmap *sattr = flex_array_get(db->type_attr_map_array, type->value - 1);\n"
                "#endif",
                "FinaSU sepolicy.c add_typeattribute_raw flex_array < 5.1",
            ),
            (
                "// ======== sepolicy ========\n\n"
                "void ksu_destroy_sepolicy(struct selinux_policy *pol)\n"
                "{\n"
                "    policydb_destroy(&pol->policydb);\n"
                "    kfree(pol);\n"
                "}\n\n"
                "struct selinux_policy *ksu_dup_sepolicy(struct selinux_policy *old_pol)",
                "// ======== sepolicy ========\n\n"
                "void ksu_destroy_policydb(struct policydb *db)\n"
                "{\n"
                "    policydb_destroy(db);\n"
                "}\n\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 10, 0)\n"
                "int ksu_dup_policydb(struct policydb *old_db, struct policydb *new_db)\n"
                "{\n"
                "    struct policy_file fp = { 0 };\n"
                "    void *data;\n"
                "    size_t len;\n"
                "    int ret;\n"
                "    static const size_t kConfigOff = 20;\n\n"
                "    read_lock(&selinux_state.ss->policy_rwlock);\n"
                "    len = old_db->len + (size_t)old_db->p_types.nprim * (sizeof(u32) + sizeof(u64));\n"
                "    read_unlock(&selinux_state.ss->policy_rwlock);\n\n"
                "    data = vmalloc(len);\n"
                "    if (!data)\n"
                "        return -ENOMEM;\n\n"
                "    fp.data = data;\n"
                "    fp.len = len;\n\n"
                "    read_lock(&selinux_state.ss->policy_rwlock);\n"
                "    ret = policydb_write(old_db, &fp);\n"
                "    len -= fp.len;\n"
                "    read_unlock(&selinux_state.ss->policy_rwlock);\n"
                "    if (ret) {\n"
                "        pr_err(\"sepolicy: policydb_write: %d\\n\", ret);\n"
                "        goto out_free_data;\n"
                "    }\n\n"
                "    if (len >= kConfigOff + sizeof(u32)) {\n"
                "        u32 *config_ptr = (u32 *)((unsigned long)data + kConfigOff);\n"
                "        if (old_db->android_netlink_route)\n"
                "            *config_ptr |= POLICYDB_CONFIG_ANDROID_NETLINK_ROUTE;\n"
                "        if (old_db->android_netlink_getneigh)\n"
                "            *config_ptr |= POLICYDB_CONFIG_ANDROID_NETLINK_GETNEIGH;\n"
                "    }\n\n"
                "    fp.data = data;\n"
                "    fp.len = len;\n"
                "    ret = policydb_read(new_db, &fp);\n"
                "    if (ret) {\n"
                "        pr_err(\"sepolicy: policydb_read: %d\\n\", ret);\n"
                "        goto out_free_data;\n"
                "    }\n"
                "    new_db->len = len;\n"
                "    vfree(data);\n"
                "    return (int)len;\n\n"
                "out_free_data:\n"
                "    vfree(data);\n"
                "    return ret;\n"
                "}\n"
                "#else\n"
                "void ksu_destroy_sepolicy(struct selinux_policy *pol)\n"
                "{\n"
                "    ksu_destroy_policydb(&pol->policydb);\n"
                "    kfree(pol);\n"
                "}\n\n"
                "struct selinux_policy *ksu_dup_sepolicy(struct selinux_policy *old_pol)",
                "FinaSU sepolicy.c ksu_dup_policydb / ksu_destroy_policydb < 5.10 (start)",
            ),
            (
                "out_free_data:\n"
                "    kvfree(data);\n\n"
                "    return ERR_PTR(ret);\n"
                "}",
                "out_free_data:\n"
                "    kvfree(data);\n\n"
                "    return ERR_PTR(ret);\n"
                "}\n"
                "#endif",
                "FinaSU sepolicy.c ksu_dup_sepolicy < 5.10 guard end",
            ),
        ],
    )

    _patch_file(
        root / "selinux/rules.c",
        [
            (
                "struct selinux_policy *backup_sepolicy;\n\n"
                "#define SELINUX_POLICY_INSTEAD_SELINUX_SS",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "struct selinux_policy *backup_sepolicy;\n"
                "#else\n"
                "#include <linux/fs.h>\n"
                "#include <linux/mm.h>\n"
                "#include <linux/mount.h>\n"
                "#include <linux/mutex.h>\n"
                "#include <linux/rwlock.h>\n"
                "struct policydb *backup_policydb;\n"
                "struct sidtab *backup_sidtab;\n"
                "struct selinux_fs_info {\n"
                "    struct dentry *bool_dir;\n"
                "    unsigned int bool_num;\n"
                "    char **bool_pending_names;\n"
                "    unsigned int *bool_pending_values;\n"
                "    struct dentry *class_dir;\n"
                "    unsigned long last_class_ino;\n"
                "    bool policy_opened;\n"
                "    struct dentry *policycap_dir;\n"
                "    struct mutex mutex;\n"
                "    unsigned long last_ino;\n"
                "    struct selinux_state *state;\n"
                "    struct super_block *sb;\n"
                "};\n"
                "#endif\n\n"
                "#define SELINUX_POLICY_INSTEAD_SELINUX_SS",
                "FinaSU rules.c legacy selinux_fs_info and backup pointers",
            ),
            (
                "void apply_kernelsu_rules()\n"
                "{\n"
                "    struct selinux_policy *pol, *old_pol;\n"
                "    struct policydb *db;\n\n"
                "    if (!getenforce()) {\n"
                "        pr_info(\"SELinux permissive or disabled, apply rules!\\n\");\n"
                "    }\n\n"
                "    mutex_lock(&selinux_state.policy_mutex);\n\n"
                "    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));\n"
                "    backup_sepolicy = ksu_dup_sepolicy(old_pol);\n"
                "    if (IS_ERR(backup_sepolicy)) {\n"
                "        pr_err(\"failed to create backup sepolicy: %ld\\n\", PTR_ERR(backup_sepolicy));\n"
                "        backup_sepolicy = NULL;\n"
                "    } else {\n"
                "        backup_sepolicy->sidtab = kzalloc(sizeof(*backup_sepolicy->sidtab), GFP_KERNEL);\n"
                "        if (!backup_sepolicy->sidtab) {\n"
                "            pr_err(\"failed to alloc backup sidtab\\n\");\n"
                "            ksu_destroy_sepolicy(backup_sepolicy);\n"
                "            backup_sepolicy = NULL;\n"
                "        } else {\n"
                "            int ret = policydb_load_isids(&backup_sepolicy->policydb, backup_sepolicy->sidtab);\n"
                "            if (ret) {\n"
                "                pr_err(\"failed to load isids for backup sepolicy: %d!\\n\", ret);\n"
                "                kfree(backup_sepolicy->sidtab);\n"
                "                ksu_destroy_sepolicy(backup_sepolicy);\n"
                "                backup_sepolicy = NULL;\n"
                "            } else {\n"
                "                pr_info(\"backup sepolicy success! latest_granting=%d\\n\", backup_sepolicy->latest_granting);\n"
                "            }\n"
                "        }\n"
                "    }\n"
                "    pol = ksu_dup_sepolicy(old_pol);\n"
                "    if (IS_ERR(pol)) {\n"
                "        pr_err(\"failed to dup selinux_policy: %ld\\n\", PTR_ERR(pol));\n"
                "        goto out_unlock;\n"
                "    }\n\n"
                "    db = &pol->policydb;\n\n"
                "#if !defined(CONFIG_KSU_SUSFS) || !defined(KSU_SUSFS_HAS_TYPE_REGISTRATION)\n"
                "    pol->latest_granting = old_pol->latest_granting + 1;\n"
                "    if (!ksu_set_original_types(db, &old_pol->policydb, pol->latest_granting))\n"
                "        pr_warn(\"failed to save original type metadata, use backup lookups\\n\");\n"
                "#endif",
                "void apply_kernelsu_rules()\n"
                "{\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    struct selinux_policy *pol, *old_pol;\n"
                "    struct policydb *db;\n\n"
                "    if (!getenforce()) {\n"
                "        pr_info(\"SELinux permissive or disabled, apply rules!\\n\");\n"
                "    }\n\n"
                "    mutex_lock(&selinux_state.policy_mutex);\n\n"
                "    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));\n"
                "    backup_sepolicy = ksu_dup_sepolicy(old_pol);\n"
                "    if (IS_ERR(backup_sepolicy)) {\n"
                "        pr_err(\"failed to create backup sepolicy: %ld\\n\", PTR_ERR(backup_sepolicy));\n"
                "        backup_sepolicy = NULL;\n"
                "    } else {\n"
                "        backup_sepolicy->sidtab = kzalloc(sizeof(*backup_sepolicy->sidtab), GFP_KERNEL);\n"
                "        if (!backup_sepolicy->sidtab) {\n"
                "            pr_err(\"failed to alloc backup sidtab\\n\");\n"
                "            ksu_destroy_sepolicy(backup_sepolicy);\n"
                "            backup_sepolicy = NULL;\n"
                "        } else {\n"
                "            int ret = policydb_load_isids(&backup_sepolicy->policydb, backup_sepolicy->sidtab);\n"
                "            if (ret) {\n"
                "                pr_err(\"failed to load isids for backup sepolicy: %d!\\n\", ret);\n"
                "                kfree(backup_sepolicy->sidtab);\n"
                "                ksu_destroy_sepolicy(backup_sepolicy);\n"
                "                backup_sepolicy = NULL;\n"
                "            } else {\n"
                "                pr_info(\"backup sepolicy success! latest_granting=%d\\n\", backup_sepolicy->latest_granting);\n"
                "            }\n"
                "        }\n"
                "    }\n"
                "    pol = ksu_dup_sepolicy(old_pol);\n"
                "    if (IS_ERR(pol)) {\n"
                "        pr_err(\"failed to dup selinux_policy: %ld\\n\", PTR_ERR(pol));\n"
                "        goto out_unlock;\n"
                "    }\n\n"
                "    db = &pol->policydb;\n\n"
                "#if !defined(CONFIG_KSU_SUSFS) || !defined(KSU_SUSFS_HAS_TYPE_REGISTRATION)\n"
                "    pol->latest_granting = old_pol->latest_granting + 1;\n"
                "    if (!ksu_set_original_types(db, &old_pol->policydb, pol->latest_granting))\n"
                "        pr_warn(\"failed to save original type metadata, use backup lookups\\n\");\n"
                "#endif\n"
                "#else\n"
                "    struct selinux_fs_info *fsi;\n"
                "    struct policydb *policydb_ptr;\n"
                "    struct policydb *oldpolicydb, *newpolicydb, *db;\n"
                "    u32 old_granting, seqno;\n"
                "    int len;\n\n"
                "    if (!getenforce()) {\n"
                "        pr_info(\"SELinux permissive or disabled, apply rules!\\n\");\n"
                "    }\n\n"
                "    if (!selinuxfs_mount || !selinuxfs_mount->mnt_sb || !selinuxfs_mount->mnt_sb->s_fs_info) {\n"
                "        pr_err(\"apply_kernelsu_rules: selinuxfs not mounted\\n\");\n"
                "        return;\n"
                "    }\n"
                "    fsi = selinuxfs_mount->mnt_sb->s_fs_info;\n"
                "    policydb_ptr = &selinux_state.ss->policydb;\n"
                "    oldpolicydb = kcalloc(2, sizeof(*oldpolicydb), GFP_KERNEL);\n"
                "    if (!oldpolicydb)\n"
                "        return;\n"
                "    newpolicydb = oldpolicydb + 1;\n"
                "    db = newpolicydb;\n\n"
                "    mutex_lock(&fsi->mutex);\n"
                "    backup_policydb = kzalloc(sizeof(*backup_policydb), GFP_KERNEL);\n"
                "    if (backup_policydb) {\n"
                "        len = ksu_dup_policydb(policydb_ptr, backup_policydb);\n"
                "        if (len < 0) {\n"
                "            kfree(backup_policydb);\n"
                "            backup_policydb = NULL;\n"
                "        } else {\n"
                "            backup_sidtab = kzalloc(sizeof(*backup_sidtab), GFP_KERNEL);\n"
                "            if (!backup_sidtab || policydb_load_isids(backup_policydb, backup_sidtab)) {\n"
                "                kfree(backup_sidtab);\n"
                "                ksu_destroy_policydb(backup_policydb);\n"
                "                kfree(backup_policydb);\n"
                "                backup_policydb = NULL;\n"
                "                backup_sidtab = NULL;\n"
                "            }\n"
                "        }\n"
                "    }\n\n"
                "retry:\n"
                "    old_granting = selinux_state.ss->latest_granting;\n"
                "#if !defined(CONFIG_KSU_SUSFS) || !defined(KSU_SUSFS_HAS_TYPE_REGISTRATION)\n"
                "    seqno = old_granting + 1;\n"
                "#else\n"
                "    seqno = old_granting;\n"
                "#endif\n"
                "    len = ksu_dup_policydb(policydb_ptr, db);\n"
                "    if (len < 0) {\n"
                "        pr_err(\"failed to dup policydb: %d\\n\", len);\n"
                "        goto out_unlock;\n"
                "    }\n"
                "#endif",
                "FinaSU rules.c apply_kernelsu_rules < 5.10 setup",
            ),
            (
                "    rcu_assign_pointer(selinux_state.policy, pol);\n"
                "    synchronize_rcu();\n"
                "    ksu_destroy_sepolicy(old_pol);\n\n"
                "#ifdef KSU_SUSFS_HAS_TYPE_REGISTRATION\n"
                "    reset_avc_cache(0);\n"
                "#else\n"
                "    reset_avc_cache(pol->latest_granting);\n"
                "#endif\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "    susfs_set_batch_sid();\n"
                "#endif\n"
                "out_unlock:\n"
                "    mutex_unlock(&selinux_state.policy_mutex);\n"
                "}",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    rcu_assign_pointer(selinux_state.policy, pol);\n"
                "    synchronize_rcu();\n"
                "    ksu_destroy_sepolicy(old_pol);\n\n"
                "#ifdef KSU_SUSFS_HAS_TYPE_REGISTRATION\n"
                "    reset_avc_cache(0);\n"
                "#else\n"
                "    reset_avc_cache(pol->latest_granting);\n"
                "#endif\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "    susfs_set_batch_sid();\n"
                "#endif\n"
                "out_unlock:\n"
                "    mutex_unlock(&selinux_state.policy_mutex);\n"
                "#else\n"
                "    memcpy(oldpolicydb, policydb_ptr, sizeof(*policydb_ptr));\n"
                "    write_lock_irq(&selinux_state.ss->policy_rwlock);\n"
                "    if (selinux_state.ss->latest_granting != old_granting) {\n"
                "        write_unlock_irq(&selinux_state.ss->policy_rwlock);\n"
                "        ksu_destroy_policydb(newpolicydb);\n"
                "        memset(newpolicydb, 0, sizeof(*newpolicydb));\n"
                "        goto retry;\n"
                "    }\n"
                "    selinux_state.ss->latest_granting = seqno;\n"
                "    memcpy(policydb_ptr, newpolicydb, sizeof(*policydb_ptr));\n"
                "#if !defined(CONFIG_KSU_SUSFS) || !defined(KSU_SUSFS_HAS_TYPE_REGISTRATION)\n"
                "    if (!ksu_set_original_types(policydb_ptr, oldpolicydb, seqno))\n"
                "        pr_warn(\"failed to save original type metadata, use backup lookups\\n\");\n"
                "#endif\n"
                "    write_unlock_irq(&selinux_state.ss->policy_rwlock);\n\n"
                "#ifdef KSU_SUSFS_HAS_TYPE_REGISTRATION\n"
                "    reset_avc_cache(0);\n"
                "#else\n"
                "    reset_avc_cache(seqno);\n"
                "#endif\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "    susfs_set_batch_sid();\n"
                "#endif\n"
                "    ksu_destroy_policydb(oldpolicydb);\n"
                "out_unlock:\n"
                "    kfree(oldpolicydb);\n"
                "    mutex_unlock(&fsi->mutex);\n"
                "#endif\n"
                "}",
                "FinaSU rules.c apply_kernelsu_rules < 5.10 commit",
            ),
            (
                "int handle_sepolicy(void __user *user_data, u64 data_len)\n"
                "{\n"
                "    struct selinux_policy *pol, *old_pol;\n"
                "    struct policydb *db;",
                "int handle_sepolicy(void __user *user_data, u64 data_len)\n"
                "{\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    struct selinux_policy *pol, *old_pol;\n"
                "#else\n"
                "    struct selinux_fs_info *fsi;\n"
                "    struct policydb *policydb_ptr;\n"
                "    struct policydb *oldpolicydb, *newpolicydb;\n"
                "    u32 old_granting = 0, seqno = 0;\n"
                "    int dup_len;\n"
                "#endif\n"
                "    struct policydb *db;",
                "FinaSU rules.c handle_sepolicy locals < 5.10",
            ),
            (
                "    mutex_lock(&selinux_state.policy_mutex);\n\n"
                "    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));\n"
                "    pol = ksu_dup_sepolicy(old_pol);\n"
                "    if (IS_ERR(pol)) {\n"
                "        ret = PTR_ERR(pol);\n"
                "        pr_err(\"ksu_dup_sepolicy err: %d\\n\", ret);\n"
                "        goto out_unlock;\n"
                "    }\n"
                "    db = &pol->policydb;",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    mutex_lock(&selinux_state.policy_mutex);\n\n"
                "    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));\n"
                "    pol = ksu_dup_sepolicy(old_pol);\n"
                "    if (IS_ERR(pol)) {\n"
                "        ret = PTR_ERR(pol);\n"
                "        pr_err(\"ksu_dup_sepolicy err: %d\\n\", ret);\n"
                "        goto out_unlock;\n"
                "    }\n"
                "    db = &pol->policydb;\n"
                "#else\n"
                "    if (!selinuxfs_mount || !selinuxfs_mount->mnt_sb || !selinuxfs_mount->mnt_sb->s_fs_info) {\n"
                "        ret = -EINVAL;\n"
                "        goto out_free;\n"
                "    }\n"
                "    fsi = selinuxfs_mount->mnt_sb->s_fs_info;\n"
                "    policydb_ptr = &selinux_state.ss->policydb;\n"
                "    oldpolicydb = kcalloc(2, sizeof(*oldpolicydb), GFP_KERNEL);\n"
                "    if (!oldpolicydb) {\n"
                "        ret = -ENOMEM;\n"
                "        goto out_free;\n"
                "    }\n"
                "    newpolicydb = oldpolicydb + 1;\n"
                "    db = newpolicydb;\n\n"
                "    mutex_lock(&fsi->mutex);\n"
                "    old_granting = selinux_state.ss->latest_granting;\n"
                "    dup_len = ksu_dup_policydb(policydb_ptr, db);\n"
                "    if (dup_len < 0) {\n"
                "        ret = dup_len;\n"
                "        pr_err(\"ksu_dup_policydb err: %d\\n\", ret);\n"
                "        goto out_unlock;\n"
                "    }\n"
                "#endif",
                "FinaSU rules.c handle_sepolicy lock and dup < 5.10",
            ),
            (
                "#if !defined(CONFIG_KSU_SUSFS) || !defined(KSU_SUSFS_HAS_TYPE_REGISTRATION)\n"
                "    pol->latest_granting = old_pol->latest_granting + 1;\n"
                "    if (!ksu_advance_original_types(db, &old_pol->policydb, old_pol->latest_granting, pol->latest_granting))\n"
                "        pr_warn(\"failed to carry original type metadata, use backup lookups\\n\");\n"
                "#endif\n\n"
                "    rcu_assign_pointer(selinux_state.policy, pol);\n"
                "    synchronize_rcu();\n"
                "    ksu_destroy_sepolicy(old_pol);\n\n"
                "#ifdef KSU_SUSFS_HAS_TYPE_REGISTRATION\n"
                "    reset_avc_cache(0);\n"
                "#else\n"
                "    reset_avc_cache(pol->latest_granting);\n"
                "#endif\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "    susfs_set_batch_sid();\n"
                "#endif\n"
                "    ret = success_cmd_count;\n"
                "    goto out_unlock;\n\n"
                "out_drop_new_policy:\n"
                "    ksu_destroy_sepolicy(pol);\n"
                "out_unlock:\n"
                "    mutex_unlock(&selinux_state.policy_mutex);",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "#if !defined(CONFIG_KSU_SUSFS) || !defined(KSU_SUSFS_HAS_TYPE_REGISTRATION)\n"
                "    pol->latest_granting = old_pol->latest_granting + 1;\n"
                "    if (!ksu_advance_original_types(db, &old_pol->policydb, old_pol->latest_granting, pol->latest_granting))\n"
                "        pr_warn(\"failed to carry original type metadata, use backup lookups\\n\");\n"
                "#endif\n\n"
                "    rcu_assign_pointer(selinux_state.policy, pol);\n"
                "    synchronize_rcu();\n"
                "    ksu_destroy_sepolicy(old_pol);\n\n"
                "#ifdef KSU_SUSFS_HAS_TYPE_REGISTRATION\n"
                "    reset_avc_cache(0);\n"
                "#else\n"
                "    reset_avc_cache(pol->latest_granting);\n"
                "#endif\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "    susfs_set_batch_sid();\n"
                "#endif\n"
                "    ret = success_cmd_count;\n"
                "    goto out_unlock;\n\n"
                "out_drop_new_policy:\n"
                "    ksu_destroy_sepolicy(pol);\n"
                "out_unlock:\n"
                "    mutex_unlock(&selinux_state.policy_mutex);\n"
                "#else\n"
                "#if !defined(CONFIG_KSU_SUSFS) || !defined(KSU_SUSFS_HAS_TYPE_REGISTRATION)\n"
                "    seqno = old_granting + 1;\n"
                "#else\n"
                "    seqno = old_granting;\n"
                "#endif\n"
                "    memcpy(oldpolicydb, policydb_ptr, sizeof(*policydb_ptr));\n"
                "    write_lock_irq(&selinux_state.ss->policy_rwlock);\n"
                "    selinux_state.ss->latest_granting = seqno;\n"
                "    memcpy(policydb_ptr, newpolicydb, sizeof(*policydb_ptr));\n"
                "#if !defined(CONFIG_KSU_SUSFS) || !defined(KSU_SUSFS_HAS_TYPE_REGISTRATION)\n"
                "    if (!ksu_advance_original_types(policydb_ptr, policydb_ptr, old_granting, seqno))\n"
                "        pr_warn(\"failed to carry original type metadata, use backup lookups\\n\");\n"
                "#endif\n"
                "    write_unlock_irq(&selinux_state.ss->policy_rwlock);\n\n"
                "#ifdef KSU_SUSFS_HAS_TYPE_REGISTRATION\n"
                "    reset_avc_cache(0);\n"
                "#else\n"
                "    reset_avc_cache(seqno);\n"
                "#endif\n"
                "#ifdef CONFIG_KSU_SUSFS\n"
                "    susfs_set_batch_sid();\n"
                "#endif\n"
                "    ksu_destroy_policydb(oldpolicydb);\n"
                "    ret = success_cmd_count;\n"
                "    goto out_unlock;\n\n"
                "out_drop_new_policy:\n"
                "    ksu_destroy_policydb(newpolicydb);\n"
                "out_unlock:\n"
                "    kfree(oldpolicydb);\n"
                "    mutex_unlock(&fsi->mutex);\n"
                "#endif",
                "FinaSU rules.c handle_sepolicy commit and cleanup < 5.10",
            ),
        ],
    )

    _patch_file(
        root / "feature/selinux_hide.c",
        [
            (
                "#include \"ss/policydb.h\"",
                "#include <linux/version.h>\n"
                "#include <linux/ratelimit.h>\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 1, 0)\n"
                "#include <linux/flex_array.h>\n"
                "#endif\n"
                "#include \"ss/policydb.h\"\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 9, 0)\n"
                "#ifndef symtab_search\n"
                "#define symtab_search(s, name) hashtab_search((s)->table, name)\n"
                "#endif\n"
                "#endif\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 10, 0)\n"
                "extern struct policydb *backup_policydb;\n"
                "extern struct sidtab *backup_sidtab;\n"
                "struct ksu_backup_policy_view {\n"
                "    struct policydb *policydb;\n"
                "    struct sidtab *sidtab;\n"
                "    u32 latest_granting;\n"
                "};\n"
                "static struct ksu_backup_policy_view ksu_backup_policy_view_buf = {\n"
                "    .latest_granting = 1,\n"
                "};\n"
                "static inline struct ksu_backup_policy_view *ksu_backup_policy_ptr(void)\n"
                "{\n"
                "    struct policydb *db = READ_ONCE(backup_policydb);\n"
                "    struct sidtab *st = READ_ONCE(backup_sidtab);\n\n"
                "    if (!db || !st)\n"
                "        return NULL;\n"
                "    if (unlikely(READ_ONCE(ksu_backup_policy_view_buf.policydb) != db))\n"
                "        WRITE_ONCE(ksu_backup_policy_view_buf.policydb, db);\n"
                "    if (unlikely(READ_ONCE(ksu_backup_policy_view_buf.sidtab) != st))\n"
                "        WRITE_ONCE(ksu_backup_policy_view_buf.sidtab, st);\n"
                "    return &ksu_backup_policy_view_buf;\n"
                "}\n"
                "#define ksu_selinux_policy_t struct ksu_backup_policy_view\n"
                "#else\n"
                "#define ksu_selinux_policy_t struct selinux_policy\n"
                "#define ksu_backup_policy_ptr() (backup_sepolicy)\n"
                "#endif\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 8, 0)\n"
                "#define ksu_status_lock (&selinux_state.ss->status_lock)\n"
                "#define ksu_status_page (selinux_state.ss->status_page)\n"
                "#else\n"
                "#define ksu_status_lock (&selinux_state.status_lock)\n"
                "#define ksu_status_page (selinux_state.status_page)\n"
                "#endif",
                "FinaSU selinux_hide.c legacy policy view & status lock/page",
            ),
            (
                "#include <ss/services.h>",
                "#include <ss/services.h>\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 2, 0)\n"
                "static inline int ksu_sidtab_context_to_sid(struct policydb *policydb, struct sidtab *sidtab,\n"
                "                                            struct context *context, u32 *sid)\n"
                "{\n"
                "    if (!context->hash) {\n"
                "        int hash_rc = context_add_hash(policydb, context);\n"
                "        if (hash_rc)\n"
                "            return hash_rc;\n"
                "    }\n"
                "    return sidtab_context_to_sid(sidtab, context, sid);\n"
                "}\n"
                "#else\n"
                "#define ksu_sidtab_context_to_sid(policydb, sidtab, context, sid) sidtab_context_to_sid((sidtab), (context), (sid))\n"
                "#endif",
                "FinaSU selinux_hide.c context_add_hash helper < 5.2",
            ),
            (
                "static int security_context_to_sid_with_policy(struct selinux_policy *policy, const char *scontext, u32 scontext_len,\n"
                "                                               u32 *sid, u32 def_sid, gfp_t gfp_flags, u32 *orig_sid_p, int *orig_rc_p);\n"
                "static int security_sid_to_context_with_policy(struct selinux_policy *policy, u32 sid, char **scontext,\n"
                "                                               u32 *scontext_len);\n"
                "static int security_context_to_sid_live(const char *scontext, u32 scontext_len, u32 *sid);\n"
                "static void security_compute_av_user_with_policy(struct selinux_policy *policy, u32 ssid, u32 tsid, u16 tclass,\n"
                "                                                 struct av_decision *avd);",
                "static int security_context_to_sid_with_policy(ksu_selinux_policy_t *policy, const char *scontext, u32 scontext_len,\n"
                "                                               u32 *sid, u32 def_sid, gfp_t gfp_flags, u32 *orig_sid_p, int *orig_rc_p);\n"
                "static int security_sid_to_context_with_policy(ksu_selinux_policy_t *policy, u32 sid, char **scontext,\n"
                "                                               u32 *scontext_len);\n"
                "static int security_context_to_sid_live(const char *scontext, u32 scontext_len, u32 *sid);\n"
                "static void security_compute_av_user_with_policy(ksu_selinux_policy_t *policy, u32 ssid, u32 tsid, u16 tclass,\n"
                "                                                 struct av_decision *avd);",
                "FinaSU selinux_hide.c forward decls use ksu_selinux_policy_t",
            ),
            (
                "    length = security_context_to_sid_with_policy(backup_sepolicy, buf, size, &sid, SECSID_NULL, GFP_KERNEL, NULL, NULL);\n"
                "    if (length) {\n"
                "        goto out;\n"
                "    }\n\n"
                "    length = security_sid_to_context_with_policy(backup_sepolicy, sid, &canon, &len);",
                "    length = security_context_to_sid_with_policy(ksu_backup_policy_ptr(), buf, size, &sid, SECSID_NULL, GFP_KERNEL, NULL, NULL);\n"
                "    if (length) {\n"
                "        goto out;\n"
                "    }\n\n"
                "    length = security_sid_to_context_with_policy(ksu_backup_policy_ptr(), sid, &canon, &len);",
                "FinaSU selinux_hide.c my_write_context backup view",
            ),
            (
                "    length =\n"
                "        security_context_to_sid_with_policy(backup_sepolicy, scon, sconlen, &ssid, SECSID_NULL, GFP_KERNEL, NULL, NULL);\n"
                "    if (length) {\n"
                "        goto out;\n"
                "    }\n\n"
                "    length =\n"
                "        security_context_to_sid_with_policy(backup_sepolicy, tcon, tconlen, &tsid, SECSID_NULL, GFP_KERNEL, NULL, NULL);\n"
                "    if (length) {\n"
                "        goto out;\n"
                "    }\n\n"
                "    security_compute_av_user_with_policy(backup_sepolicy, ssid, tsid, tclass, &avd);",
                "    length =\n"
                "        security_context_to_sid_with_policy(ksu_backup_policy_ptr(), scon, sconlen, &ssid, SECSID_NULL, GFP_KERNEL, NULL, NULL);\n"
                "    if (length) {\n"
                "        goto out;\n"
                "    }\n\n"
                "    length =\n"
                "        security_context_to_sid_with_policy(ksu_backup_policy_ptr(), tcon, tconlen, &tsid, SECSID_NULL, GFP_KERNEL, NULL, NULL);\n"
                "    if (length) {\n"
                "        goto out;\n"
                "    }\n\n"
                "    security_compute_av_user_with_policy(ksu_backup_policy_ptr(), ssid, tsid, tclass, &avd);",
                "FinaSU selinux_hide.c my_write_access backup view",
            ),
            (
                "        if (error == -EAGAIN) {\n"
                "            backup_error = security_context_to_sid_with_policy(backup_sepolicy, value, size, &backup_sid, SECSID_NULL,\n"
                "                                                               GFP_KERNEL, &sid, &error);",
                "        if (error == -EAGAIN) {\n"
                "            backup_error = security_context_to_sid_with_policy(ksu_backup_policy_ptr(), value, size, &backup_sid, SECSID_NULL,\n"
                "                                                               GFP_KERNEL, &sid, &error);",
                "FinaSU selinux_hide.c my_setprocattr backup view",
            ),
            (
                "    if (rc == -EAGAIN) {\n"
                "        backup_rc = security_context_to_sid_with_policy(backup_sepolicy, value, size, &backup_sid, SECSID_NULL,\n"
                "                                                        GFP_KERNEL, &newsid, &rc);",
                "    if (rc == -EAGAIN) {\n"
                "        backup_rc = security_context_to_sid_with_policy(ksu_backup_policy_ptr(), value, size, &backup_sid, SECSID_NULL,\n"
                "                                                        GFP_KERNEL, &newsid, &rc);",
                "FinaSU selinux_hide.c my_inode_setxattr backup view",
            ),
            (
                "    mutex_lock(&selinux_state.status_lock);\n"
                "    if (fake_status)\n"
                "        goto out;\n"
                "    if (!selinux_state.status_page) {\n"
                "        pr_warn(\"initialize_fake_status: status_page not exist\\n\");\n"
                "        goto out;\n"
                "    }\n\n"
                "    struct selinux_kernel_status *status = page_address(selinux_state.status_page);",
                "    mutex_lock(ksu_status_lock);\n"
                "    if (fake_status)\n"
                "        goto out;\n"
                "    if (!ksu_status_page) {\n"
                "        pr_warn(\"initialize_fake_status: status_page not exist\\n\");\n"
                "        goto out;\n"
                "    }\n\n"
                "    struct selinux_kernel_status *status = page_address(ksu_status_page);",
                "FinaSU selinux_hide.c initialize_fake_status status lock/page",
            ),
            (
                "out:\n"
                "    mutex_unlock(&selinux_state.status_lock);\n"
                "}",
                "out:\n"
                "    mutex_unlock(ksu_status_lock);\n"
                "}",
                "FinaSU selinux_hide.c initialize_fake_status unlock",
            ),
            (
                "    if (!backup_sepolicy) {\n"
                "        pr_err(\"no backup sepolicy available, please save feature and reboot to retry!\\n\");\n"
                "        return -EAGAIN;\n"
                "    }",
                "    if (!ksu_backup_policy_ptr()) {\n"
                "        pr_err(\"no backup sepolicy available, please save feature and reboot to retry!\\n\");\n"
                "        return -EAGAIN;\n"
                "    }",
                "FinaSU selinux_hide.c ksu_selinux_hide_enable backup check",
            ),
            (
                "    selinux_write_op = find_kernel_symbol_exact(\"write_op\");",
                "    selinux_write_op = ksu_resolve_symbol_for_functable_hook(\"write_op\");",
                "FinaSU selinux_hide.c resolve write_op with LTO suffixes",
            ),
            (
                "        struct file_operations *ops = find_kernel_symbol_exact(\"sel_handle_status_ops\");",
                "        struct file_operations *ops = ksu_resolve_symbol_for_functable_hook(\"sel_handle_status_ops\");",
                "FinaSU selinux_hide.c resolve sel_handle_status_ops with LTO suffixes",
            ),
            (
                "    mutex_lock(&selinux_state.status_lock);\n"
                "    if (fake_status)\n"
                "        __free_page(fake_status);\n"
                "    fake_status = NULL;\n"
                "    mutex_unlock(&selinux_state.status_lock);",
                "    mutex_lock(ksu_status_lock);\n"
                "    if (fake_status)\n"
                "        __free_page(fake_status);\n"
                "    fake_status = NULL;\n"
                "    mutex_unlock(ksu_status_lock);",
                "FinaSU selinux_hide.c ksu_selinux_hide_exit status lock",
            ),
            (
                "void ksu_selinux_hide_drop_backup_if_unused()\n"
                "{\n"
                "    mutex_lock(&selinux_hide_mutex);\n"
                "    if (!ksu_selinux_hide_keep_backup && backup_sepolicy) {\n"
                "        pr_info(\"selinux_hide is not enabled - drop backup_sepolicy\\n\");\n"
                "        sidtab_destroy(backup_sepolicy->sidtab);\n"
                "        kfree(backup_sepolicy->sidtab);\n"
                "        ksu_destroy_sepolicy(backup_sepolicy);\n"
                "        backup_sepolicy = NULL;\n"
                "    }\n"
                "    mutex_unlock(&selinux_hide_mutex);\n"
                "}",
                "void ksu_selinux_hide_drop_backup_if_unused()\n"
                "{\n"
                "    mutex_lock(&selinux_hide_mutex);\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    if (!ksu_selinux_hide_keep_backup && backup_sepolicy) {\n"
                "        pr_info(\"selinux_hide is not enabled - drop backup_sepolicy\\n\");\n"
                "        sidtab_destroy(backup_sepolicy->sidtab);\n"
                "        kfree(backup_sepolicy->sidtab);\n"
                "        ksu_destroy_sepolicy(backup_sepolicy);\n"
                "        backup_sepolicy = NULL;\n"
                "    }\n"
                "#else\n"
                "    if (!ksu_selinux_hide_keep_backup && backup_policydb && backup_sidtab) {\n"
                "        pr_info(\"selinux_hide is not enabled - drop backup_policydb\\n\");\n"
                "        WRITE_ONCE(ksu_backup_policy_view_buf.policydb, NULL);\n"
                "        WRITE_ONCE(ksu_backup_policy_view_buf.sidtab, NULL);\n"
                "        sidtab_destroy(backup_sidtab);\n"
                "        kfree(backup_sidtab);\n"
                "        ksu_destroy_policydb(backup_policydb);\n"
                "        kfree(backup_policydb);\n"
                "        WRITE_ONCE(backup_policydb, NULL);\n"
                "        WRITE_ONCE(backup_sidtab, NULL);\n"
                "    }\n"
                "#endif\n"
                "    mutex_unlock(&selinux_hide_mutex);\n"
                "}",
                "FinaSU selinux_hide.c drop backup < 5.10",
            ),
            (
                "static int security_context_to_sid_with_policy(struct selinux_policy *policy, const char *scontext, u32 scontext_len,\n"
                "                                               u32 *sid, u32 def_sid, gfp_t gfp_flags, u32 *orig_sid_p, int *orig_rc_p)\n"
                "{\n"
                "    struct selinux_policy *orig_policy;\n"
                "    struct policydb *policydb, *orig_policydb;\n"
                "    struct sidtab *sidtab, *orig_sidtab;\n"
                "    char *scontext2;\n"
                "    struct context context, orig_context;\n"
                "    int rc = 0, orig_rc = -EINVAL;\n"
                "    u32 orig_sid;\n\n"
                "    /* An empty security context is never valid. */\n"
                "    if (!scontext_len)\n"
                "        return -EINVAL;\n\n"
                "    scontext2 = kmemdup_nul(scontext, scontext_len, gfp_flags);\n"
                "    if (!scontext2)\n"
                "        return -ENOMEM;\n\n"
                "    *sid = SECSID_NULL;\n"
                "    if (orig_sid_p)\n"
                "        *orig_sid_p = SECSID_NULL;\n\n"
                "retry:\n"
                "    rcu_read_lock();\n"
                "    policydb = &policy->policydb;\n"
                "    sidtab = policy->sidtab;\n"
                "    orig_policy = rcu_dereference(selinux_state.policy);\n"
                "    orig_policydb = &orig_policy->policydb;\n"
                "    orig_sidtab = orig_policy->sidtab;\n\n"
                "    orig_rc = -EINVAL;\n"
                "    rc = string_to_context_struct(policydb, orig_policydb, sidtab, orig_sidtab, scontext2, scontext, scontext_len,\n"
                "                                  &context, &orig_context, orig_policy->latest_granting, def_sid, &orig_rc);\n"
                "    if (rc)\n"
                "        goto out_unlock;\n\n"
                "    rc = sidtab_context_to_sid(sidtab, &context, sid);\n"
                "    context_destroy(&context);\n"
                "    if (rc) {\n"
                "        if (!orig_rc)\n"
                "            context_destroy(&orig_context);\n"
                "        orig_rc = rc;\n"
                "        goto out_unlock;\n"
                "    }\n\n"
                "    if (orig_rc)\n"
                "        goto out_unlock;\n\n"
                "    orig_rc = sidtab_context_to_sid(orig_sidtab, &orig_context, &orig_sid);\n"
                "    context_destroy(&orig_context);\n"
                "    if (!orig_rc && orig_sid_p)\n"
                "        *orig_sid_p = orig_sid;\n"
                "    if (orig_rc == -ESTALE) {\n"
                "        rcu_read_unlock();\n"
                "        memcpy(scontext2, scontext, scontext_len);\n"
                "        scontext2[scontext_len] = '\\0';\n"
                "        goto retry;\n"
                "    }\n"
                "out_unlock:\n"
                "    rcu_read_unlock();\n"
                "    if (orig_rc_p)\n"
                "        *orig_rc_p = orig_rc;\n"
                "    kfree(scontext2);\n"
                "    return rc;\n"
                "}",
                "static int security_context_to_sid_with_policy(ksu_selinux_policy_t *policy, const char *scontext, u32 scontext_len,\n"
                "                                               u32 *sid, u32 def_sid, gfp_t gfp_flags, u32 *orig_sid_p, int *orig_rc_p)\n"
                "{\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    struct selinux_policy *orig_policy;\n"
                "#endif\n"
                "    struct policydb *policydb, *orig_policydb;\n"
                "    struct sidtab *sidtab, *orig_sidtab;\n"
                "    u32 policy_generation;\n"
                "    char *scontext2;\n"
                "    struct context context, orig_context;\n"
                "    int rc = 0, orig_rc = -EINVAL;\n"
                "    u32 orig_sid;\n\n"
                "    if (!policy)\n"
                "        return -EINVAL;\n\n"
                "    /* An empty security context is never valid. */\n"
                "    if (!scontext_len)\n"
                "        return -EINVAL;\n\n"
                "    scontext2 = kmemdup_nul(scontext, scontext_len, gfp_flags);\n"
                "    if (!scontext2)\n"
                "        return -ENOMEM;\n\n"
                "    *sid = SECSID_NULL;\n"
                "    if (orig_sid_p)\n"
                "        *orig_sid_p = SECSID_NULL;\n\n"
                "retry:\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    rcu_read_lock();\n"
                "    policydb = &policy->policydb;\n"
                "    sidtab = policy->sidtab;\n"
                "    orig_policy = rcu_dereference(selinux_state.policy);\n"
                "    orig_policydb = &orig_policy->policydb;\n"
                "    orig_sidtab = orig_policy->sidtab;\n"
                "    policy_generation = orig_policy->latest_granting;\n"
                "#else\n"
                "    read_lock(&selinux_state.ss->policy_rwlock);\n"
                "    policydb = policy->policydb;\n"
                "    sidtab = policy->sidtab;\n"
                "    orig_policydb = &selinux_state.ss->policydb;\n"
                "    orig_sidtab = selinux_state.ss->sidtab;\n"
                "    policy_generation = selinux_state.ss->latest_granting;\n"
                "#endif\n\n"
                "    orig_rc = -EINVAL;\n"
                "    rc = string_to_context_struct(policydb, orig_policydb, sidtab, orig_sidtab, scontext2, scontext, scontext_len,\n"
                "                                  &context, &orig_context, policy_generation, def_sid, &orig_rc);\n"
                "    if (rc)\n"
                "        goto out_unlock;\n\n"
                "    rc = ksu_sidtab_context_to_sid(policydb, sidtab, &context, sid);\n"
                "    context_destroy(&context);\n"
                "    if (rc) {\n"
                "        if (!orig_rc)\n"
                "            context_destroy(&orig_context);\n"
                "        orig_rc = rc;\n"
                "        goto out_unlock;\n"
                "    }\n\n"
                "    if (orig_rc)\n"
                "        goto out_unlock;\n\n"
                "    orig_rc = ksu_sidtab_context_to_sid(orig_policydb, orig_sidtab, &orig_context, &orig_sid);\n"
                "    context_destroy(&orig_context);\n"
                "    if (!orig_rc && orig_sid_p)\n"
                "        *orig_sid_p = orig_sid;\n"
                "    if (orig_rc == -ESTALE) {\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "        rcu_read_unlock();\n"
                "#else\n"
                "        read_unlock(&selinux_state.ss->policy_rwlock);\n"
                "#endif\n"
                "        memcpy(scontext2, scontext, scontext_len);\n"
                "        scontext2[scontext_len] = '\\0';\n"
                "        goto retry;\n"
                "    }\n"
                "out_unlock:\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    rcu_read_unlock();\n"
                "#else\n"
                "    read_unlock(&selinux_state.ss->policy_rwlock);\n"
                "#endif\n"
                "    if (orig_rc_p)\n"
                "        *orig_rc_p = orig_rc;\n"
                "    kfree(scontext2);\n"
                "    return rc;\n"
                "}",
                "FinaSU selinux_hide.c security_context_to_sid_with_policy < 5.10",
            ),
            (
                "static int security_context_to_sid_live(const char *scontext, u32 scontext_len, u32 *sid)\n"
                "{\n"
                "    struct selinux_policy *policy;\n"
                "    struct context context;\n"
                "    char *scontext2;\n"
                "    u32 backup_sid;\n"
                "    int rc;\n\n"
                "    if (!scontext_len)\n"
                "        return -EINVAL;\n\n"
                "    scontext2 = kmemdup_nul(scontext, scontext_len, GFP_KERNEL);\n"
                "    if (!scontext2)\n"
                "        return -ENOMEM;\n\n"
                "    *sid = SECSID_NULL;\n"
                "retry:\n"
                "    rcu_read_lock();\n"
                "    policy = rcu_dereference(selinux_state.policy);\n"
                "    rc = backup_string_to_context_struct(&backup_sepolicy->policydb, &policy->policydb, backup_sepolicy->sidtab,\n"
                "                                         scontext2, &context, policy->latest_granting, SECSID_NULL);\n"
                "    if (rc)\n"
                "        goto out_unlock;\n\n"
                "    rc = sidtab_context_to_sid(backup_sepolicy->sidtab, &context, &backup_sid);\n"
                "    if (!rc)\n"
                "        rc = sidtab_context_to_sid(policy->sidtab, &context, sid);\n"
                "    context_destroy(&context);\n"
                "    if (rc == -ESTALE) {\n"
                "        rcu_read_unlock();\n"
                "        memcpy(scontext2, scontext, scontext_len);\n"
                "        scontext2[scontext_len] = '\\0';\n"
                "        goto retry;\n"
                "    }\n"
                "out_unlock:\n"
                "    rcu_read_unlock();\n"
                "    kfree(scontext2);\n"
                "    return rc;\n"
                "}",
                "static int security_context_to_sid_live(const char *scontext, u32 scontext_len, u32 *sid)\n"
                "{\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    struct selinux_policy *policy;\n"
                "#endif\n"
                "    struct policydb *live_policydb, *bak_policydb;\n"
                "    struct sidtab *live_sidtab, *bak_sidtab;\n"
                "    u32 policy_generation;\n"
                "    struct context context;\n"
                "    char *scontext2;\n"
                "    u32 backup_sid;\n"
                "    int rc;\n\n"
                "    if (!scontext_len)\n"
                "        return -EINVAL;\n\n"
                "    scontext2 = kmemdup_nul(scontext, scontext_len, GFP_KERNEL);\n"
                "    if (!scontext2)\n"
                "        return -ENOMEM;\n\n"
                "    *sid = SECSID_NULL;\n"
                "retry:\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    rcu_read_lock();\n"
                "    policy = rcu_dereference(selinux_state.policy);\n"
                "    live_policydb = &policy->policydb;\n"
                "    live_sidtab = policy->sidtab;\n"
                "    policy_generation = policy->latest_granting;\n"
                "    bak_policydb = &backup_sepolicy->policydb;\n"
                "    bak_sidtab = backup_sepolicy->sidtab;\n"
                "#else\n"
                "    if (!backup_policydb || !backup_sidtab) {\n"
                "        kfree(scontext2);\n"
                "        return -EINVAL;\n"
                "    }\n"
                "    read_lock(&selinux_state.ss->policy_rwlock);\n"
                "    live_policydb = &selinux_state.ss->policydb;\n"
                "    live_sidtab = selinux_state.ss->sidtab;\n"
                "    policy_generation = selinux_state.ss->latest_granting;\n"
                "    bak_policydb = backup_policydb;\n"
                "    bak_sidtab = backup_sidtab;\n"
                "#endif\n"
                "    rc = backup_string_to_context_struct(bak_policydb, live_policydb, bak_sidtab,\n"
                "                                         scontext2, &context, policy_generation, SECSID_NULL);\n"
                "    if (rc)\n"
                "        goto out_unlock;\n\n"
                "    rc = ksu_sidtab_context_to_sid(bak_policydb, bak_sidtab, &context, &backup_sid);\n"
                "    if (!rc) {\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 2, 0)\n"
                "        context.hash = 0;\n"
                "#endif\n"
                "        rc = ksu_sidtab_context_to_sid(live_policydb, live_sidtab, &context, sid);\n"
                "    }\n"
                "    context_destroy(&context);\n"
                "    if (rc == -ESTALE) {\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "        rcu_read_unlock();\n"
                "#else\n"
                "        read_unlock(&selinux_state.ss->policy_rwlock);\n"
                "#endif\n"
                "        memcpy(scontext2, scontext, scontext_len);\n"
                "        scontext2[scontext_len] = '\\0';\n"
                "        goto retry;\n"
                "    }\n"
                "out_unlock:\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    rcu_read_unlock();\n"
                "#else\n"
                "    read_unlock(&selinux_state.ss->policy_rwlock);\n"
                "#endif\n"
                "    kfree(scontext2);\n"
                "    return rc;\n"
                "}",
                "FinaSU selinux_hide.c security_context_to_sid_live < 5.10",
            ),
            (
                "static int sidtab_entry_to_string(struct policydb *p, struct sidtab *sidtab, struct sidtab_entry *entry,\n"
                "                                  char **scontext, u32 *scontext_len)\n"
                "{\n"
                "    int rc = sidtab_sid2str_get(sidtab, entry, scontext, scontext_len);\n\n"
                "    if (rc != -ENOENT)\n"
                "        return rc;\n\n"
                "    rc = context_struct_to_string(p, &entry->context, scontext, scontext_len);\n"
                "    if (!rc && scontext)\n"
                "        sidtab_sid2str_put(sidtab, entry, *scontext, *scontext_len);\n"
                "    return rc;\n"
                "}\n\n"
                "static int security_sid_to_context_with_policy(struct selinux_policy *policy, u32 sid, char **scontext,\n"
                "                                               u32 *scontext_len)\n"
                "{\n"
                "    struct policydb *policydb;\n"
                "    struct sidtab *sidtab;\n"
                "    struct sidtab_entry *entry;\n"
                "    int rc = 0;\n\n"
                "    if (scontext)\n"
                "        *scontext = NULL;\n"
                "    *scontext_len = 0;\n\n"
                "    // removed: if (!selinux_initialized())\n"
                "    // removed: rcu lock\n"
                "    policydb = &policy->policydb;\n"
                "    sidtab = policy->sidtab;\n\n"
                "    // removed: force\n"
                "    entry = sidtab_search_entry(sidtab, sid);\n"
                "    if (!entry) {\n"
                "        pr_err(\"SELinux: %s:  unrecognized SID %d\\n\", __func__, sid);\n"
                "        rc = -EINVAL;\n"
                "        goto out_unlock;\n"
                "    }\n"
                "    // removed: only_invalid\n\n"
                "    rc = sidtab_entry_to_string(policydb, sidtab, entry, scontext, scontext_len);\n\n"
                "out_unlock:\n"
                "    return rc;\n"
                "}\n\n"
                "static void avd_init(struct selinux_policy *policy, struct av_decision *avd)",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "static int sidtab_entry_to_string(struct policydb *p, struct sidtab *sidtab, struct sidtab_entry *entry,\n"
                "                                  char **scontext, u32 *scontext_len)\n"
                "{\n"
                "    int rc = sidtab_sid2str_get(sidtab, entry, scontext, scontext_len);\n\n"
                "    if (rc != -ENOENT)\n"
                "        return rc;\n\n"
                "    rc = context_struct_to_string(p, &entry->context, scontext, scontext_len);\n"
                "    if (!rc && scontext)\n"
                "        sidtab_sid2str_put(sidtab, entry, *scontext, *scontext_len);\n"
                "    return rc;\n"
                "}\n\n"
                "static int security_sid_to_context_with_policy(ksu_selinux_policy_t *policy, u32 sid, char **scontext,\n"
                "                                               u32 *scontext_len)\n"
                "{\n"
                "    struct policydb *policydb;\n"
                "    struct sidtab *sidtab;\n"
                "    struct sidtab_entry *entry;\n"
                "    int rc = 0;\n\n"
                "    if (scontext)\n"
                "        *scontext = NULL;\n"
                "    *scontext_len = 0;\n\n"
                "    policydb = &policy->policydb;\n"
                "    sidtab = policy->sidtab;\n\n"
                "    entry = sidtab_search_entry(sidtab, sid);\n"
                "    if (!entry) {\n"
                "        pr_err(\"SELinux: %s:  unrecognized SID %d\\n\", __func__, sid);\n"
                "        rc = -EINVAL;\n"
                "        goto out_unlock;\n"
                "    }\n\n"
                "    rc = sidtab_entry_to_string(policydb, sidtab, entry, scontext, scontext_len);\n\n"
                "out_unlock:\n"
                "    return rc;\n"
                "}\n"
                "#else\n"
                "static int security_sid_to_context_with_policy(ksu_selinux_policy_t *policy, u32 sid, char **scontext,\n"
                "                                               u32 *scontext_len)\n"
                "{\n"
                "    struct policydb *policydb;\n"
                "    struct sidtab *sidtab;\n"
                "    struct context *context;\n\n"
                "    if (scontext)\n"
                "        *scontext = NULL;\n"
                "    *scontext_len = 0;\n\n"
                "    if (!policy)\n"
                "        return -EINVAL;\n\n"
                "    policydb = policy->policydb;\n"
                "    sidtab = policy->sidtab;\n"
                "    context = sidtab_search(sidtab, sid);\n"
                "    if (!context) {\n"
                "        pr_err(\"SELinux: %s:  unrecognized SID %d\\n\", __func__, sid);\n"
                "        return -EINVAL;\n"
                "    }\n"
                "    return context_struct_to_string(policydb, context, scontext, scontext_len);\n"
                "}\n"
                "#endif\n\n"
                "static void avd_init(ksu_selinux_policy_t *policy, struct av_decision *avd)",
                "FinaSU selinux_hide.c security_sid_to_context_with_policy and avd_init < 5.10",
            ),
            (
                "    source = policydb->type_val_to_struct[scontext->type - 1];\n"
                "    BUG_ON(!source);\n\n"
                "    if (!source->bounds)\n"
                "        return;\n\n"
                "    target = policydb->type_val_to_struct[tcontext->type - 1];",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "    source = policydb->type_val_to_struct[scontext->type - 1];\n"
                "#else\n"
                "    source = flex_array_get_ptr(policydb->type_val_to_struct_array, scontext->type - 1);\n"
                "#endif\n"
                "    BUG_ON(!source);\n\n"
                "    if (!source->bounds)\n"
                "        return;\n\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "    target = policydb->type_val_to_struct[tcontext->type - 1];\n"
                "#else\n"
                "    target = flex_array_get_ptr(policydb->type_val_to_struct_array, tcontext->type - 1);\n"
                "#endif",
                "FinaSU selinux_hide.c type_attribute_bounds_av flex_array < 5.1",
            ),
            (
                "    sattr = &policydb->type_attr_map_array[scontext->type - 1];\n"
                "    tattr = &policydb->type_attr_map_array[tcontext->type - 1];",
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n"
                "    sattr = &policydb->type_attr_map_array[scontext->type - 1];\n"
                "    tattr = &policydb->type_attr_map_array[tcontext->type - 1];\n"
                "#else\n"
                "    sattr = flex_array_get(policydb->type_attr_map_array, scontext->type - 1);\n"
                "    tattr = flex_array_get(policydb->type_attr_map_array, tcontext->type - 1);\n"
                "    BUG_ON(!sattr || !tattr);\n"
                "#endif",
                "FinaSU selinux_hide.c context_struct_compute_av flex_array < 5.1",
            ),
            (
                "static void __nocfi security_compute_av_user_with_policy(struct selinux_policy *policy, u32 ssid, u32 tsid, u16 tclass,\n"
                "                                                         struct av_decision *avd)\n"
                "{\n"
                "    struct policydb *policydb;\n"
                "    struct sidtab *sidtab;\n"
                "    struct context *scontext = NULL, *tcontext = NULL;\n\n"
                "    // remove: rcu lock\n"
                "    avd_init(policy, avd);\n"
                "    // remove: if (!selinux_initialized())\n\n"
                "    policydb = &policy->policydb;\n"
                "    sidtab = policy->sidtab;",
                "static void __nocfi security_compute_av_user_with_policy(ksu_selinux_policy_t *policy, u32 ssid, u32 tsid, u16 tclass,\n"
                "                                                         struct av_decision *avd)\n"
                "{\n"
                "    struct policydb *policydb;\n"
                "    struct sidtab *sidtab;\n"
                "    struct context *scontext = NULL, *tcontext = NULL;\n\n"
                "    avd_init(policy, avd);\n"
                "    if (!policy)\n"
                "        goto out;\n\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n"
                "    policydb = &policy->policydb;\n"
                "#else\n"
                "    policydb = policy->policydb;\n"
                "#endif\n"
                "    sidtab = policy->sidtab;",
                "FinaSU selinux_hide.c security_compute_av_user_with_policy < 5.10",
            ),
        ],
    )


def _patch_seccomp_reboot_compat(root: pathlib.Path) -> None:
    """Backport per-task __NR_reboot seccomp bypass for FinaSU on Linux < 5.11."""
    seccomp_h = pathlib.Path("include/linux/seccomp.h")
    seccomp_c = pathlib.Path("kernel/seccomp.c")
    if seccomp_h.is_file():
        print("-> Patching include/linux/seccomp.h for FinaSU __NR_reboot seccomp compat...")
        _patch_file(
            seccomp_h,
            [
                (
                    "struct seccomp {\n"
                    "\tint mode;\n"
                    "\tstruct seccomp_filter *filter;\n"
                    "\tatomic_t filter_count;\n"
                    "};",
                    "struct seccomp {\n"
                    "\tint mode;\n"
                    "\tstruct seccomp_filter *filter;\n"
                    "\tatomic_t filter_count;\n"
                    "#ifdef CONFIG_KSU\n"
                    "\tbool ksu_allow_reboot;\n"
                    "#endif\n"
                    "};\n\n"
                    "#ifdef CONFIG_KSU\n"
                    "extern void ksu_seccomp_clear_cache(struct seccomp_filter *filter, int nr);\n"
                    "extern void ksu_seccomp_allow_cache(struct seccomp_filter *filter, int nr);\n"
                    "#endif",
                    "include/linux/seccomp.h add ksu_allow_reboot",
                ),
            ],
        )

    if seccomp_c.is_file():
        print("-> Patching kernel/seccomp.c for FinaSU __NR_reboot seccomp compat...")
        _patch_file(
            seccomp_c,
            [
                (
                    "#include <linux/seccomp.h>",
                    "#include <linux/seccomp.h>\n"
                    "#ifdef CONFIG_KSU\n"
                    "#include <linux/export.h>\n"
                    "#endif",
                    "kernel/seccomp.c include export.h for CONFIG_KSU",
                ),
                (
                    "struct seccomp_filter {\n"
                    "\trefcount_t usage;\n"
                    "\tbool log;\n"
                    "\tstruct seccomp_filter *prev;\n"
                    "\tstruct bpf_prog *prog;\n"
                    "};",
                    "struct seccomp_filter {\n"
                    "\trefcount_t usage;\n"
                    "\tbool log;\n"
                    "#ifdef CONFIG_KSU\n"
                    "\tbool ksu_allow_reboot;\n"
                    "#endif\n"
                    "\tstruct seccomp_filter *prev;\n"
                    "\tstruct bpf_prog *prog;\n"
                    "};",
                    "kernel/seccomp.c add ksu_allow_reboot to seccomp_filter",
                ),
                (
                    "\trmb();\n\n"
                    "\tfilter_ret = seccomp_run_filters(sd, &match);",
                    "\trmb();\n\n"
                    "#ifdef CONFIG_KSU\n"
                    "\tif (unlikely(!in_compat_syscall() && this_syscall == __NR_reboot &&\n"
                    "\t\t     (READ_ONCE(current->seccomp.ksu_allow_reboot) ||\n"
                    "\t\t      (current->seccomp.filter &&\n"
                    "\t\t       READ_ONCE(current->seccomp.filter->ksu_allow_reboot)))))\n"
                    "\t\treturn 0;\n"
                    "#endif\n\n"
                    "\tfilter_ret = seccomp_run_filters(sd, &match);",
                    "kernel/seccomp.c allow __NR_reboot for KSU-authorized tasks",
                ),
                (
                    "device_initcall(seccomp_sysctl_init)\n\n"
                    "#endif /* CONFIG_SYSCTL */",
                    "device_initcall(seccomp_sysctl_init)\n\n"
                    "#endif /* CONFIG_SYSCTL */\n\n"
                    "#ifdef CONFIG_KSU\n"
                    "void ksu_seccomp_clear_cache(struct seccomp_filter *filter, int nr)\n"
                    "{\n"
                    "\tif (nr != __NR_reboot)\n"
                    "\t\treturn;\n"
                    "\tif (!filter || filter == current->seccomp.filter)\n"
                    "\t\tWRITE_ONCE(current->seccomp.ksu_allow_reboot, false);\n"
                    "#ifdef CONFIG_SECCOMP_FILTER\n"
                    "\tif (filter && filter != current->seccomp.filter)\n"
                    "\t\tWRITE_ONCE(filter->ksu_allow_reboot, false);\n"
                    "#endif\n"
                    "}\n"
                    "EXPORT_SYMBOL_GPL(ksu_seccomp_clear_cache);\n\n"
                    "void ksu_seccomp_allow_cache(struct seccomp_filter *filter, int nr)\n"
                    "{\n"
                    "\tif (nr != __NR_reboot)\n"
                    "\t\treturn;\n"
                    "\tif (!filter || filter == current->seccomp.filter)\n"
                    "\t\tWRITE_ONCE(current->seccomp.ksu_allow_reboot, true);\n"
                    "#ifdef CONFIG_SECCOMP_FILTER\n"
                    "\tif (filter && filter != current->seccomp.filter)\n"
                    "\t\tWRITE_ONCE(filter->ksu_allow_reboot, true);\n"
                    "#endif\n"
                    "}\n"
                    "EXPORT_SYMBOL_GPL(ksu_seccomp_allow_cache);\n"
                    "#endif",
                    "kernel/seccomp.c export ksu_seccomp_allow_cache / clear_cache",
                ),
            ],
        )

    _patch_file(
        root / "hook/setuid_hook.c",
        [
            (
                "    if (ksu_is_allow_uid_for_current(new_uid)) {\n"
                "        if (current->seccomp.mode == SECCOMP_MODE_FILTER && current->seccomp.filter) {\n"
                "            spin_lock_irq(&current->sighand->siglock);\n"
                "            ksu_seccomp_allow_cache(current->seccomp.filter, __NR_reboot);\n"
                "            spin_unlock_irq(&current->sighand->siglock);\n"
                "        }\n"
                "        return;\n"
                "    }",
                "    if (ksu_is_allow_uid_for_current(new_uid)) {\n"
                "#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 11, 0)\n"
                "        spin_lock_irq(&current->sighand->siglock);\n"
                "        ksu_seccomp_allow_cache(current->seccomp.filter, __NR_reboot);\n"
                "        spin_unlock_irq(&current->sighand->siglock);\n"
                "#else\n"
                "        if (current->seccomp.mode == SECCOMP_MODE_FILTER && current->seccomp.filter) {\n"
                "            spin_lock_irq(&current->sighand->siglock);\n"
                "            ksu_seccomp_allow_cache(current->seccomp.filter, __NR_reboot);\n"
                "            spin_unlock_irq(&current->sighand->siglock);\n"
                "        }\n"
                "#endif\n"
                "        return;\n"
                "    }",
                "FinaSU setuid_hook.c set ksu_allow_reboot even before seccomp filter attach on < 5.11",
            ),
        ],
    )


def patch_finasu() -> None:
    """Apply FinaSU Linux 4.14 compatibility and fs/exec.c preinit patches."""
    patch_exec_preinit()

    finasu_root = pathlib.Path("FinaSU/kernel")
    if not finasu_root.is_dir():
        print("-> FinaSU/kernel not present; skipping FinaSU 4.14 compatibility patches")
        return

    print("-> Patching FinaSU/kernel for Linux 4.14 (tbyool sm6150)...")
    _patch_seccomp_reboot_compat(finasu_root)
    _patch_kconfig_and_core(finasu_root)
    _patch_hooks_and_headers(finasu_root)
    _patch_fs_and_taskwork(finasu_root)
    _patch_selinux_legacy(finasu_root)
