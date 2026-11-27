#!/usr/bin/env python3
"""Apply targeted upstream C source fixes before configuring and compiling."""

import pathlib
import re
import sys


def patch_zram_sysctl() -> None:
    """Add missing {} sentinel terminator to zram_sysctl_table in zram_drv.c."""
    zram_path = pathlib.Path("drivers/block/zram/zram_drv.c")
    if not zram_path.is_file():
        print(f"ERROR: {zram_path} not found", file=sys.stderr)
        sys.exit(1)

    text = zram_path.read_text(encoding="utf-8")
    already_re = re.compile(
        r"static struct ctl_table zram_sysctl_table\[\]\s*=\s*\{[^;]*\{\s*\}\s*,?\s*\};",
        re.DOTALL,
    )
    if already_re.search(text):
        print("-> zram_sysctl_table already has {} sentinel; skipping")
        return

    pattern = re.compile(
        r"(static struct ctl_table zram_sysctl_table\[\]\s*=\s*\{\s*\{.*?\},\s*)(\};)",
        re.DOTALL,
    )
    patched, count = pattern.subn(r"\1\t{ }\n\2", text, count=1)
    if count != 1:
        print("ERROR: Could not locate zram_sysctl_table in zram_drv.c", file=sys.stderr)
        sys.exit(1)

    zram_path.write_text(patched, encoding="utf-8")
    print("-> Patched drivers/block/zram/zram_drv.c (added {} sentinel to zram_sysctl_table)")


def patch_bakasu_key_permission() -> None:
    """Avoid spamming dmesg when ksu_get_session_keyring(cred) returns NULL."""
    ksu_path = pathlib.Path("KernelSU/kernel/hook/lsm_hooks.c")
    if not ksu_path.is_file():
        print("-> KernelSU/kernel/hook/lsm_hooks.c not present; skipping BakaSU log patch")
        return

    text = ksu_path.read_text(encoding="utf-8")
    guarded = (
        "    init_session_keyring = ksu_get_session_keyring(cred);\n"
        "    if (!init_session_keyring) {\n"
        "        return 0;\n"
        "    }\n"
        '    pr_info("%s: got init_session_keyring, trying install..\\n", __func__);'
    )
    if guarded in text:
        print("-> KernelSU/kernel/hook/lsm_hooks.c already guarded; skipping")
        return

    target = (
        "    init_session_keyring = ksu_get_session_keyring(cred);\n"
        '    pr_info("%s: got init_session_keyring, trying install..\\n", __func__);'
    )
    if target not in text:
        print(
            "ERROR: Could not locate ksu_handle_key_permission log block in KernelSU/kernel/hook/lsm_hooks.c",
            file=sys.stderr,
        )
        sys.exit(1)

    ksu_path.write_text(text.replace(target, guarded, 1), encoding="utf-8")
    print("-> Patched KernelSU/kernel/hook/lsm_hooks.c (guard NULL init_session_keyring)")


def main() -> None:
    print("==> Applying upstream kernel source patches...")
    patch_zram_sysctl()
    patch_bakasu_key_permission()
    print("==> All source patches applied successfully!")


if __name__ == "__main__":
    main()
