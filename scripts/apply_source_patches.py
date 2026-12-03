#!/usr/bin/env python3
"""Apply targeted upstream C source fixes before configuring and compiling."""

import pathlib
import re
import sys


def replace_once(text: str, old: str, new: str, label: str) -> str:
    """Replace `old` with `new` once, skipping if `new` is already present."""
    if new in text:
        print(f"   - {label}: already patched; skipping")
        return text
    count = text.count(old)
    if count != 1:
        print(
            f"ERROR: {label}: expected 1 occurrence of target, found {count}",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"   - {label}: patched")
    return text.replace(old, new, 1)


def replace_optional(text: str, old: str, new: str, label: str) -> str:
    """Replace `old` with `new` if `old` is present, skipping gracefully if not found."""
    if new in text:
        print(f"   - {label}: already patched; skipping")
        return text
    if old not in text:
        print(f"   - {label}: target pattern not present in source; skipping")
        return text
    count = text.count(old)
    if count == 1:
        print(f"   - {label}: patched")
        return text.replace(old, new, 1)
    print(
        f"   - {label}: expected 1 occurrence, found {count}; skipping optional patch"
    )
    return text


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
    target = (
        "    init_session_keyring = ksu_get_session_keyring(cred);\n"
        '    pr_info("%s: got init_session_keyring, trying install..\\n", __func__);'
    )
    guarded = (
        "    init_session_keyring = ksu_get_session_keyring(cred);\n"
        "    if (!init_session_keyring) {\n"
        "        return 0;\n"
        "    }\n"
        '    pr_info("%s: got init_session_keyring, trying install..\\n", __func__);'
    )
    patched = replace_once(text, target, guarded, "BakaSU key_permission NULL guard")
    ksu_path.write_text(patched, encoding="utf-8")


def patch_smb5_charging() -> None:
    """Fix ColorOS thermal over-clamp, add force_fast_charge, and bridge ColorOS 17 smart/limit/bypass charging."""
    smb_path = pathlib.Path("drivers/power/supply/qcom/smb5-lib.c")
    qpnp_path = pathlib.Path("drivers/power/supply/qcom/qpnp-smb5.c")
    for p in (smb_path, qpnp_path):
        if not p.is_file():
            print(f"ERROR: {p} not found", file=sys.stderr)
            sys.exit(1)

    print("-> Patching drivers/power/supply/qcom/smb5-lib.c...")
    smb = smb_path.read_text(encoding="utf-8")

    # 1. Include kobject/sysfs/init for /sys/kernel/fast_charge/force_fast_charge
    smb = replace_once(
        smb,
        "#include <linux/ktime.h>\n#include <linux/gpio.h>",
        "#include <linux/ktime.h>\n#include <linux/gpio.h>\n#include <linux/init.h>\n#include <linux/kobject.h>\n#include <linux/sysfs.h>",
        "smb5-lib includes",
    )

    # 2. USB Force Fast Charge (500mA -> 900mA on SDP)
    smb = replace_once(
        smb,
        "static int set_sdp_current(struct smb_charger *chg, int icl_ua)\n"
        "{\n"
        "\tint rc;\n"
        "\tu8 icl_options;\n"
        "\tconst struct apsd_result *apsd_result = smblib_get_apsd_result(chg);\n"
        "\n"
        "\t/* power source is SDP */",
        "static int force_fast_charge = 1;\n\n"
        "static int set_sdp_current(struct smb_charger *chg, int icl_ua)\n"
        "{\n"
        "\tint rc;\n"
        "\tu8 icl_options;\n"
        "\tconst struct apsd_result *apsd_result = smblib_get_apsd_result(chg);\n"
        "\n"
        "\tif (force_fast_charge > 0 && icl_ua == USBIN_500MA)\n"
        "\t\ticl_ua = USBIN_900MA;\n"
        "\n"
        "\t/* power source is SDP */",
        "smb5-lib force_fast_charge in set_sdp_current",
    )

    # 3. Battery-temperature-gated thermal clamp in smblib_set_prop_system_temp_level
    # Keeps full fast charge below 39.0C while smoothly clamping >=40.5C so gaming/casting stays cool.
    smb = replace_once(
        smb,
        "\tchg->system_temp_level = val->intval;\n\n"
        "\tif (!chg->use_bq_pump) {",
        "\tchg->system_temp_level = val->intval;\n"
        "\tif (batt_temp.intval < 390 && chg->system_temp_level > 2) {\n"
        "\t\tchg->system_temp_level = 2;\n"
        "\t} else if (batt_temp.intval < 405 && chg->system_temp_level > 5) {\n"
        "\t\tchg->system_temp_level = 5;\n"
        "\t} else if (batt_temp.intval >= 435) {\n"
        "\t\tint min_lvl = chg->thermal_levels > 1 ? chg->thermal_levels - 1 : 0;\n"
        "\t\tif (chg->system_temp_level < min_lvl)\n"
        "\t\t\tchg->system_temp_level = min_lvl;\n"
        "\t} else if (batt_temp.intval >= 420) {\n"
        "\t\tint min_lvl = min(13, chg->thermal_levels - 1);\n"
        "\t\tif (chg->system_temp_level < min_lvl)\n"
        "\t\t\tchg->system_temp_level = min_lvl;\n"
        "\t} else if (batt_temp.intval >= 405) {\n"
        "\t\tint min_lvl = min(10, chg->thermal_levels - 1);\n"
        "\t\tif (chg->system_temp_level < min_lvl)\n"
        "\t\t\tchg->system_temp_level = min_lvl;\n"
        "\t}\n\n"
        "\tif (!chg->use_bq_pump) {",
        "smb5-lib balanced warm <43.5C batt_temp-gated thermal clamp",
    )

    # 3b. Sync BQ_INPUT_SUSPEND with CHG_DISABLE so LN8000 33W charge pump stops on bypass/limit/smart-pause
    smb = replace_once(
        smb,
        "int smblib_get_prop_battery_bq_input_suspend(struct smb_charger *chg,\n"
        "\t\t\t\t\tunion power_supply_propval *val)\n"
        "{\n"
        "\tval->intval = chg->bq_input_suspend;\n"
        "\treturn 0;\n"
        "}",
        "int smblib_get_prop_battery_bq_input_suspend(struct smb_charger *chg,\n"
        "\t\t\t\t\tunion power_supply_propval *val)\n"
        "{\n"
        "\tval->intval = chg->bq_input_suspend ||\n"
        "\t\t(chg->chg_disable_votable &&\n"
        "\t\t get_effective_result(chg->chg_disable_votable));\n"
        "\treturn 0;\n"
        "}",
        "smb5-lib sync bq_input_suspend with chg_disable_votable",
    )

    # 4. /sys/kernel/fast_charge/force_fast_charge sysfs interface
    sysfs_marker = "late_initcall(cos17_fastchg_init);"
    if sysfs_marker in smb:
        print("   - smb5-lib /sys/kernel/fast_charge sysfs: already patched; skipping")
    else:
        sysfs_block = (
            "\n\nstatic ssize_t force_fast_charge_show(struct kobject *kobj,\n"
            "\t\tstruct kobj_attribute *attr, char *buf)\n"
            "{\n"
            '\treturn scnprintf(buf, PAGE_SIZE, "%d\\n", force_fast_charge);\n'
            "}\n\n"
            "static ssize_t force_fast_charge_store(struct kobject *kobj,\n"
            "\t\tstruct kobj_attribute *attr, const char *buf, size_t count)\n"
            "{\n"
            "\tint val;\n\n"
            "\tif (kstrtoint(buf, 10, &val) == 0 && (val == 0 || val == 1))\n"
            "\t\tforce_fast_charge = val;\n\n"
            "\treturn count;\n"
            "}\n\n"
            "static struct kobj_attribute force_fast_charge_attr =\n"
            "\t__ATTR(force_fast_charge, 0664, force_fast_charge_show, force_fast_charge_store);\n\n"
            "static struct attribute *fast_charge_attrs[] = {\n"
            "\t&force_fast_charge_attr.attr,\n"
            "\tNULL,\n"
            "};\n\n"
            "static struct attribute_group fast_charge_attr_group = {\n"
            "\t.attrs = fast_charge_attrs,\n"
            "};\n\n"
            "static int __init cos17_fastchg_init(void)\n"
            "{\n"
            "\tstruct kobject *fast_charge_kobj;\n\n"
            '\tfast_charge_kobj = kobject_create_and_add("fast_charge", kernel_kobj);\n'
            "\tif (!fast_charge_kobj)\n"
            "\t\treturn -ENOMEM;\n\n"
            "\tif (sysfs_create_group(fast_charge_kobj, &fast_charge_attr_group))\n"
            "\t\tkobject_put(fast_charge_kobj);\n\n"
            "\treturn 0;\n"
            "}\n"
            "late_initcall(cos17_fastchg_init);\n"
        )
        smb = smb.rstrip() + sysfs_block
        print("   - smb5-lib /sys/kernel/fast_charge sysfs: patched")

    # 5. /sys/class/oplus_chg/battery/* bridge for ColorOS 17 Smart Charging, Custom Limit & Bypass Charging
    oplus_marker = "late_initcall(cos17_oplus_chg_init);"
    if oplus_marker in smb:
        print("   - smb5-lib /sys/class/oplus_chg/battery bridge: already patched; skipping")
    else:
        oplus_block = (
            "\n\nstatic int oplus_mmi_charging_enable = 1;\n"
            "static int oplus_stop_charging_enable;\n"
            "static int oplus_cool_down;\n"
            "static int oplus_bcc_current;\n"
            "extern int oplus_bypass_chg_enable;\n"
            "extern int oplus_bypass_threshold;\n"
            "extern int oplus_bypass_active;\n"
            "int oplus_bypass_chg_enable;\n"
            "int oplus_bypass_threshold = 80;\n"
            "int oplus_bypass_active;\n\n"
            "static void cos17_notify_batt_psy(void)\n"
            "{\n"
            '\tstruct power_supply *batt_psy = power_supply_get_by_name("battery");\n\n'
            "\tif (batt_psy) {\n"
            "\t\tpower_supply_changed(batt_psy);\n"
            "\t\tpower_supply_put(batt_psy);\n"
            "\t}\n"
            "}\n\n"
            "static void cos17_vote_chg_stop(const char *voter, bool stop)\n"
            "{\n"
            '\tstruct votable *chg_dis = find_votable("CHG_DISABLE");\n'
            '\tstruct votable *cp_dis = find_votable("CP_DISABLE");\n\n'
            "\tif (chg_dis)\n"
            "\t\tvote(chg_dis, voter, stop, 0);\n"
            "\tif (cp_dis)\n"
            "\t\tvote(cp_dis, voter, stop, 0);\n"
            "\tcos17_notify_batt_psy();\n"
            "}\n\n"
            "static ssize_t mmi_charging_enable_show(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, char *buf)\n"
            "{\n"
            '\treturn scnprintf(buf, PAGE_SIZE, "%d\\n", oplus_mmi_charging_enable);\n'
            "}\n\n"
            "static ssize_t mmi_charging_enable_store(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, const char *buf, size_t count)\n"
            "{\n"
            "\tint val;\n\n"
            "\tif (kstrtoint(buf, 10, &val) == 0) {\n"
            "\t\toplus_mmi_charging_enable = !!val;\n"
            '\t\tcos17_vote_chg_stop("OPLUS_MMI_VOTER", !oplus_mmi_charging_enable);\n'
            "\t}\n"
            "\treturn count;\n"
            "}\n"
            "static DEVICE_ATTR(mmi_charging_enable, 0664,\n"
            "\t\tmmi_charging_enable_show, mmi_charging_enable_store);\n\n"
            "static ssize_t stop_charging_enable_show(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, char *buf)\n"
            "{\n"
            '\treturn scnprintf(buf, PAGE_SIZE, "%d\\n", oplus_stop_charging_enable);\n'
            "}\n\n"
            "static ssize_t stop_charging_enable_store(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, const char *buf, size_t count)\n"
            "{\n"
            "\tint val;\n\n"
            "\tif (kstrtoint(buf, 10, &val) == 0) {\n"
            "\t\toplus_stop_charging_enable = !!val;\n"
            '\t\tcos17_vote_chg_stop("OPLUS_STOP_VOTER", !!oplus_stop_charging_enable);\n'
            "\t}\n"
            "\treturn count;\n"
            "}\n"
            "static DEVICE_ATTR(stop_charging_enable, 0664,\n"
            "\t\tstop_charging_enable_show, stop_charging_enable_store);\n\n"
            "static ssize_t cool_down_show(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, char *buf)\n"
            "{\n"
            '\treturn scnprintf(buf, PAGE_SIZE, "%d\\n", oplus_cool_down);\n'
            "}\n\n"
            "static ssize_t cool_down_store(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, const char *buf, size_t count)\n"
            "{\n"
            "\tint val;\n\n"
            "\tif (kstrtoint(buf, 10, &val) == 0 && val >= 0) {\n"
            '\t\tstruct votable *fcc = find_votable("FCC");\n\n'
            "\t\toplus_cool_down = val;\n"
            "\t\tif (fcc) {\n"
            "\t\t\tif (val <= 10) {\n"
            '\t\t\t\tvote(fcc, "OPLUS_COOLDOWN_VOTER", false, 0);\n'
            "\t\t\t} else {\n"
            "\t\t\t\tint ua = val <= 20 ? 3000000 : 2000000;\n"
            '\t\t\t\tvote(fcc, "OPLUS_COOLDOWN_VOTER", true, ua);\n'
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\tcos17_notify_batt_psy();\n"
            "\t}\n"
            "\treturn count;\n"
            "}\n"
            "static DEVICE_ATTR(cool_down, 0664, cool_down_show, cool_down_store);\n\n"
            "static ssize_t bcc_current_show(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, char *buf)\n"
            "{\n"
            '\treturn scnprintf(buf, PAGE_SIZE, "%d\\n", oplus_bcc_current);\n'
            "}\n\n"
            "static ssize_t bcc_current_store(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, const char *buf, size_t count)\n"
            "{\n"
            "\tint val;\n\n"
            "\tif (kstrtoint(buf, 10, &val) == 0 && val >= 0) {\n"
            '\t\tstruct votable *fcc = find_votable("FCC");\n\n'
            "\t\toplus_bcc_current = val;\n"
            "\t\tif (fcc) {\n"
            "\t\t\tif (val == 0) {\n"
            '\t\t\t\tvote(fcc, "OPLUS_BCC_VOTER", false, 0);\n'
            "\t\t\t} else {\n"
            "\t\t\t\tint ua = (val < 500 ? 500 : val) * 1000;\n"
            '\t\t\t\tvote(fcc, "OPLUS_BCC_VOTER", true, ua);\n'
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\tcos17_notify_batt_psy();\n"
            "\t}\n"
            "\treturn count;\n"
            "}\n"
            "static DEVICE_ATTR(bcc_current, 0664, bcc_current_show, bcc_current_store);\n\n"
            "static ssize_t bypass_chg_enable_show(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, char *buf)\n"
            "{\n"
            '\treturn scnprintf(buf, PAGE_SIZE, "%d\\n", oplus_bypass_chg_enable);\n'
            "}\n\n"
            "static ssize_t bypass_chg_enable_store(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, const char *buf, size_t count)\n"
            "{\n"
            "\tint val;\n\n"
            "\tif (kstrtoint(buf, 10, &val) == 0 && (val >= 0 && val <= 2)) {\n"
            "\t\toplus_bypass_chg_enable = val;\n"
            "\t\tif (val == 0)\n"
            "\t\t\toplus_bypass_active = 0;\n"
            "\t\tcos17_notify_batt_psy();\n"
            "\t}\n"
            "\treturn count;\n"
            "}\n"
            "static DEVICE_ATTR(bypass_chg_enable, 0664,\n"
            "\t\tbypass_chg_enable_show, bypass_chg_enable_store);\n\n"
            "static ssize_t bypass_threshold_show(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, char *buf)\n"
            "{\n"
            '\treturn scnprintf(buf, PAGE_SIZE, "%d\\n", oplus_bypass_threshold);\n'
            "}\n\n"
            "static ssize_t bypass_threshold_store(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, const char *buf, size_t count)\n"
            "{\n"
            "\tint val;\n\n"
            "\tif (kstrtoint(buf, 10, &val) == 0 && val >= 20 && val <= 100) {\n"
            "\t\toplus_bypass_threshold = val;\n"
            "\t\tcos17_notify_batt_psy();\n"
            "\t}\n"
            "\treturn count;\n"
            "}\n"
            "static DEVICE_ATTR(bypass_threshold, 0664,\n"
            "\t\tbypass_threshold_show, bypass_threshold_store);\n\n"
            "static ssize_t bypass_status_show(struct device *dev,\n"
            "\t\tstruct device_attribute *attr, char *buf)\n"
            "{\n"
            '\treturn scnprintf(buf, PAGE_SIZE, "%d\\n", oplus_bypass_active);\n'
            "}\n"
            "static DEVICE_ATTR(bypass_status, 0444, bypass_status_show, NULL);\n\n"
            "static struct attribute *oplus_batt_attrs[] = {\n"
            "\t&dev_attr_mmi_charging_enable.attr,\n"
            "\t&dev_attr_stop_charging_enable.attr,\n"
            "\t&dev_attr_cool_down.attr,\n"
            "\t&dev_attr_bcc_current.attr,\n"
            "\t&dev_attr_bypass_chg_enable.attr,\n"
            "\t&dev_attr_bypass_threshold.attr,\n"
            "\t&dev_attr_bypass_status.attr,\n"
            "\tNULL,\n"
            "};\n\n"
            "static const struct attribute_group oplus_batt_group = {\n"
            "\t.attrs = oplus_batt_attrs,\n"
            "};\n\n"
            "static const struct attribute_group *oplus_batt_groups[] = {\n"
            "\t&oplus_batt_group,\n"
            "\tNULL,\n"
            "};\n\n"
            "static int __init cos17_oplus_chg_init(void)\n"
            "{\n"
            "\tstruct class *oplus_chg_class;\n"
            "\tstruct device *oplus_batt_dev;\n\n"
            '\toplus_chg_class = class_create(THIS_MODULE, "oplus_chg");\n'
            "\tif (IS_ERR(oplus_chg_class))\n"
            "\t\treturn PTR_ERR(oplus_chg_class);\n\n"
            "\toplus_batt_dev = device_create_with_groups(oplus_chg_class, NULL, 0,\n"
            '\t\t\tNULL, oplus_batt_groups, "battery");\n'
            "\tif (IS_ERR(oplus_batt_dev)) {\n"
            "\t\tclass_destroy(oplus_chg_class);\n"
            "\t\treturn PTR_ERR(oplus_batt_dev);\n"
            "\t}\n"
            "\treturn 0;\n"
            "}\n"
            "late_initcall(cos17_oplus_chg_init);\n"
        )
        smb = smb.rstrip() + oplus_block
        print("   - smb5-lib /sys/class/oplus_chg/battery bridge: patched")

    smb_path.write_text(smb, encoding="utf-8")

    print("-> Patching drivers/power/supply/qcom/qpnp-smb5.c...")
    qpnp = qpnp_path.read_text(encoding="utf-8")
    qpnp = replace_once(
        qpnp,
        "disable_thermal, disable_thermal, bool, 0600",
        "disable_thermal, disable_thermal, bool, 0644",
        "qpnp-smb5 disable_thermal 0644",
    )
    qpnp = replace_once(
        qpnp,
        "\tcase POWER_SUPPLY_PROP_CHARGING_ENABLED:\n"
        "\t\tvote(chg->chg_disable_votable, USER_VOTER, !!!val->intval, 0);\n"
        "\t\tbreak;",
        "\tcase POWER_SUPPLY_PROP_CHARGING_ENABLED:\n"
        "\t\tvote(chg->chg_disable_votable, USER_VOTER, !!!val->intval, 0);\n"
        "\t\tpower_supply_changed(chg->batt_psy);\n"
        "\t\tbreak;",
        "qpnp-smb5 notify batt_psy on charging_enabled change",
    )
    qpnp_path.write_text(qpnp, encoding="utf-8")


def patch_ln8000_charger() -> None:
    """Fix LN8000 uevent (-EINVAL), standby fault=0x5, and 100ms dmesg spam."""
    ln_path = pathlib.Path("drivers/power/supply/ti/ln8000_charger.c")
    if not ln_path.is_file():
        print(f"ERROR: {ln_path} not found", file=sys.stderr)
        sys.exit(1)

    print("-> Patching drivers/power/supply/ti/ln8000_charger.c...")
    ln = ln_path.read_text(encoding="utf-8")

    # 1. Handle POWER_SUPPLY_PROP_TI_SET_BUS_PROTECTION_FOR_QC3 in get_property
    ln = replace_once(
        ln,
        "    case POWER_SUPPLY_PROP_MODEL_NAME:\n"
        '        val->strval = "bq2597x-standalone";\n'
        "        break;",
        "    case POWER_SUPPLY_PROP_TI_SET_BUS_PROTECTION_FOR_QC3:\n"
        "        val->intval = 0;\n"
        "        break;\n"
        "    case POWER_SUPPLY_PROP_MODEL_NAME:\n"
        '        val->strval = "bq2597x-standalone";\n'
        "        break;",
        "ln8000 get_property TI_SET_BUS_PROTECTION_FOR_QC3",
    )

    # 2. Avoid spurious fault=0x5 while standby
    ln = replace_once(
        ln,
        "    if (info->volt_qual == 0) {\n"
        "        fault  |= ((1 << BAT_OVP_FAULT_SHIFT) | \n"
        "                   (1 << BUS_OVP_FAULT_SHIFT));\n"
        "    }",
        "    if (info->volt_qual == 0 && info->chg_en) {\n"
        "        fault  |= ((1 << BAT_OVP_FAULT_SHIFT) | \n"
        "                   (1 << BUS_OVP_FAULT_SHIFT));\n"
        "    }",
        "ln8000 standby volt_qual fault guard",
    )

    # 3. Demote 100ms polling ln_info calls to ln_dbg
    ln = replace_once(
        ln,
        '    ln_info("adc_vin=%d(th=%d), adc_iin=%d(th=%d), adc_vbat=%d(th=%d), v_offset=%d\\n",',
        '    ln_dbg("adc_vin=%d(th=%d), adc_iin=%d(th=%d), adc_vbat=%d(th=%d), v_offset=%d\\n",',
        "ln8000 silence adc polling log",
    )
    ln = replace_once(
        ln,
        '    ln_info("st:0x%x:0x%x:0x%x:0x%x alarm=0x%x\\n", val[0], val[1], val[2], val[3], alarm);',
        '    ln_dbg("st:0x%x:0x%x:0x%x:0x%x alarm=0x%x\\n", val[0], val[1], val[2], val[3], alarm);',
        "ln8000 silence st/alarm polling log",
    )
    ln = replace_once(
        ln,
        '        ln_info("fault=0x%x\\n", fault);',
        '        ln_dbg("fault=0x%x\\n", fault);',
        "ln8000 silence fault polling log",
    )
    ln = replace_once(
        ln,
        '        ln_info("ti_die_temperature: adc_tdie=%d\\n", val->intval);',
        '        ln_dbg("ti_die_temperature: adc_tdie=%d\\n", val->intval);',
        "ln8000 silence die_temp polling log",
    )

    ln_path.write_text(ln, encoding="utf-8")


def patch_pd_policy_manager() -> None:
    """Lower JEITA warm threshold to 44.0C (keep >90% CP cutoff) and silence 100ms dmesg spam."""
    pd_h_path = pathlib.Path("drivers/power/supply/ti/pd_policy_manager.h")
    pd_path = pathlib.Path("drivers/power/supply/ti/pd_policy_manager.c")
    for p in (pd_h_path, pd_path):
        if not p.is_file():
            print(f"ERROR: {p} not found", file=sys.stderr)
            sys.exit(1)

    print("-> Patching drivers/power/supply/ti/pd_policy_manager.h...")
    pd_h = pd_h_path.read_text(encoding="utf-8")
    pd_h = replace_once(
        pd_h,
        "#ifdef CONFIG_K6_CHARGE\n"
        "#define JEITA_WARM_THR\t\t\t480\n"
        "#define JEITA_COOL_THR\t\t\t100\n"
        "#define JEITA_BYPASS_WARM_THR\t\t480\n"
        "#define JEITA_BYPASS_COOL_THR\t\t100\n"
        "#else\n"
        "#define JEITA_WARM_THR\t\t\t480\n"
        "#define JEITA_COOL_THR\t\t\t100\n"
        "#define JEITA_BYPASS_WARM_THR\t\t480\n"
        "#define JEITA_BYPASS_COOL_THR\t\t100\n"
        "#endif",
        "#ifdef CONFIG_K6_CHARGE\n"
        "#define JEITA_WARM_THR\t\t\t440\n"
        "#define JEITA_COOL_THR\t\t\t100\n"
        "#define JEITA_BYPASS_WARM_THR\t\t440\n"
        "#define JEITA_BYPASS_COOL_THR\t\t100\n"
        "#else\n"
        "#define JEITA_WARM_THR\t\t\t440\n"
        "#define JEITA_COOL_THR\t\t\t100\n"
        "#define JEITA_BYPASS_WARM_THR\t\t440\n"
        "#define JEITA_BYPASS_COOL_THR\t\t100\n"
        "#endif",
        "pd_policy_manager.h lower JEITA warm threshold to 44.0C",
    )
    pd_h_path.write_text(pd_h, encoding="utf-8")

    print("-> Patching drivers/power/supply/ti/pd_policy_manager.c...")
    pd = pd_path.read_text(encoding="utf-8")

    # Demote high-frequency 100ms polling pr_info logs to pr_debug
    spam_replacements = [
        (
            '\tpr_info("battery capacity is : %d\\n", pval.intval);',
            '\tpr_debug("battery capacity is : %d\\n", pval.intval);',
            "pdpm silence capacity log",
        ),
        (
            '\tpr_info("bq_input_suspend: %d\\n", bq_input_suspend);',
            '\tpr_debug("bq_input_suspend: %d\\n", bq_input_suspend);',
            "pdpm silence bq_input_suspend log",
        ),
        (
            '\tbatt_temp = pval.intval;\n'
            '\tpr_info("batt_temp: %d\\n", batt_temp);',
            '\tbatt_temp = pval.intval;\n'
            '\tpr_debug("batt_temp: %d\\n", batt_temp);',
            "pdpm silence batt_temp log",
        ),
        (
            '\tpr_info("warm_thres: %d\\n", warm_thres);\n'
            '\tpr_info("cool_thres: %d\\n", cool_thres);',
            '\tpr_debug("warm_thres: %d\\n", warm_thres);\n'
            '\tpr_debug("cool_thres: %d\\n", cool_thres);',
            "pdpm silence warm/cool thres log",
        ),
        (
            '\t\tpr_info("is_temp_out_fc2_range:%d\\n", pdpm->is_temp_out_fc2_range);',
            '\t\tpr_debug("is_temp_out_fc2_range:%d\\n", pdpm->is_temp_out_fc2_range);',
            "pdpm silence is_temp_out_fc2_range entry log",
        ),
        (
            '\t\t\tpr_info("curr_ibus_lmt:%d\\n", curr_ibus_lmt);',
            '\t\t\tpr_debug("curr_ibus_lmt:%d\\n", curr_ibus_lmt);',
            "pdpm silence curr_ibus_lmt log",
        ),
        (
            '\t\t\tpr_info("thermal too high or batt temp is out of fc2 range, waiting...\\n");',
            '\t\t\tpr_debug("thermal too high or batt temp is out of fc2 range, waiting...\\n");',
            "pdpm silence thermal waiting log",
        ),
        (
            '\tpr_info("%s:pd_bat_volt_lp_lmt=%d, vbatt_now=%d\\n",',
            '\tpr_debug("%s:pd_bat_volt_lp_lmt=%d, vbatt_now=%d\\n",',
            "pdpm silence workfunc vbatt_now log",
        ),
    ]
    for old, new, lbl in spam_replacements:
        pd = replace_once(pd, old, new, lbl)

    pd_path.write_text(pd, encoding="utf-8")


def patch_thermal_sched_cooling() -> None:
    """Fix double schedutil boost, sluggish step-down, GPU slumber, and thermal trip points."""
    su_path = pathlib.Path("kernel/sched/cpufreq_schedutil.c")
    cpufreq_h_path = pathlib.Path("include/linux/sched/cpufreq.h")
    dts_path = pathlib.Path("arch/arm64/boot/dts/qcom/sdmmagpie.dtsi")
    gpu_dts_path = pathlib.Path("arch/arm64/boot/dts/qcom/sdmmagpie-gpu.dtsi")
    th_dts_path = pathlib.Path("arch/arm64/boot/dts/qcom/sdmmagpie-thermal.dtsi")
    for p in (su_path, cpufreq_h_path, dts_path, gpu_dts_path, th_dts_path):
        if not p.is_file():
            print(f"ERROR: {p} not found", file=sys.stderr)
            sys.exit(1)

    print("-> Patching include/linux/sched/cpufreq.h...")
    cpufreq_h = cpufreq_h_path.read_text(encoding="utf-8")
    cpufreq_h = replace_once(
        cpufreq_h,
        "static inline unsigned long map_util_freq(unsigned long util,\n"
        "\t\t\t\t\tunsigned long freq, unsigned long cap)\n"
        "{\n"
        "\treturn (freq + (freq >> 2)) * util / cap;\n"
        "}",
        "static inline unsigned long map_util_freq(unsigned long util,\n"
        "\t\t\t\t\tunsigned long freq, unsigned long cap)\n"
        "{\n"
        "\treturn freq * util / cap;\n"
        "}",
        "cpufreq.h remove redundant 1.25x margin in map_util_freq",
    )
    cpufreq_h_path.write_text(cpufreq_h, encoding="utf-8")

    print("-> Patching kernel/sched/cpufreq_schedutil.c...")
    su = su_path.read_text(encoding="utf-8")
    su = replace_once(
        su,
        "must_update:\n"
        "\tif (sg_policy->next_freq > next_freq &&\n"
        "\t    sg_policy->next_freq != UINT_MAX)\n"
        "\t\tnext_freq = (sg_policy->next_freq + next_freq) >> 1;\n\n"
        "\tsg_policy->next_freq = next_freq;",
        "must_update:\n"
        "\t/* Drop directly to target OPP instead of halving steps */\n"
        "\tsg_policy->next_freq = next_freq;",
        "schedutil direct step-down to target OPP",
    )
    su = replace_once(
        su,
        "\tif (mult_frac(100, freq - h_freq, l_freq - h_freq) < 20)\n"
        "\t\treturn h_freq;",
        "\tif (mult_frac(100, freq - h_freq, l_freq - h_freq) < 45)\n"
        "\t\treturn h_freq;",
        "schedutil closest-OPP rounding <45% hysteresis",
    )
    su = replace_once(
        su,
        "\ttunables->rate_limit_us = 2000;",
        "\ttunables->rate_limit_us = 4000;",
        "schedutil rate_limit_us 4000",
    )
    su = replace_once(
        su,
        "\tif (sg_cpu->iowait_boost) {\n"
        "\t\tsg_cpu->iowait_boost =\n"
        "\t\t\tmin_t(unsigned int, sg_cpu->iowait_boost << 1, SCHED_CAPACITY_SCALE);",
        "\tif (sg_cpu->iowait_boost) {\n"
        "\t\tsg_cpu->iowait_boost =\n"
        "\t\t\tmin_t(unsigned int, sg_cpu->iowait_boost << 1, (SCHED_CAPACITY_SCALE * 3) >> 3);",
        "schedutil cap iowait_boost ceiling to 37.5%",
    )
    su = replace_once(
        su,
        "\t\ttunables->response_time_ms = sugov_calc_freq_response_ms(policy);\n"
        "\t\tsugov_update_big_cluster_response_time(tunables->response_time_ms);",
        "\t\ttunables->response_time_ms = (sugov_calc_freq_response_ms(policy) * 5) >> 2;\n"
        "\t\tsugov_update_big_cluster_response_time(tunables->response_time_ms);",
        "schedutil 1.25x calmer Little/Big response_time_ms",
    )
    su_path.write_text(su, encoding="utf-8")

    print("-> Patching arch/arm64/boot/dts/qcom/sdmmagpie.dtsi...")
    dts = dts_path.read_text(encoding="utf-8")
    dts = replace_once(
        dts,
        "\t\t\t\t1612800\t120\n"
        "\t\t\t\t1708800\t145\n"
        "\t\t\t\t1804800\t175",
        "\t\t\t\t1612800\t120\n"
        "\t\t\t\t1708800\t155\n"
        "\t\t\t\t1804800\t190",
        "sdmmagpie.dtsi raise Little peak-OPP EAS cost to curb 1.8GHz camping",
    )
    dts_path.write_text(dts, encoding="utf-8")

    print("-> Patching arch/arm64/boot/dts/qcom/sdmmagpie-gpu.dtsi...")
    gpu_dts = gpu_dts_path.read_text(encoding="utf-8")
    gpu_dts = replace_once(
        gpu_dts,
        "\tqcom,idle-timeout = <64>;",
        "\tqcom,idle-timeout = <48>;",
        "sdmmagpie-gpu.dtsi idle-timeout 48ms",
    )
    gpu_dts_path.write_text(gpu_dts, encoding="utf-8")

    print("-> Patching arch/arm64/boot/dts/qcom/sdmmagpie-thermal.dtsi...")
    th = th_dts_path.read_text(encoding="utf-8")
    # quiet-therm-step is disabled on sweet dtbo, so tune active gpuss-max-step,
    # cpu-0-max-step, cpu-1-max-step, and per-core step zones with real
    # progressive step_wise frequency caps (< THERMAL_MAX_LIMIT so cpu_cooling
    # invokes lmh_set_max_limit instead of early-return core isolation).
    th = replace_once(
        th,
        "\tgpuss-max-step {\n"
        "\t\tpolling-delay-passive = <10>;\n"
        "\t\tpolling-delay = <100>;\n"
        "\t\tthermal-governor = \"step_wise\";\n"
        "\t\twake-capable-sensor;\n"
        "\t\ttrips {\n"
        "\t\t\tgpu_trip: gpu-trip {\n"
        "\t\t\t\ttemperature = <95000>;\n"
        "\t\t\t\thysteresis = <0>;\n"
        "\t\t\t\ttype = \"passive\";\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t\tcooling-maps {\n"
        "\t\t\tgpu_cdev {\n"
        "\t\t\t\ttrip = <&gpu_trip>;\n"
        "\t\t\t\tcooling-device = <&msm_gpu THERMAL_NO_LIMIT\n"
        "\t\t\t\t\t\t\tTHERMAL_NO_LIMIT>;\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t};",
        "\tgpuss-max-step {\n"
        "\t\tpolling-delay-passive = <250>;\n"
        "\t\tpolling-delay = <1000>;\n"
        "\t\tthermal-governor = \"step_wise\";\n"
        "\t\twake-capable-sensor;\n"
        "\t\ttrips {\n"
        "\t\t\tgpu_trip: gpu-trip {\n"
        "\t\t\t\ttemperature = <58000>;\n"
        "\t\t\t\thysteresis = <3000>;\n"
        "\t\t\t\ttype = \"passive\";\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t\tcooling-maps {\n"
        "\t\t\tgpu_cdev {\n"
        "\t\t\t\ttrip = <&gpu_trip>;\n"
        "\t\t\t\tcooling-device = <&msm_gpu THERMAL_NO_LIMIT\n"
        "\t\t\t\t\t\t\t(THERMAL_MAX_LIMIT - 1)>;\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t};",
        "sdmmagpie-thermal.dtsi gpuss-max-step progressive 58C cooling",
    )
    th = replace_once(
        th,
        "\tcpu-0-max-step {\n"
        "\t\tpolling-delay-passive = <0>;\n"
        "\t\tpolling-delay = <0>;\n"
        "\t\tthermal-governor = \"step_wise\";\n"
        "\t\twake-capable-sensor;\n"
        "\t\ttrips {\n"
        "\t\t\tsilver-trip {\n"
        "\t\t\t\ttemperature = <120000>;\n"
        "\t\t\t\thysteresis = <0>;\n"
        "\t\t\t\ttype = \"passive\";\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t};\n\n"
        "\tcpu-1-max-step {\n"
        "\t\tpolling-delay-passive = <0>;\n"
        "\t\tpolling-delay = <0>;\n"
        "\t\tthermal-governor = \"step_wise\";\n"
        "\t\twake-capable-sensor;\n"
        "\t\ttrips {\n"
        "\t\t\tgold-trip {\n"
        "\t\t\t\ttemperature = <120000>;\n"
        "\t\t\t\thysteresis = <0>;\n"
        "\t\t\t\ttype = \"passive\";\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t};",
        "\tcpu-0-max-step {\n"
        "\t\tpolling-delay-passive = <250>;\n"
        "\t\tpolling-delay = <1000>;\n"
        "\t\tthermal-governor = \"step_wise\";\n"
        "\t\twake-capable-sensor;\n"
        "\t\ttrips {\n"
        "\t\t\tcpu0_max_trip: silver-trip {\n"
        "\t\t\t\ttemperature = <64000>;\n"
        "\t\t\t\thysteresis = <3000>;\n"
        "\t\t\t\ttype = \"passive\";\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t\tcooling-maps {\n"
        "\t\t\tcpu0_max_cdev {\n"
        "\t\t\t\ttrip = <&cpu0_max_trip>;\n"
        "\t\t\t\tcooling-device = <&CPU0 THERMAL_NO_LIMIT\n"
        "\t\t\t\t\t\t\t(THERMAL_MAX_LIMIT - 2)>;\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t};\n\n"
        "\tcpu-1-max-step {\n"
        "\t\tpolling-delay-passive = <250>;\n"
        "\t\tpolling-delay = <1000>;\n"
        "\t\tthermal-governor = \"step_wise\";\n"
        "\t\twake-capable-sensor;\n"
        "\t\ttrips {\n"
        "\t\t\tcpu1_max_trip: gold-trip {\n"
        "\t\t\t\ttemperature = <64000>;\n"
        "\t\t\t\thysteresis = <3000>;\n"
        "\t\t\t\ttype = \"passive\";\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t\tcooling-maps {\n"
        "\t\t\tcpu6_max_cdev {\n"
        "\t\t\t\ttrip = <&cpu1_max_trip>;\n"
        "\t\t\t\tcooling-device = <&CPU6 THERMAL_NO_LIMIT\n"
        "\t\t\t\t\t\t\t(THERMAL_MAX_LIMIT - 3)>;\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t};",
        "sdmmagpie-thermal.dtsi cpu-0/1-max-step progressive 64C LMH-DCVS cooling",
    )
    cpu_step_nodes = [
        ("cpu0_config", "cpu0-config", "CPU0"),
        ("cpu1_config", "cpu1-config", "CPU1"),
        ("cpu2_config", "cpu2-config", "CPU2"),
        ("cpu3_config", "cpu3-config", "CPU3"),
        ("cpu4_config", "cpu4-config", "CPU4"),
        ("cpu5_config", "cpu5-config", "CPU5"),
        ("cpu6_0_config", "cpu6-0-config", "CPU6"),
        ("cpu6_1_config", "cpu6-1-config", "CPU6"),
        ("cpu7_0_config", "cpu7-0-config", "CPU7"),
        ("cpu7_1_config", "cpu7-1-config", "CPU7"),
    ]
    for label, node, cpu_ref in cpu_step_nodes:
        th = replace_once(
            th,
            f"\t\t\t{label}: {node} {{\n"
            "\t\t\t\ttemperature = <110000>;\n"
            "\t\t\t\thysteresis = <10000>;\n"
            "\t\t\t\ttype = \"passive\";\n"
            "\t\t\t};\n"
            "\t\t};\n"
            "\t\tcooling-maps {\n"
            f"\t\t\t{cpu_ref.lower()}_cdev {{\n"
            f"\t\t\t\ttrip = <&{label}>;\n"
            "\t\t\t\tcooling-device =\n"
            f"\t\t\t\t\t<&{cpu_ref} THERMAL_MAX_LIMIT\n"
            "\t\t\t\t\t\tTHERMAL_MAX_LIMIT>;",
            f"\t\t\t{label}: {node} {{\n"
            "\t\t\t\ttemperature = <74000>;\n"
            "\t\t\t\thysteresis = <4000>;\n"
            "\t\t\t\ttype = \"passive\";\n"
            "\t\t\t};\n"
            "\t\t};\n"
            "\t\tcooling-maps {\n"
            f"\t\t\t{cpu_ref.lower()}_cdev {{\n"
            f"\t\t\t\ttrip = <&{label}>;\n"
            "\t\t\t\tcooling-device =\n"
            f"\t\t\t\t\t<&{cpu_ref} THERMAL_NO_LIMIT\n"
            "\t\t\t\t\t\t(THERMAL_MAX_LIMIT - 1)>;",
            f"sdmmagpie-thermal.dtsi {label} 74C progressive cap",
        )
    skin_trips = [
        ("gold_trip", "gold-trip", 50000, 0, 41000, 2000),
        ("skin_gpu_trip", "skin-gpu-trip", 52000, 4000, 42000, 2000),
        ("silver_trip", "silver-trip", 54000, 0, 43000, 2000),
    ]
    for label, node, old_t, old_h, new_t, new_h in skin_trips:
        th = replace_once(
            th,
            f"\t\t\t{label}: {node} {{\n"
            f"\t\t\t\ttemperature = <{old_t}>;\n"
            f"\t\t\t\thysteresis = <{old_h}>;",
            f"\t\t\t{label}: {node} {{\n"
            f"\t\t\t\ttemperature = <{new_t}>;\n"
            f"\t\t\t\thysteresis = <{new_h}>;",
            f"sdmmagpie-thermal.dtsi {label} {new_t // 1000}C",
        )
    batt_trips = [
        ("batt_trip0", "batt-trip0", 43000, 4000, 40000, 2000),
        ("batt_trip1", "batt-trip1", 45000, 2000, 42000, 2000),
        ("batt_trip2", "batt-trip2", 47000, 2000, 44000, 2000),
    ]
    for label, node, old_t, old_h, new_t, new_h in batt_trips:
        th = replace_once(
            th,
            f"\t\t\t{label}: {node} {{\n"
            f"\t\t\t\ttemperature = <{old_t}>;\n"
            f"\t\t\t\thysteresis = <{old_h}>;",
            f"\t\t\t{label}: {node} {{\n"
            f"\t\t\t\ttemperature = <{new_t}>;\n"
            f"\t\t\t\thysteresis = <{new_h}>;",
            f"sdmmagpie-thermal.dtsi {label} {new_t // 1000}C",
        )
    th_dts_path.write_text(th, encoding="utf-8")


def patch_rcu_nohz_compat() -> None:
    """Fix Linux 5.10 RCU backport mismatches when NO_HZ_IDLE and RCU_NOCB_CPU are enabled."""
    tick_h_path = pathlib.Path("include/linux/tick.h")
    tick_int_path = pathlib.Path("kernel/time/tick-internal.h")
    tree_plugin_path = pathlib.Path("kernel/rcu/tree_plugin.h")
    for p in (tick_h_path, tick_int_path, tree_plugin_path):
        if not p.is_file():
            print(f"ERROR: {p} not found", file=sys.stderr)
            sys.exit(1)

    print("-> Patching include/linux/tick.h...")
    tick_h = tick_h_path.read_text(encoding="utf-8")
    tick_h = replace_once(
        tick_h,
        "#ifdef CONFIG_NO_HZ_COMMON\n"
        "extern bool tick_nohz_enabled;\n"
        "extern int tick_nohz_tick_stopped(void);",
        "#ifdef CONFIG_NO_HZ_COMMON\n"
        "extern bool tick_nohz_enabled;\n"
        "extern unsigned long tick_nohz_active;\n"
        "extern int tick_nohz_tick_stopped(void);",
        "tick.h declare tick_nohz_active under CONFIG_NO_HZ_COMMON",
    )
    tick_h = replace_once(
        tick_h,
        "#else /* !CONFIG_NO_HZ_COMMON */\n"
        "#define tick_nohz_enabled (0)\n"
        "static inline int tick_nohz_tick_stopped(void) { return 0; }",
        "#else /* !CONFIG_NO_HZ_COMMON */\n"
        "#define tick_nohz_enabled (0)\n"
        "#define tick_nohz_active (0)\n"
        "static inline int tick_nohz_tick_stopped(void) { return 0; }",
        "tick.h define tick_nohz_active (0) when !CONFIG_NO_HZ_COMMON",
    )
    tick_h_path.write_text(tick_h, encoding="utf-8")

    print("-> Patching kernel/time/tick-internal.h...")
    tick_int = tick_int_path.read_text(encoding="utf-8")
    tick_int = replace_once(
        tick_int,
        "#ifdef CONFIG_NO_HZ_COMMON\n"
        "extern unsigned long tick_nohz_active;\n"
        "extern void timers_update_nohz(void);\n"
        "# ifdef CONFIG_SMP\n"
        "extern struct static_key_false timers_migration_enabled;\n"
        "# endif\n"
        "#else /* CONFIG_NO_HZ_COMMON */\n"
        "static inline void timers_update_nohz(void) { }\n"
        "#define tick_nohz_active (0)\n"
        "#endif",
        "#ifdef CONFIG_NO_HZ_COMMON\n"
        "extern void timers_update_nohz(void);\n"
        "# ifdef CONFIG_SMP\n"
        "extern struct static_key_false timers_migration_enabled;\n"
        "# endif\n"
        "#else /* CONFIG_NO_HZ_COMMON */\n"
        "static inline void timers_update_nohz(void) { }\n"
        "#endif",
        "tick-internal.h deduplicate tick_nohz_active declaration",
    )
    tick_int_path.write_text(tick_int, encoding="utf-8")

    print("-> Patching kernel/rcu/tree_plugin.h...")
    tree_plugin = tree_plugin_path.read_text(encoding="utf-8")
    tree_plugin = replace_once(
        tree_plugin,
        "\t\tcount +=  READ_ONCE(rdp->lazy_len);\n"
        "\t}\n"
        "\n"
        "\treturn count ? count : SHRINK_EMPTY;\n"
        "}",
        "\t\tcount +=  READ_ONCE(rdp->lazy_len);\n"
        "\t}\n"
        "\n"
        "\treturn count;\n"
        "}",
        "tree_plugin.h lazy_rcu_shrink_count return 0 instead of SHRINK_EMPTY",
    )
    tree_plugin_path.write_text(tree_plugin, encoding="utf-8")


def patch_sched_tracepoints() -> None:
    """Fix sched.h tracepoints for backported rq (no cpu_load[]) and scalar util_est."""
    tp_path = pathlib.Path("include/trace/events/sched.h")
    if not tp_path.is_file():
        print(f"ERROR: {tp_path} not found", file=sys.stderr)
        sys.exit(1)

    print("-> Patching include/trace/events/sched.h...")
    tp = tp_path.read_text(encoding="utf-8")

    tp = replace_once(
        tp,
        "\t\t__entry->cpu_load\t= task_rq(p)->cpu_load[0];",
        "\t\t__entry->cpu_load\t= task_rq(p)->cfs.avg.load_avg;",
        "sched.h replace removed rq->cpu_load[0] with cfs.avg.load_avg",
    )
    tp = replace_once(
        tp,
        "\t\t__entry->est_enqueued           = avg->util_est.enqueued;\n"
        "\t\t__entry->est_ewma               = avg->util_est.ewma;",
        "\t\t__entry->est_enqueued           = avg->util_est & ~UTIL_AVG_UNCHANGED;\n"
        "\t\t__entry->est_ewma               = avg->util_est & ~UTIL_AVG_UNCHANGED;",
        "sched.h adapt sched_util_est_task to scalar avg->util_est",
    )
    tp = replace_once(
        tp,
        "\t\t__entry->util_est_enqueued\t= cfs_rq->avg.util_est.enqueued;",
        "\t\t__entry->util_est_enqueued\t= cfs_rq->avg.util_est;",
        "sched.h adapt sched_util_est_cpu to scalar cfs_rq->avg.util_est",
    )

    tp_path.write_text(tp, encoding="utf-8")


def patch_vidc_tracepoints() -> None:
    """Define CREATE_TRACE_POINTS in msm_vidc_debug.c even when CONFIG_DEBUG_KERNEL=n."""
    vidc_path = pathlib.Path("drivers/media/platform/msm/vidc/msm_vidc_debug.c")
    if not vidc_path.is_file():
        print(f"ERROR: {vidc_path} not found", file=sys.stderr)
        sys.exit(1)

    print("-> Patching drivers/media/platform/msm/vidc/msm_vidc_debug.c...")
    vidc = vidc_path.read_text(encoding="utf-8")
    vidc = replace_once(
        vidc,
        "#ifdef CONFIG_DEBUG_KERNEL\n"
        "#define CREATE_TRACE_POINTS\n"
        "#endif\n"
        "#define MAX_SSR_STRING_LEN 10",
        "/* Emit msm_vidc tracepoints even when CONFIG_DEBUG_KERNEL=n */\n"
        "#define CREATE_TRACE_POINTS\n"
        "#define MAX_SSR_STRING_LEN 10",
        "msm_vidc_debug.c always define CREATE_TRACE_POINTS",
    )
    vidc_path.write_text(vidc, encoding="utf-8")


def patch_active_drain() -> None:
    """v7 active-drain fixes: Adreno TZ busy-time scaling and CASS little-core tie-break."""
    tz_path = pathlib.Path("drivers/devfreq/governor_msm_adreno_tz.c")
    cass_path = pathlib.Path("kernel/sched/cass.c")
    for p in (tz_path, cass_path):
        if not p.is_file():
            print(f"ERROR: {p} not found", file=sys.stderr)
            sys.exit(1)

    # busy_time * refresh_rate / 30 reports 2x (60Hz) / 4x (120Hz) GPU load to TZ DCVS,
    # pinning the GPU at 650-800 MHz even on idle launcher. Normalise to 60Hz cadence.
    print("-> Patching drivers/devfreq/governor_msm_adreno_tz.c...")
    tz = tz_path.read_text(encoding="utf-8")
    tz = replace_once(
        tz,
        "\t\tscm_data[2] = priv->bin.busy_time * refresh_rate / 30;\n",
        "\t\tscm_data[2] = (priv->bin.busy_time * refresh_rate) / 60;\n",
        "adreno_tz busy_time scale /60",
    )
    tz_path.write_text(tz, encoding="utf-8")

    # CASS tie-break preferred higher capacity, waking idle big cores (cpu6/7) for
    # light tasks. Prefer the lower-capacity (more efficient) CPU instead.
    print("-> Patching kernel/sched/cass.c...")
    cass = cass_path.read_text(encoding="utf-8")
    cass = replace_once(
        cass,
        "\t/* Prefer the CPU with higher capacity */\n"
        "\tif (cass_cmp(a->cap, b->cap))\n",
        "\t/* Prefer the more energy-efficient (lower capacity) CPU on ties */\n"
        "\tif (cass_cmp(b->cap, a->cap))\n",
        "cass prefer lower capacity on tie",
    )
    cass_path.write_text(cass, encoding="utf-8")

    # Extend Boeffla wakelock blocker default list with safe Qualcomm Wi-Fi RX/control
    # idle wakelocks to lower screen-off standby drain.
    wl_path = pathlib.Path("drivers/base/power/boeffla_wl_blocker.h")
    if wl_path.is_file():
        print("-> Patching drivers/base/power/boeffla_wl_blocker.h...")
        wl = wl_path.read_text(encoding="utf-8")
        wl = replace_once(
            wl,
            '\t\t\t\t\t\t\t\t\t"elliptic_wake_source;bq2597x-standalone;" \\\n'
            '\t\t\t\t\t\t\t\t\t"CHG_PLCY_MAIN_WL"',
            '\t\t\t\t\t\t\t\t\t"elliptic_wake_source;bq2597x-standalone;" \\\n'
            '\t\t\t\t\t\t\t\t\t"CHG_PLCY_MAIN_WL;" \\\n'
            '\t\t\t\t\t\t\t\t\t"qcom_rx_wakelock;wlan_rx_wake;" \\\n'
            '\t\t\t\t\t\t\t\t\t"wlan_ctrl_wake;wlan_txfl_wake"',
            "boeffla_wl_blocker add Wi-Fi RX/ctrl idle wakelocks",
        )
        wl_path.write_text(wl, encoding="utf-8")


def patch_device_kernel_bugs() -> None:
    """Fix live kernel bugs found on device (power_supply -22, NQ-NCI/I2C spam)."""
    print("-> Patching live device kernel bugs...")

    # 1. Fix power_supply main driver reporting health property: -22 (-EINVAL)
    psy_path = pathlib.Path("drivers/power/supply/power_supply_core.c")
    if psy_path.is_file():
        psy = psy_path.read_text(encoding="utf-8")
        psy_patched = re.sub(
            r'dev_err\s*\(\s*&psy->dev\s*,\s*"driver failed to report [`\']%s[\`] property: %d\\n"\s*,\s*power_supply_property_name\(psp\)\s*,\s*ret\s*\);',
            'if (psp == POWER_SUPPLY_PROP_HEALTH) return sprintf(buf, "%s\\n", "Good");\n\t\tdev_dbg(&psy->dev, "driver failed to report `%s\' property: %d\\n", power_supply_property_name(psp), ret);',
            psy,
        )
        if psy_patched != psy:
            psy_path.write_text(psy_patched, encoding="utf-8")
            print("   - Patched drivers/power/supply/power_supply_core.c (fallback HEALTH to Good and dev_err to dev_dbg)")

    # 2. Silence high-frequency NQ-NCI NFC I2C error log spam
    for nq_file in pathlib.Path("drivers").rglob("nq-nci.c"):
        try:
            nq = nq_file.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        nq_patched = re.sub(
            r'dev_err\s*\(\s*&client->dev\s*,\s*("[^"]*failed to write[^"]*")',
            r'dev_dbg(&client->dev, \1',
            nq,
        )
        if nq_patched != nq:
            nq_file.write_text(nq_patched, encoding="utf-8")
            print(f"   - Patched {nq_file} (nq-nci dev_err to dev_dbg)")

    # 3. Silence I2C GENI bus error log spam
    for i2c_file in pathlib.Path("drivers/i2c").rglob("*.c"):
        try:
            i2c_text = i2c_file.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if "i2c error :" in i2c_text:
            i2c_patched = re.sub(
                r'(dev_err|GENI_SE_ERR|dev_info)\s*\(([^,]+,\s*"[^"]*i2c error :[^"]*")',
                r'dev_dbg(\2',
                i2c_text,
            )
            if i2c_patched != i2c_text:
                i2c_file.write_text(i2c_patched, encoding="utf-8")
                print(f"   - Patched {i2c_file} (i2c error log to dev_dbg)")
            i2c_patched = re.sub(
                r'(dev_err|GENI_SE_ERR)\s*\(([^,]+,\s*"[^"]*i2c error :[^"]*")',
                r'dev_dbg(\2',
                i2c_text,
            )
            if i2c_patched != i2c_text:
                i2c_file.write_text(i2c_patched, encoding="utf-8")
                print(f"   - Patched {i2c_file} (i2c error log to dev_dbg)")


def patch_touchscreen_charger_jitter() -> None:
    """Fix touchscreen jitter and ghost touch during charging on sweet panels
    (Goodix GT9896 and FocalTech FT3658U):
    1. Goodix GT9896:
       - Always register power_supply notifier even if battery_psy is not yet
         probed at boot, and queue initial charger sync on probe.
       - Use power_supply_is_system_supplied() (plus battery_psy fallback for
         CHARGING/FULL) so charger noise-filter mode (0x4160 cmd 0x06) stays
         active for all charger types, thermal pauses, and 100% full state.
       - Return I2C write status from goodix_charger_in/out with retry delay and
         only update charger_status on success; guard against PM-suspended I2C.
       - Force-resync charger mode in goodix_ts_resume() so plugging/unplugging
         while screen is off or IC reset on wake never loses charger mode.
       - Re-apply goodix_charger_in() after goodix_send_config() and queue a
         charger-mode resync at the end of goodix_ts_stage2_init() so post-boot
         config loading never wipes out charger noise-filtering (0x4160).
       - Reject vertical-strip ghost-touch storms (>=3 simultaneous contacts
         within <=120px X band spanning >=200px Y), 1-frame flash noise,
         impossible jumps, pinball direction reversals, and multi-slot chaos
         using a 2.5s storm-quarantine window + per-slot stability gating in
         goodix_ts_report_finger().
       - Schedule a rate-limited IC hardware reset (goodix_storm_reset_handler)
         on sustained ghost storms to force capacitive baseline recalibration.
       - Apply a <=6px stationary micro-jitter deadzone while charging or during
         the first 45s post-boot baseline settle window.
    2. FocalTech FT3658U:
       - Retry FTS_REG_CHARGER_MODE_EN (0x8B) writes up to 3x on I2C contention.
       - Queue initial charger sync on probe (fixes booting while plugged in).
       - Reset charger_mode before queueing power_supply_work in fts_ts_resume()
         so 0x8B is always rewritten after IC hardware reset.
       - Apply a <=3px stationary micro-jitter deadzone filter to active fingers
         only while charger_mode is enabled.
    """
    print("-> Patching sweet touchscreen drivers (gt9896 + k6_focaltech_3658u) for charging jitter/ghost-touch fix...")

    # --- 1. Goodix GT9896 ---
    gt_h_path = pathlib.Path("drivers/input/touchscreen/gt9896/goodix_ts_core.h")
    gt_i2c_path = pathlib.Path("drivers/input/touchscreen/gt9896/goodix_ts_i2c.c")
    gt_core_path = pathlib.Path("drivers/input/touchscreen/gt9896/goodix_ts_core.c")

    if gt_h_path.is_file() and gt_i2c_path.is_file() and gt_core_path.is_file():
        print("-> Patching drivers/input/touchscreen/gt9896/...")

        gt_h = gt_h_path.read_text(encoding="utf-8", errors="ignore")
        gt_h = replace_once(
            gt_h,
            "extern void goodix_charger_in(struct goodix_ts_core *core_data);",
            "extern int goodix_charger_in(struct goodix_ts_core *core_data);",
            "gt9896 goodix_ts_core.h return int from goodix_charger_in",
        )
        gt_h_path.write_text(gt_h, encoding="utf-8")

        gt_i2c = gt_i2c_path.read_text(encoding="utf-8", errors="ignore")
        gt_i2c = replace_once(
            gt_i2c,
            "\t/*enable doze mode*/\n"
            "\tgoodix_set_i2c_doze_mode(dev, true);\n\n"
            "\tmutex_unlock(&dev->charger_mutex);\n"
            "\treturn r;\n"
            "}",
            "\t/*enable doze mode*/\n"
            "\tgoodix_set_i2c_doze_mode(dev, true);\n\n"
            "\tmutex_unlock(&dev->charger_mutex);\n"
            "\tif (!r && goodix_core_data && goodix_core_data->charger_status > 0)\n"
            "\t\tgoodix_charger_in(goodix_core_data);\n"
            "\treturn r;\n"
            "}",
            "gt9896 goodix_ts_i2c.c re-apply charger_in after send_config",
        )
        gt_i2c = replace_once(
            gt_i2c,
            "\t/*init charger status*/\n"
            "\tif (goodix_core_data->charger_status)\n"
            "\t\tgoodix_charger_in(goodix_core_data);",
            "\t/*init charger status*/\n"
            "\tif (goodix_core_data->charger_status > 0)\n"
            "\t\tgoodix_charger_in(goodix_core_data);",
            "gt9896 goodix_ts_i2c.c guard charger_status > 0 on hw_reset",
        )
        gt_i2c_path.write_text(gt_i2c, encoding="utf-8")

        gt_core = gt_core_path.read_text(encoding="utf-8", errors="ignore")

        # 1a-pre. Ghost-touch storm quarantine, stability gate, IC recalibration reset & 45s boot settle
        gt_core = replace_once(
            gt_core,
            "\telse\n"
            "\t\treturn false;\n"
            "}\n"
            "\n"
            "static void goodix_ts_report_finger(struct input_dev *dev,\n"
            "\t\tstruct goodix_touch_data *touch_data)",
            "\telse\n"
            "\t\treturn false;\n"
            "}\n"
            "\n"
            "static void goodix_storm_reset_handler(struct work_struct *work);\n"
            "static DECLARE_WORK(goodix_storm_reset_work, goodix_storm_reset_handler);\n\n"
            "static void goodix_ghost_record_bad(int pts, unsigned long now,\n"
            "\t\tint *storm_score, unsigned long *last_bad_j,\n"
            "\t\tunsigned long *storm_until_j, unsigned long *last_reset_j)\n"
            "{\n"
            "\tunsigned long extend_j = now + msecs_to_jiffies(2500);\n\n"
            "\t*storm_score += pts;\n"
            "\tif (*storm_score > 30)\n"
            "\t\t*storm_score = 30;\n"
            "\t*last_bad_j = now;\n"
            "\tif (*storm_score >= 3 && time_after(extend_j, *storm_until_j))\n"
            "\t\t*storm_until_j = extend_j;\n"
            "\tif (*storm_score >= 12 && !work_pending(&goodix_storm_reset_work) &&\n"
            "\t    time_after(now, *last_reset_j + msecs_to_jiffies(45000))) {\n"
            "\t\t*last_reset_j = now;\n"
            "\t\tschedule_work(&goodix_storm_reset_work);\n"
            "\t}\n"
            "}\n\n"
            "static void goodix_ts_report_finger(struct input_dev *dev,\n"
            "\t\tstruct goodix_touch_data *touch_data)",
            "gt9896 declare ghost storm reset work and helper",
        )
        gt_core = replace_once(
            gt_core,
            "\tstatic struct goodix_ts_pre_coords pre_coords[GOODIX_MAX_TOUCH];\n"
            "\tint fod_up_area = -1;\n"
            "\tint i;",
            "\tstatic struct goodix_ts_pre_coords pre_coords[GOODIX_MAX_TOUCH];\n"
            "\tstatic bool boot_settled;\n"
            "\tstatic bool settle_init;\n"
            "\tstatic unsigned long settle_deadline;\n"
            "\tint fod_up_area = -1;\n"
            "\tint i;",
            "gt9896 goodix_ts_report_finger boot_settled declarations",
        )
        gt_core = replace_once(
            gt_core,
            "\t\tfod_up_area = core_data->fod_area;\n"
            "\t\tcore_data->fod_area = 0;\n"
            "\t}\n"
            "\n"
            "\n"
            "\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {",
            "\t\tfod_up_area = core_data->fod_area;\n"
            "\t\tcore_data->fod_area = 0;\n"
            "\t}\n"
            "\n"
            "\tif (unlikely(!boot_settled)) {\n"
            "\t\tif (!settle_init) {\n"
            "\t\t\tsettle_deadline = jiffies + msecs_to_jiffies(45000);\n"
            "\t\t\tsettle_init = true;\n"
            "\t\t} else if (time_after(jiffies, settle_deadline)) {\n"
            "\t\t\tboot_settled = true;\n"
            "\t\t}\n"
            "\t}\n"
            "\n"
            "\t{\n"
            "\t\tstatic u16 hw_prev_x[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic u16 hw_prev_y[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic int hw_prev_dx[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic int hw_prev_dy[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic bool hw_prev_valid[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic bool hw_delta_valid[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic u16 down_frames[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic u8 stable_frames[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic bool confirmed[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic bool killed[GOODIX_MAX_TOUCH];\n"
            "\t\tstatic bool storm_init;\n"
            "\t\tstatic int storm_score;\n"
            "\t\tstatic unsigned long last_decay_j;\n"
            "\t\tstatic unsigned long storm_until_j;\n"
            "\t\tstatic unsigned long last_bad_j;\n"
            "\t\tstatic unsigned long last_reset_j;\n"
            "\t\tstatic unsigned long blink_ring[4];\n"
            "\t\tstatic bool blink_valid[4];\n"
            "\t\tstatic u8 blink_head;\n"
            "\t\tunsigned long now = jiffies;\n"
            "\t\tbool guard_active;\n"
            "\t\tbool in_storm;\n"
            "\t\tbool frame_bad = false;\n"
            "\t\tint step_dx[GOODIX_MAX_TOUCH];\n"
            "\t\tint step_dy[GOODIX_MAX_TOUCH];\n"
            "\t\tbool step_valid[GOODIX_MAX_TOUCH];\n"
            "\t\tint new_downs = 0;\n"
            "\t\tint frame_jumps = 0;\n"
            "\t\tu32 ghost_mask = 0;\n"
            "\t\tint j;\n"
            "\n"
            "\t\tif (!storm_init) {\n"
            "\t\t\tlast_decay_j = now;\n"
            "\t\t\tlast_bad_j = now - msecs_to_jiffies(10000);\n"
            "\t\t\tstorm_until_j = now - 1;\n"
            "\t\t\tlast_reset_j = now - msecs_to_jiffies(60000);\n"
            "\t\t\tstorm_init = true;\n"
            "\t\t} else if (time_after_eq(now, last_decay_j + msecs_to_jiffies(500))) {\n"
            "\t\t\tunsigned int elapsed_ms = jiffies_to_msecs(now - last_decay_j);\n"
            "\t\t\tint steps = (int)(elapsed_ms / 500U);\n"
            "\t\t\tif (steps > 0) {\n"
            "\t\t\t\tstorm_score = (storm_score > steps) ? (storm_score - steps) : 0;\n"
            "\t\t\t\tlast_decay_j += msecs_to_jiffies((unsigned int)steps * 500U);\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\n"
            "\t\tin_storm = time_before(now, storm_until_j);\n"
            "\t\tguard_active = (core_data->charger_status > 0 || !boot_settled || in_storm);\n"
            "\n"
            "\t\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {\n"
            "\t\t\tint col_cnt = 0;\n"
            "\t\t\tint min_y = 0x7fffffff;\n"
            "\t\t\tint max_y = -1;\n"
            "\n"
            "\t\t\tif (touch_data->coords[i].status != TS_TOUCH)\n"
            "\t\t\t\tcontinue;\n"
            "\t\t\tfor (j = 0; j < GOODIX_MAX_TOUCH; j++) {\n"
            "\t\t\t\tint dx;\n"
            "\n"
            "\t\t\t\tif (touch_data->coords[j].status != TS_TOUCH)\n"
            "\t\t\t\t\tcontinue;\n"
            "\t\t\t\tdx = (int)touch_data->coords[j].x -\n"
            "\t\t\t\t     (int)touch_data->coords[i].x;\n"
            "\t\t\t\tif (dx >= -120 && dx <= 120) {\n"
            "\t\t\t\t\tint cy = (int)touch_data->coords[j].y;\n"
            "\n"
            "\t\t\t\t\tcol_cnt++;\n"
            "\t\t\t\t\tif (cy < min_y)\n"
            "\t\t\t\t\t\tmin_y = cy;\n"
            "\t\t\t\t\tif (cy > max_y)\n"
            "\t\t\t\t\t\tmax_y = cy;\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t\tif (col_cnt >= 3 && (max_y - min_y) >= 200)\n"
            "\t\t\t\tghost_mask |= (1U << i);\n"
            "\t\t}\n"
            "\t\tif (ghost_mask) {\n"
            "\t\t\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {\n"
            "\t\t\t\tif (!(ghost_mask & (1U << i)))\n"
            "\t\t\t\t\tcontinue;\n"
            "\t\t\t\ttouch_data->coords[i].status =\n"
            "\t\t\t\t\ttest_bit(i, &core_data->touch_id) ? TS_RELEASE : 0;\n"
            "\t\t\t}\n"
            "\t\t\tgoodix_ghost_record_bad(4, now, &storm_score,\n"
            "\t\t\t\t&last_bad_j, &storm_until_j, &last_reset_j);\n"
            "\t\t\tframe_bad = true;\n"
            "\t\t\tin_storm = time_before(now, storm_until_j);\n"
            "\t\t}\n"
            "\n"
            "\t\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {\n"
            "\t\t\tif (!test_bit(i, &core_data->touch_id) && confirmed[i])\n"
            "\t\t\t\tconfirmed[i] = false;\n"
            "\t\t\tif (touch_data->coords[i].status != TS_TOUCH) {\n"
            "\t\t\t\tif (hw_prev_valid[i]) {\n"
            "\t\t\t\t\tif (down_frames[i] <= 1) {\n"
            "\t\t\t\t\t\tgoodix_ghost_record_bad(2, now, &storm_score,\n"
            "\t\t\t\t\t\t\t&last_bad_j, &storm_until_j, &last_reset_j);\n"
            "\t\t\t\t\t\tframe_bad = true;\n"
            "\t\t\t\t\t} else if (killed[i]) {\n"
            "\t\t\t\t\t\tint k, bcnt = 0;\n"
            "\t\t\t\t\t\tblink_ring[blink_head] = now;\n"
            "\t\t\t\t\t\tblink_valid[blink_head] = true;\n"
            "\t\t\t\t\t\tblink_head = (u8)((blink_head + 1) & 3);\n"
            "\t\t\t\t\t\tfor (k = 0; k < 4; k++) {\n"
            "\t\t\t\t\t\t\tif (blink_valid[k] &&\n"
            "\t\t\t\t\t\t\t    !time_after(now, blink_ring[k] + msecs_to_jiffies(1000)))\n"
            "\t\t\t\t\t\t\t\tbcnt++;\n"
            "\t\t\t\t\t\t}\n"
            "\t\t\t\t\t\tif (bcnt >= 3) {\n"
            "\t\t\t\t\t\t\tgoodix_ghost_record_bad(2, now, &storm_score,\n"
            "\t\t\t\t\t\t\t\t&last_bad_j, &storm_until_j, &last_reset_j);\n"
            "\t\t\t\t\t\t\tframe_bad = true;\n"
            "\t\t\t\t\t\t}\n"
            "\t\t\t\t\t}\n"
            "\t\t\t\t\thw_prev_valid[i] = false;\n"
            "\t\t\t\t\thw_delta_valid[i] = false;\n"
            "\t\t\t\t}\n"
            "\t\t\t\tdown_frames[i] = 0;\n"
            "\t\t\t\tstable_frames[i] = 0;\n"
            "\t\t\t\tconfirmed[i] = false;\n"
            "\t\t\t\tkilled[i] = false;\n"
            "\t\t\t\tstep_valid[i] = false;\n"
            "\t\t\t\tcontinue;\n"
            "\t\t\t}\n"
            "\t\t\tif (!hw_prev_valid[i]) {\n"
            "\t\t\t\tnew_downs++;\n"
            "\t\t\t\tstep_valid[i] = false;\n"
            "\t\t\t} else {\n"
            "\t\t\t\tstep_dx[i] = (int)touch_data->coords[i].x - (int)hw_prev_x[i];\n"
            "\t\t\t\tstep_dy[i] = (int)touch_data->coords[i].y - (int)hw_prev_y[i];\n"
            "\t\t\t\tstep_valid[i] = true;\n"
            "\t\t\t\tif (step_dx[i] > 130 || step_dx[i] < -130 ||\n"
            "\t\t\t\t    step_dy[i] > 150 || step_dy[i] < -150)\n"
            "\t\t\t\t\tframe_jumps++;\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\n"
            "\t\tif (frame_jumps >= 2 ||\n"
            "\t\t    (frame_jumps >= 1 && new_downs >= 1 && guard_active)) {\n"
            "\t\t\tgoodix_ghost_record_bad(3, now, &storm_score,\n"
            "\t\t\t\t&last_bad_j, &storm_until_j, &last_reset_j);\n"
            "\t\t\tframe_bad = true;\n"
            "\t\t\tin_storm = time_before(now, storm_until_j);\n"
            "\t\t}\n"
            "\n"
            "\t\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {\n"
            "\t\t\tbool erratic = false;\n"
            "\n"
            "\t\t\tif (touch_data->coords[i].status != TS_TOUCH)\n"
            "\t\t\t\tcontinue;\n"
            "\t\t\tif (down_frames[i] < 0xffff)\n"
            "\t\t\t\tdown_frames[i]++;\n"
            "\t\t\tif (killed[i])\n"
            "\t\t\t\tcontinue;\n"
            "\t\t\tif (step_valid[i]) {\n"
            "\t\t\t\tint dx = step_dx[i], dy = step_dy[i];\n"
            "\t\t\t\tint max_dx = (in_storm || !confirmed[i]) ? 180 : 280;\n"
            "\t\t\t\tint max_dy = (in_storm || !confirmed[i]) ? 220 : 360;\n"
            "\n"
            "\t\t\t\tif (dx > max_dx || dx < -max_dx ||\n"
            "\t\t\t\t    dy > max_dy || dy < -max_dy)\n"
            "\t\t\t\t\terratic = true;\n"
            "\t\t\t\telse if (hw_delta_valid[i] &&\n"
            "\t\t\t\t\t ((hw_prev_dx[i] * dx < -1600) ||\n"
            "\t\t\t\t\t  (hw_prev_dy[i] * dy < -2000)))\n"
            "\t\t\t\t\terratic = true;\n"
            "\t\t\t\tif (!erratic) {\n"
            "\t\t\t\t\thw_prev_dx[i] = dx;\n"
            "\t\t\t\t\thw_prev_dy[i] = dy;\n"
            "\t\t\t\t\thw_delta_valid[i] = true;\n"
            "\t\t\t\t}\n"
            "\t\t\t} else {\n"
            "\t\t\t\thw_delta_valid[i] = false;\n"
            "\t\t\t}\n"
            "\t\t\tif (erratic) {\n"
            "\t\t\t\tgoodix_ghost_record_bad(3, now, &storm_score,\n"
            "\t\t\t\t\t&last_bad_j, &storm_until_j, &last_reset_j);\n"
            "\t\t\t\tframe_bad = true;\n"
            "\t\t\t\tin_storm = time_before(now, storm_until_j);\n"
            "\t\t\t\tif (!confirmed[i]) {\n"
            "\t\t\t\t\tkilled[i] = true;\n"
            "\t\t\t\t\tstable_frames[i] = 0;\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\n"
            "\t\tif (frame_bad) {\n"
            "\t\t\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {\n"
            "\t\t\t\tif (!confirmed[i])\n"
            "\t\t\t\t\tstable_frames[i] = 0;\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\n"
            "\t\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {\n"
            "\t\t\tif (touch_data->coords[i].status != TS_TOUCH)\n"
            "\t\t\t\tcontinue;\n"
            "\t\t\thw_prev_x[i] = (u16)touch_data->coords[i].x;\n"
            "\t\t\thw_prev_y[i] = (u16)touch_data->coords[i].y;\n"
            "\t\t\thw_prev_valid[i] = true;\n"
            "\t\t\tif (killed[i]) {\n"
            "\t\t\t\ttouch_data->coords[i].status =\n"
            "\t\t\t\t\ttest_bit(i, &core_data->touch_id) ? TS_RELEASE : 0;\n"
            "\t\t\t\tcontinue;\n"
            "\t\t\t}\n"
            "\t\t\tif (confirmed[i]) {\n"
            "\t\t\t\tif (step_valid[i] &&\n"
            "\t\t\t\t    (step_dx[i] > 280 || step_dx[i] < -280 ||\n"
            "\t\t\t\t     step_dy[i] > 360 || step_dy[i] < -360)) {\n"
            "\t\t\t\t\ttouch_data->coords[i].x = pre_coords[i].x;\n"
            "\t\t\t\t\ttouch_data->coords[i].y = pre_coords[i].y;\n"
            "\t\t\t\t}\n"
            "\t\t\t} else {\n"
            "\t\t\t\tu8 req_frames;\n"
            "\t\t\t\tbool quiet_ok;\n"
            "\n"
            "\t\t\t\tif (frame_bad) {\n"
            "\t\t\t\t\ttouch_data->coords[i].status = 0;\n"
            "\t\t\t\t\tcontinue;\n"
            "\t\t\t\t}\n"
            "\t\t\t\tif (!step_valid[i]) {\n"
            "\t\t\t\t\tstable_frames[i] = 1;\n"
            "\t\t\t\t} else {\n"
            "\t\t\t\t\tint max_init = in_storm ? 55 : 120;\n"
            "\n"
            "\t\t\t\t\tif (step_dx[i] <= max_init && step_dx[i] >= -max_init &&\n"
            "\t\t\t\t\t    step_dy[i] <= max_init && step_dy[i] >= -max_init) {\n"
            "\t\t\t\t\t\tif (stable_frames[i] < 250)\n"
            "\t\t\t\t\t\t\tstable_frames[i]++;\n"
            "\t\t\t\t\t} else {\n"
            "\t\t\t\t\t\tkilled[i] = true;\n"
            "\t\t\t\t\t\tgoodix_ghost_record_bad(2, now, &storm_score,\n"
            "\t\t\t\t\t\t\t&last_bad_j, &storm_until_j, &last_reset_j);\n"
            "\t\t\t\t\t\ttouch_data->coords[i].status = 0;\n"
            "\t\t\t\t\t\tcontinue;\n"
            "\t\t\t\t\t}\n"
            "\t\t\t\t}\n"
            "\t\t\t\tif (in_storm) {\n"
            "\t\t\t\t\treq_frames = 3;\n"
            "\t\t\t\t\tquiet_ok = time_after_eq(now,\n"
            "\t\t\t\t\t\tlast_bad_j + msecs_to_jiffies(350));\n"
            "\t\t\t\t} else if (core_data->charger_status > 0 || !boot_settled) {\n"
            "\t\t\t\t\treq_frames = 2;\n"
            "\t\t\t\t\tquiet_ok = true;\n"
            "\t\t\t\t} else {\n"
            "\t\t\t\t\treq_frames = 1;\n"
            "\t\t\t\t\tquiet_ok = true;\n"
            "\t\t\t\t}\n"
            "\t\t\t\tif (stable_frames[i] >= req_frames && quiet_ok) {\n"
            "\t\t\t\t\tconfirmed[i] = true;\n"
            "\t\t\t\t} else {\n"
            "\t\t\t\t\ttouch_data->coords[i].status = 0;\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\n"
            "\t\ttouch_num = 0;\n"
            "\t\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {\n"
            "\t\t\tif (touch_data->coords[i].status == TS_TOUCH)\n"
            "\t\t\t\ttouch_num++;\n"
            "\t\t}\n"
            "\t}\n"
            "\n"
            "\tfor (i = 0; i < GOODIX_MAX_TOUCH; i++) {",
            "gt9896 goodix_ts_report_finger ghost storm quarantine and stability filter",
        )

        # 1a. Active micro-jitter deadzone (<=6px) & teleport spike filter while charging or settling
        gt_core = replace_once(
            gt_core,
            "\t\tinput_mt_slot(dev, i);\n"
            "\t\tinput_mt_report_slot_state(dev, MT_TOOL_FINGER, true);\n"
            "\t\tinput_report_abs(dev, ABS_MT_POSITION_X,\n"
            "\t\t\t\ttouch_data->coords[i].x);\n"
            "\t\tinput_report_abs(dev, ABS_MT_POSITION_Y,\n"
            "\t\t\t\ttouch_data->coords[i].y);\n"
            "\t\t/*input_report_abs(dev, ABS_MT_TOUCH_MAJOR,\n"
            "\t\t\t\ttouch_data->coords[i].w);*/\n"
            "\t\tinput_report_abs(dev, ABS_MT_WIDTH_MAJOR,\n"
            "\t\t\t\t core_data->fod_area);\n"
            "\t\tif((touch_data->coords[i].x - pre_coords[i].x ||\n"
            "\t\t\t\ttouch_data->coords[i].y - pre_coords[i].y) &&\n"
            "\t\t\t\ttest_bit(i, &core_data->touch_id) &&\n"
            "\t\t\t\tpre_coords[i].status == 0) {\n"
            "\t\t\tts_debug(\"finger report move:%d\", i);\n"
            "\t\t\tpre_coords[i].status = 1;\n"
            "\t\t}\n"
            "\t\tpre_coords[i].x = (u16)touch_data->coords[i].x;\n"
            "\t\tpre_coords[i].y = (u16)touch_data->coords[i].y;",
            "\t\t{\n"
            "\t\t\tint rep_x = touch_data->coords[i].x;\n"
            "\t\t\tint rep_y = touch_data->coords[i].y;\n"
            "\t\t\tif ((core_data->charger_status > 0 || !boot_settled) &&\n"
            "\t\t\t    test_bit(i, &core_data->touch_id)) {\n"
            "\t\t\t\tint dx = rep_x - (int)pre_coords[i].x;\n"
            "\t\t\t\tint dy = rep_y - (int)pre_coords[i].y;\n"
            "\t\t\t\tif ((dx >= -6 && dx <= 6 && dy >= -6 && dy <= 6) ||\n"
            "\t\t\t\t    dx < -350 || dx > 350 || dy < -450 || dy > 450) {\n"
            "\t\t\t\t\trep_x = pre_coords[i].x;\n"
            "\t\t\t\t\trep_y = pre_coords[i].y;\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t\tinput_mt_slot(dev, i);\n"
            "\t\t\tinput_mt_report_slot_state(dev, MT_TOOL_FINGER, true);\n"
            "\t\t\tinput_report_abs(dev, ABS_MT_POSITION_X, rep_x);\n"
            "\t\t\tinput_report_abs(dev, ABS_MT_POSITION_Y, rep_y);\n"
            "\t\t\t/*input_report_abs(dev, ABS_MT_TOUCH_MAJOR,\n"
            "\t\t\t\t\ttouch_data->coords[i].w);*/\n"
            "\t\t\tinput_report_abs(dev, ABS_MT_WIDTH_MAJOR,\n"
            "\t\t\t\t\t core_data->fod_area);\n"
            "\t\t\tif ((rep_x - pre_coords[i].x ||\n"
            "\t\t\t\t\trep_y - pre_coords[i].y) &&\n"
            "\t\t\t\t\ttest_bit(i, &core_data->touch_id) &&\n"
            "\t\t\t\t\tpre_coords[i].status == 0) {\n"
            "\t\t\t\tts_debug(\"finger report move:%d\", i);\n"
            "\t\t\t\tpre_coords[i].status = 1;\n"
            "\t\t\t}\n"
            "\t\t\tpre_coords[i].x = (u16)rep_x;\n"
            "\t\t\tpre_coords[i].y = (u16)rep_y;\n"
            "\t\t}",
            "gt9896 goodix_ts_report_finger charging micro-jitter filter",
        )

        # 1b. Force-resync charger mode in goodix_ts_resume()
        gt_core = replace_once(
            gt_core,
            "\tts_info(\"try notify resume\");\n"
            "\tgoodix_ts_blocking_notify(NOTIFY_RESUME, NULL);\n"
            "out:",
            "\tts_info(\"try notify resume\");\n"
            "\tgoodix_ts_blocking_notify(NOTIFY_RESUME, NULL);\n"
            "\tcore_data->charger_status = -1;\n"
            "\tif (core_data->power_supply_wq)\n"
            "\t\tqueue_work(core_data->power_supply_wq, &core_data->power_supply_work);\n"
            "out:",
            "gt9896 goodix_ts_resume force charger mode resync",
        )

        # 1c. Robust charger_in/out with return value + reliable power_supply_work
        gt_core = replace_once(
            gt_core,
            "void goodix_charger_in(struct goodix_ts_core *core_data)\n"
            "{\n"
            "\tstruct goodix_ts_device *ts_dev = core_data->ts_dev;\n"
            "\tu8 charger_in_cmd[] = {0x06, 0x00, 0x00, 0x00, 0x06};\n"
            "\tint ret = -1, retry;\n"
            "\n"
            "\tts_info(\"charger state IN\");\n"
            "\tretry = 3;\n"
            "\tmutex_lock(&ts_dev->charger_mutex);\n"
            "\tdo {\n"
            "\t\tret = ts_dev->hw_ops->write(ts_dev, 0x4160,\n"
            "\t\t\t\tcharger_in_cmd, sizeof(charger_in_cmd));\n"
            "\t} while (ret && retry--);\n"
            "\tmutex_unlock(&ts_dev->charger_mutex);\n"
            "}\n"
            "static void goodix_charger_out(struct goodix_ts_core *core_data)\n"
            "{\n"
            "\tstruct goodix_ts_device *ts_dev = core_data->ts_dev;\n"
            "\tu8 charger_out_cmd[] = {0x07, 0x00, 0x00, 0x00, 0x07};\n"
            "\tint ret = -1, retry;\n"
            "\n"
            "\tts_info(\"charger state OUT\");\n"
            "\tretry = 3;\n"
            "\tmutex_lock(&ts_dev->charger_mutex);\n"
            "\tdo {\n"
            "\t\tret = ts_dev->hw_ops->write(ts_dev, 0x4160,\n"
            "\t\t\t\tcharger_out_cmd, sizeof(charger_out_cmd));\n"
            "\t} while (ret && retry--);\n"
            "\tmutex_unlock(&ts_dev->charger_mutex);\n"
            "}\n"
            "\n"
            "static void goodix_power_supply_work(struct work_struct *work)\n"
            "{\n"
            "\tint ret;\n"
            "\tstruct goodix_ts_core *core_data = container_of(work, struct goodix_ts_core, power_supply_work);\n"
            "\tstruct goodix_ts_device *ts_dev = core_data->ts_dev;\n"
            "\tunion power_supply_propval cur_chgr = {0,};\n"
            "\tstatic u8 is_usb_exit = 0;\n"
            "\n"
            "\tif (!core_data)\n"
            "\t\treturn;\n"
            "\n"
            "\tif (atomic_read(&core_data->suspended) == 1 && !core_data->gesture_enabled) {\n"
            "\t\treturn;\n"
            "\t}\n"
            "\n"
            "\tif (!core_data->battery_psy) {\n"
            "\t\tts_err(\"battery psy is NULL, something error!!\");\n"
            "\t\treturn;\n"
            "\t}\n"
            "\tpm_stay_awake(ts_dev->dev);\n"
            "\tret = power_supply_get_property(core_data->battery_psy, POWER_SUPPLY_PROP_STATUS, &cur_chgr);\n"
            "\tif (ret < 0) {\n"
            "\t\tts_err(\"get psy property failed!!, skip charger mode handler\");\n"
            "\t\tgoto out;\n"
            "\t}\n"
            "\n"
            "\tswitch (cur_chgr.intval) {\n"
            "\tcase CHARGER_ON:\n"
            "\t\tif (0 == is_usb_exit) {\n"
            "\t\t\tgoodix_charger_in(core_data);\n"
            "\t\t\tcore_data->charger_status = 1;\n"
            "\t\t\tis_usb_exit = 1;\n"
            "\t\t}\n"
            "\t\tbreak;\n"
            "\tcase CHARGER_OFF:\n"
            "\t\tif (1 == is_usb_exit) {\n"
            "\t\t\tgoodix_charger_out(core_data);\n"
            "\t\t\tcore_data->charger_status = 0;\n"
            "\t\t\tis_usb_exit = 0;\n"
            "\t\t}\n"
            "\t\tbreak;\n"
            "\tdefault :\n"
            "\t\tts_err(\"unsupport charger state %d\", cur_chgr.intval);\n"
            "\t\tbreak;\n"
            "\t}\n"
            "out:\n"
            "\tpm_relax(ts_dev->dev);\n"
            "}",
            "int goodix_charger_in(struct goodix_ts_core *core_data)\n"
            "{\n"
            "\tstruct goodix_ts_device *ts_dev = core_data->ts_dev;\n"
            "\tu8 charger_in_cmd[] = {0x06, 0x00, 0x00, 0x00, 0x06};\n"
            "\tint ret = -1, retry = 3;\n"
            "\n"
            "\tts_info(\"charger state IN\");\n"
            "\tmutex_lock(&ts_dev->charger_mutex);\n"
            "\tdo {\n"
            "\t\tret = ts_dev->hw_ops->write(ts_dev, 0x4160,\n"
            "\t\t\t\tcharger_in_cmd, sizeof(charger_in_cmd));\n"
            "\t\tif (ret)\n"
            "\t\t\tmsleep(10);\n"
            "\t} while (ret && retry--);\n"
            "\tmutex_unlock(&ts_dev->charger_mutex);\n"
            "\tif (ret)\n"
            "\t\tts_err(\"failed to set charger state IN: %d\", ret);\n"
            "\treturn ret;\n"
            "}\n"
            "static int goodix_charger_out(struct goodix_ts_core *core_data)\n"
            "{\n"
            "\tstruct goodix_ts_device *ts_dev = core_data->ts_dev;\n"
            "\tu8 charger_out_cmd[] = {0x07, 0x00, 0x00, 0x00, 0x07};\n"
            "\tint ret = -1, retry = 3;\n"
            "\n"
            "\tts_info(\"charger state OUT\");\n"
            "\tmutex_lock(&ts_dev->charger_mutex);\n"
            "\tdo {\n"
            "\t\tret = ts_dev->hw_ops->write(ts_dev, 0x4160,\n"
            "\t\t\t\tcharger_out_cmd, sizeof(charger_out_cmd));\n"
            "\t\tif (ret)\n"
            "\t\t\tmsleep(10);\n"
            "\t} while (ret && retry--);\n"
            "\tmutex_unlock(&ts_dev->charger_mutex);\n"
            "\tif (ret)\n"
            "\t\tts_err(\"failed to set charger state OUT: %d\", ret);\n"
            "\treturn ret;\n"
            "}\n"
            "\n"
            "static void goodix_storm_reset_handler(struct work_struct *work)\n"
            "{\n"
            "\tstruct goodix_ts_core *core = goodix_core_data;\n"
            "\tconst struct goodix_ts_hw_ops *hw_ops;\n"
            "\tu8 data = GOODIX_ESD_TICK_WRITE_DATA;\n"
            "\tbool irq_was_enabled;\n\n"
            "\tif (!core || !core->ts_dev || !atomic_read(&core->initialized))\n"
            "\t\treturn;\n"
            "\tif (atomic_read(&core->suspend_stat) != TP_NO_SUSPEND ||\n"
            "\t    core->tp_pm_suspend)\n"
            "\t\treturn;\n"
            "\tif (!mutex_trylock(&core->work_stat))\n"
            "\t\treturn;\n"
            "\tif (atomic_read(&core->suspend_stat) != TP_NO_SUSPEND ||\n"
            "\t    core->tp_pm_suspend)\n"
            "\t\tgoto out_unlock;\n\n"
            "\thw_ops = ts_hw_ops(core);\n"
            "\tirq_was_enabled = atomic_read(&core->irq_enabled);\n"
            "\tts_info(\"ghost-touch storm detected, resetting IC to recalibrate\");\n"
            "\tif (irq_was_enabled)\n"
            "\t\tgoodix_ts_irq_enable(core, false);\n"
            "\tif (hw_ops->reset)\n"
            "\t\thw_ops->reset(core->ts_dev);\n"
            "\tif (hw_ops->write_trans)\n"
            "\t\thw_ops->write_trans(core->ts_dev, core->ts_dev->reg.esd, &data, 1);\n"
            "\tmutex_lock(&core->ts_dev->report_mutex);\n"
            "\tgoodix_ts_release_connects(core);\n"
            "\tcore->touch_id = 0;\n"
            "\tmutex_unlock(&core->ts_dev->report_mutex);\n"
            "\tif (core->charger_status > 0)\n"
            "\t\tgoodix_charger_in(core);\n"
            "\telse if (core->charger_status == 0)\n"
            "\t\tgoodix_charger_out(core);\n"
            "\tif (irq_was_enabled)\n"
            "\t\tgoodix_ts_irq_enable(core, true);\n"
            "out_unlock:\n"
            "\tmutex_unlock(&core->work_stat);\n"
            "}\n"
            "\n"
            "static void goodix_power_supply_work(struct work_struct *work)\n"
            "{\n"
            "\tint ret, charger_on;\n"
            "\tstruct goodix_ts_core *core_data = container_of(work, struct goodix_ts_core, power_supply_work);\n"
            "\tstruct goodix_ts_device *ts_dev;\n"
            "\tunion power_supply_propval cur_chgr = {0,};\n"
            "\n"
            "\tif (!core_data || !core_data->ts_dev)\n"
            "\t\treturn;\n"
            "\tts_dev = core_data->ts_dev;\n"
            "\n"
            "\tif (atomic_read(&core_data->suspended) == 1 && !core_data->gesture_enabled)\n"
            "\t\treturn;\n"
            "#ifdef CONFIG_PM\n"
            "\tif (core_data->tp_pm_suspend)\n"
            "\t\treturn;\n"
            "#endif\n"
            "\n"
            "\tpm_stay_awake(ts_dev->dev);\n"
            "\tcharger_on = !!power_supply_is_system_supplied();\n"
            "\tif (!charger_on) {\n"
            "\t\tif (!core_data->battery_psy)\n"
            "\t\t\tcore_data->battery_psy = power_supply_get_by_name(\"battery\");\n"
            "\t\tif (core_data->battery_psy &&\n"
            "\t\t    power_supply_get_property(core_data->battery_psy,\n"
            "\t\t\t    POWER_SUPPLY_PROP_STATUS, &cur_chgr) == 0) {\n"
            "\t\t\tif (cur_chgr.intval == POWER_SUPPLY_STATUS_CHARGING ||\n"
            "\t\t\t    cur_chgr.intval == POWER_SUPPLY_STATUS_FULL)\n"
            "\t\t\t\tcharger_on = 1;\n"
            "\t\t}\n"
            "\t}\n"
            "\n"
            "\tif (charger_on == core_data->charger_status)\n"
            "\t\tgoto out;\n"
            "\n"
            "\tif (charger_on) {\n"
            "\t\tret = goodix_charger_in(core_data);\n"
            "\t\tif (ret == 0)\n"
            "\t\t\tcore_data->charger_status = 1;\n"
            "\t} else {\n"
            "\t\tret = goodix_charger_out(core_data);\n"
            "\t\tif (ret == 0)\n"
            "\t\t\tcore_data->charger_status = 0;\n"
            "\t}\n"
            "out:\n"
            "\tpm_relax(ts_dev->dev);\n"
            "}",
            "gt9896 goodix_power_supply_work reliable charger detection",
        )

        # 1d. Always register power_supply notifier at probe + initial sync
        gt_core = replace_once(
            gt_core,
            "\tcore_data->battery_psy = power_supply_get_by_name(\"battery\");\n"
            "\tif (!core_data->battery_psy) {\n"
            "\t\tmdelay(50);\n"
            "\t\tcore_data->battery_psy = power_supply_get_by_name(\"battery\");\n"
            "\t}\n"
            "\n"
            "\tif (!core_data->battery_psy) {\n"
            "\t\tts_info(\"get battery psy failed, don't register callback for charger mode\");\n"
            "\t} else {\n"
            "\t\tcore_data->power_supply_notif.notifier_call = goodix_power_supply_event;\n"
            "\t\tpower_supply_reg_notifier(&core_data->power_supply_notif);\n"
            "\t\tts_info(\"register callback for charger mode successful\");\n"
            "\t}",
            "\tcore_data->battery_psy = power_supply_get_by_name(\"battery\");\n"
            "\tcore_data->charger_status = -1;\n"
            "\tcore_data->power_supply_notif.notifier_call = goodix_power_supply_event;\n"
            "\tpower_supply_reg_notifier(&core_data->power_supply_notif);\n"
            "\tqueue_work(core_data->power_supply_wq, &core_data->power_supply_work);\n"
            "\tts_info(\"register callback for charger mode successful\");",
            "gt9896 probe unconditional power_supply notifier and initial sync",
        )

        # 1e. Re-sync charger mode after goodix_ts_stage2_init() completes config load
        gt_core = replace_once(
            gt_core,
            "\t/* esd protector */\n"
            "\tgoodix_ts_esd_init(core_data);\n"
            "\treturn 0;",
            "\t/* esd protector */\n"
            "\tgoodix_ts_esd_init(core_data);\n"
            "\tcore_data->charger_status = -1;\n"
            "\tif (core_data->power_supply_wq)\n"
            "\t\tqueue_work(core_data->power_supply_wq, &core_data->power_supply_work);\n"
            "\treturn 0;",
            "gt9896 goodix_ts_stage2_init post-config charger sync",
        )

        gt_core_path.write_text(gt_core, encoding="utf-8")
    else:
        print("   - gt9896 driver files not found; skipping")

    # --- 2. FocalTech FT3658U ---
    fts_core_path = pathlib.Path("drivers/input/touchscreen/k6_focaltech_3658u/focaltech_core.c")
    if fts_core_path.is_file():
        print("-> Patching drivers/input/touchscreen/k6_focaltech_3658u/focaltech_core.c...")
        fts = fts_core_path.read_text(encoding="utf-8", errors="ignore")

        # 2a. Active micro-jitter deadzone filter (<=3px) while charging in fts_input_report_b
        fts = replace_once(
            fts,
            "\tint i = 0;\n"
            "\tint touch_down_point_cur = 0;\n"
            "\tint touch_point_pre = ts_data->touch_points;\n"
            "\tu32 max_touch_num = ts_data->pdata->max_touch_number;\n"
            "\tbool touch_event_coordinate = false;\n"
            "\tstruct input_dev *input_dev = ts_data->input_dev;\n"
            "\tfor (i = 0; i < ts_data->touch_event_num; i++) {\n"
            "\t\tif (fts_input_report_key(ts_data, &events[i]) == 0) {\n"
            "\t\t\tcontinue;\n"
            "\t\t}\n"
            "\t\ttouch_event_coordinate = true;\n"
            "\t\tif (EVENT_DOWN(events[i].flag)) {\n"
            "\t\t\tinput_mt_slot(input_dev, events[i].id);\n"
            "\t\t\tinput_mt_report_slot_state(input_dev, MT_TOOL_FINGER, true);\n"
            "\n"
            "#if FTS_REPORT_PRESSURE_EN\n"
            "\t\t\tinput_report_abs(input_dev, ABS_MT_PRESSURE, events[i].p);\n"
            "\n"
            "#endif /*  */\n"
            "\t\t\tinput_report_abs(input_dev, ABS_MT_TOUCH_MAJOR, events[i].area);\n"
            "\t\t\tinput_report_abs(input_dev, ABS_MT_POSITION_X, events[i].x);\n"
            "\t\t\tinput_report_abs(input_dev, ABS_MT_POSITION_Y, events[i].y);",
            "\tint i = 0;\n"
            "\tint touch_down_point_cur = 0;\n"
            "\tint touch_point_pre = ts_data->touch_points;\n"
            "\tu32 max_touch_num = ts_data->pdata->max_touch_number;\n"
            "\tbool touch_event_coordinate = false;\n"
            "\tstruct input_dev *input_dev = ts_data->input_dev;\n"
            "\tstatic int last_x[FTS_MAX_POINTS_SUPPORT];\n"
            "\tstatic int last_y[FTS_MAX_POINTS_SUPPORT];\n"
            "\tfor (i = 0; i < ts_data->touch_event_num; i++) {\n"
            "\t\tif (fts_input_report_key(ts_data, &events[i]) == 0) {\n"
            "\t\t\tcontinue;\n"
            "\t\t}\n"
            "\t\ttouch_event_coordinate = true;\n"
            "\t\tif (EVENT_DOWN(events[i].flag)) {\n"
            "\t\t\tint rep_x = events[i].x;\n"
            "\t\t\tint rep_y = events[i].y;\n"
            "\t\t\tif (ts_data->charger_mode &&\n"
            "\t\t\t    events[i].id < FTS_MAX_POINTS_SUPPORT &&\n"
            "\t\t\t    (touch_point_pre & (1 << events[i].id))) {\n"
            "\t\t\t\tint dx = rep_x - last_x[events[i].id];\n"
            "\t\t\t\tint dy = rep_y - last_y[events[i].id];\n"
            "\t\t\t\tif (dx >= -3 && dx <= 3 && dy >= -3 && dy <= 3) {\n"
            "\t\t\t\t\trep_x = last_x[events[i].id];\n"
            "\t\t\t\t\trep_y = last_y[events[i].id];\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t\tif (events[i].id < FTS_MAX_POINTS_SUPPORT) {\n"
            "\t\t\t\tlast_x[events[i].id] = rep_x;\n"
            "\t\t\t\tlast_y[events[i].id] = rep_y;\n"
            "\t\t\t}\n"
            "\t\t\tinput_mt_slot(input_dev, events[i].id);\n"
            "\t\t\tinput_mt_report_slot_state(input_dev, MT_TOOL_FINGER, true);\n"
            "\n"
            "#if FTS_REPORT_PRESSURE_EN\n"
            "\t\t\tinput_report_abs(input_dev, ABS_MT_PRESSURE, events[i].p);\n"
            "\n"
            "#endif /*  */\n"
            "\t\t\tinput_report_abs(input_dev, ABS_MT_TOUCH_MAJOR, events[i].area);\n"
            "\t\t\tinput_report_abs(input_dev, ABS_MT_POSITION_X, rep_x);\n"
            "\t\t\tinput_report_abs(input_dev, ABS_MT_POSITION_Y, rep_y);",
            "k6_focaltech_3658u fts_input_report_b charging micro-jitter filter",
        )

        # 2b. Retry FTS_REG_CHARGER_MODE_EN (0x8B) writes on I2C contention
        fts = replace_once(
            fts,
            "\tret = fts_write_reg(FTS_REG_CHARGER_MODE_EN, charger_mode);\n"
            "\tif (ret < 0) {\n"
            "\t\tFTS_ERROR(\"failed to set power supply status:%d\", charger_mode);\n"
            "\t} else {\n"
            "\t\tts_data->charger_mode = charger_mode;\n"
            "\t\tFTS_INFO(\"succes to set power supply status:%d\", charger_mode);\n"
            "\t}",
            "\t{\n"
            "\t\tint retry = 3;\n"
            "\t\tdo {\n"
            "\t\t\tret = fts_write_reg(FTS_REG_CHARGER_MODE_EN, charger_mode);\n"
            "\t\t\tif (ret >= 0)\n"
            "\t\t\t\tbreak;\n"
            "\t\t\tmsleep(10);\n"
            "\t\t} while (retry--);\n"
            "\t}\n"
            "\tif (ret < 0) {\n"
            "\t\tFTS_ERROR(\"failed to set power supply status:%d\", charger_mode);\n"
            "\t} else {\n"
            "\t\tts_data->charger_mode = charger_mode;\n"
            "\t\tFTS_INFO(\"succes to set power supply status:%d\", charger_mode);\n"
            "\t}",
            "k6_focaltech_3658u retry charger mode register 0x8B write",
        )

        # 2c. Queue initial charger sync at probe
        fts = replace_once(
            fts,
            "\tINIT_WORK(&ts_data->power_supply_work, fts_power_supply_work);\n"
            "\tts_data->power_supply_notifier.notifier_call = fts_power_supply_event;\n"
            "\tpower_supply_reg_notifier(&ts_data->power_supply_notifier);\n"
            "\n"
            "#ifdef FTS_XIAOMI_TOUCHFEATURE",
            "\tINIT_WORK(&ts_data->power_supply_work, fts_power_supply_work);\n"
            "\tts_data->power_supply_notifier.notifier_call = fts_power_supply_event;\n"
            "\tpower_supply_reg_notifier(&ts_data->power_supply_notifier);\n"
            "\tqueue_work(ts_data->ts_workqueue, &ts_data->power_supply_work);\n"
            "\n"
            "#ifdef FTS_XIAOMI_TOUCHFEATURE",
            "k6_focaltech_3658u probe initial charger sync",
        )

        # 2d. Reset charger_mode before queueing power_supply_work in fts_ts_resume()
        fts = replace_once(
            fts,
            "\tts_data->poweroff_on_sleep = false;\n"
            "\tts_data->suspended = false;\n"
            "\tqueue_work(ts_data->ts_workqueue, &ts_data->power_supply_work);",
            "\tts_data->poweroff_on_sleep = false;\n"
            "\tts_data->suspended = false;\n"
            "\tts_data->charger_mode = false;\n"
            "\tqueue_work(ts_data->ts_workqueue, &ts_data->power_supply_work);",
            "k6_focaltech_3658u fts_ts_resume force 0x8B charger mode rewrite",
        )

        fts_core_path.write_text(fts, encoding="utf-8")
    else:
        print("   - k6_focaltech_3658u driver not found; skipping")


def patch_step_chg_jeita() -> None:
    """Enforce progressive cool-charging FCC cap and overcharge protection in step-chg-jeita.c."""
    step_path = pathlib.Path("drivers/power/supply/qcom/step-chg-jeita.c")
    if not step_path.is_file():
        print(f"ERROR: {step_path} not found", file=sys.stderr)
        sys.exit(1)

    print("-> Patching drivers/power/supply/qcom/step-chg-jeita.c...")
    step = step_path.read_text(encoding="utf-8")

    # 1. Define OVERCHARGE_VOTER, BYPASS_CHG_VOTER, and configurable charge_limit module param
    step = replace_once(
        step,
        '#define BATT_PROFILE_VOTER\t"BATT_PROFILE_VOTER"\n\n#define is_between',
        '#define BATT_PROFILE_VOTER\t"BATT_PROFILE_VOTER"\n'
        '#define OVERCHARGE_VOTER\t"OVERCHARGE_VOTER"\n'
        '#define BYPASS_CHG_VOTER\t"BYPASS_CHG_VOTER"\n\n'
        "extern int oplus_bypass_chg_enable;\n"
        "extern int oplus_bypass_threshold;\n"
        "extern int oplus_bypass_active;\n\n"
        "static int charge_limit = 100;\n"
        "module_param(charge_limit, int, 0644);\n"
        "static bool overcharge_cut;\n\n#define is_between",
        "step-chg-jeita OVERCHARGE_VOTER, BYPASS_CHG_VOTER, and charge_limit param",
    )

    # 2. Progressive cool-charging FCC cap in handle_jeita() (full 33W up to 40.0C)
    step = replace_once(
        step,
        "\tif (rc < 0)\n"
        "\t\tfcc_ua = 0;\n"
        "\n"
        "\tif (!chip->fcc_votable)",
        "\tif (rc < 0)\n"
        "\t\tfcc_ua = 0;\n"
        "\n"
        "\tif (fcc_ua > 0) {\n"
        "\t\tif (temp >= 435 && fcc_ua > 600000)\n"
        "\t\t\tfcc_ua = 600000;\n"
        "\t\telse if (temp >= 425 && fcc_ua > 1200000)\n"
        "\t\t\tfcc_ua = 1200000;\n"
        "\t\telse if (temp >= 415 && fcc_ua > 2200000)\n"
        "\t\t\tfcc_ua = 2200000;\n"
        "\t\telse if (temp >= 400 && fcc_ua > 3500000)\n"
        "\t\t\tfcc_ua = 3500000;\n"
        "\t}\n"
        "\n"
        "\tif (!chip->fcc_votable)",
        "step-chg-jeita progressive cool-charging FCC cap",
    )

    # 3. Warm float-voltage derating (<=4.35V >=43.5C) and 4.45V ceiling
    step = replace_once(
        step,
        "set_jeita_fv:\n"
        "\tvote(chip->fv_votable, JEITA_VOTER, fv_uv ? true : false, fv_uv);",
        "set_jeita_fv:\n"
        "\tif (temp >= 435 && (fv_uv == 0 || fv_uv > 4350000))\n"
        "\t\tfv_uv = 4350000;\n"
        "\telse if (fv_uv > 4450000)\n"
        "\t\tfv_uv = 4450000;\n"
        "\tvote(chip->fv_votable, JEITA_VOTER, fv_uv ? true : false, fv_uv);",
        "step-chg-jeita warm float-voltage derating and 4.45V cap",
    )

    # 4. Overcharge & threshold bypass charging helper right before status_change_work()
    step = replace_once(
        step,
        "\treturn rc;\n"
        "}\n\n"
        "static void status_change_work(struct work_struct *work)",
        "\treturn rc;\n"
        "}\n\n"
        "static void handle_overcharge_protect(struct step_chg_info *chip)\n"
        "{\n"
        "\tstruct votable *chg_disable_votable = find_votable(\"CHG_DISABLE\");\n"
        "\tstruct votable *cp_disable_votable = find_votable(\"CP_DISABLE\");\n"
        "\tunion power_supply_propval prop = {0, };\n"
        "\tint soc, vbat_uv = 0, limit = charge_limit;\n"
        "\tbool usb_present;\n"
        "\n"
        "\tusb_present = is_usb_available(chip) &&\n"
        "\t\t      power_supply_get_property(chip->usb_psy,\n"
        "\t\t\t      POWER_SUPPLY_PROP_PRESENT, &prop) == 0 &&\n"
        "\t\t      prop.intval;\n"
        "\tif (!usb_present) {\n"
        "\t\tovercharge_cut = false;\n"
        "\t\toplus_bypass_active = 0;\n"
        "\t\tif (oplus_bypass_chg_enable == 1)\n"
        "\t\t\toplus_bypass_chg_enable = 0;\n"
        "\t\tgoto apply_vote;\n"
        "\t}\n"
        "\n"
        "\tif (!is_bms_available(chip) ||\n"
        "\t    power_supply_get_property(chip->bms_psy,\n"
        "\t\t    POWER_SUPPLY_PROP_CAPACITY, &prop) < 0)\n"
        "\t\treturn;\n"
        "\tsoc = prop.intval;\n"
        "\n"
        "\tif (power_supply_get_property(chip->bms_psy,\n"
        "\t\t    POWER_SUPPLY_PROP_VOLTAGE_NOW, &prop) == 0)\n"
        "\t\tvbat_uv = prop.intval;\n"
        "\n"
        "\tif (limit < 50 || limit > 100) {\n"
        "\t\tovercharge_cut = false;\n"
        "\t} else {\n"
        "\t\tif (soc >= limit || vbat_uv >= 4460000)\n"
        "\t\t\tovercharge_cut = true;\n"
        "\t\telse if (overcharge_cut && soc <= (limit - 5) && vbat_uv < 4400000)\n"
        "\t\t\tovercharge_cut = false;\n"
        "\t}\n"
        "\n"
        "\tif (oplus_bypass_chg_enable > 0) {\n"
        "\t\tint thr = oplus_bypass_threshold;\n"
        "\n"
        "\t\tif (thr < 20)\n"
        "\t\t\tthr = 20;\n"
        "\t\telse if (thr > 100)\n"
        "\t\t\tthr = 100;\n"
        "\t\tif (soc >= thr)\n"
        "\t\t\toplus_bypass_active = 1;\n"
        "\t\telse if (oplus_bypass_active && soc <= (thr - 2))\n"
        "\t\t\toplus_bypass_active = 0;\n"
        "\t} else {\n"
        "\t\toplus_bypass_active = 0;\n"
        "\t}\n"
        "\n"
        "apply_vote:\n"
        "\tif (chg_disable_votable) {\n"
        "\t\tvote(chg_disable_votable, OVERCHARGE_VOTER, overcharge_cut, 0);\n"
        "\t\tvote(chg_disable_votable, BYPASS_CHG_VOTER, !!oplus_bypass_active, 0);\n"
        "\t}\n"
        "\tif (cp_disable_votable) {\n"
        "\t\tvote(cp_disable_votable, OVERCHARGE_VOTER, overcharge_cut, 0);\n"
        "\t\tvote(cp_disable_votable, BYPASS_CHG_VOTER, !!oplus_bypass_active, 0);\n"
        "\t}\n"
        "}\n\n"
        "static void status_change_work(struct work_struct *work)",
        "step-chg-jeita handle_overcharge_protect helper",
    )

    # 5. Invoke handle_overcharge_protect(chip) in status_change_work()
    step = replace_once(
        step,
        "\t\t\t} else if (soc_vote_flag) {\n"
        "\t\t\t\tvote(chip->fcc_votable, SOC_CHG_VOTER, false, 0);\n"
        "\t\t\t\tsoc_vote_flag = false;\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n\n"
        "\t/* Remove stale votes on USB removal */",
        "\t\t\t} else if (soc_vote_flag) {\n"
        "\t\t\t\tvote(chip->fcc_votable, SOC_CHG_VOTER, false, 0);\n"
        "\t\t\t\tsoc_vote_flag = false;\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n\n"
        "\thandle_overcharge_protect(chip);\n\n"
        "\t/* Remove stale votes on USB removal */",
        "step-chg-jeita invoke handle_overcharge_protect in status_change_work",
    )

    step_path.write_text(step, encoding="utf-8")


def patch_sweet_dtbo() -> None:
    """Tune sweet DTBO overlay (sweet-sdmmagpie.dtsi) warm charging mitigation tables."""
    sweet_dtsi_path = pathlib.Path("arch/arm64/boot/dts/qcom/xiaomi/sweet/sweet-sdmmagpie.dtsi")
    if not sweet_dtsi_path.is_file():
        print("   - sweet-sdmmagpie.dtsi not found; skipping DTBO tuning")
        return

    print("-> Patching arch/arm64/boot/dts/qcom/xiaomi/sweet/sweet-sdmmagpie.dtsi (dtbo.img)...")
    dtsi = sweet_dtsi_path.read_text(encoding="utf-8")

    # Align pm6150_charger thermal mitigation levels 10..15 (>=40.5C..>=43.5C) across
    # all charging modes (main, icl, dcp, qc2, qc3-normal, qc3-cp, pd-base, pps-cp)
    # while leaving levels 0..9 (<40.5C full-speed charging) completely stock.
    dtsi = replace_once(
        dtsi,
        "\tqcom,thermal-mitigation = <6000000 5000000 4500000 4000000 3500000 3000000 2900000\n"
        "\t\t\t\t   2800000 2600000 2400000 2200000 2000000 1800000 1500000\n"
        "\t\t\t\t   1000000 500000>;\n"
        "\tqcom,thermal-mitigation-icl\n"
        "\t\t\t\t = <3000000 3000000 3000000 2400000 2200000 2100000 2000000\n"
        "\t\t\t\t   2000000 2000000 1900000 1800000 1600000 1500000 1300000\n"
        "\t\t\t\t   1300000 750000>;\n"
        "\tqcom,thermal-mitigation-dcp\n"
        "\t\t\t\t= <1800000 1800000 1800000 1800000 1800000 1800000 1800000\n"
        "\t\t\t\t   1800000 1800000 1700000 1600000 1400000 1200000 1100000\n"
        "\t\t\t\t   1100000 1000000>;\n"
        "\tqcom,thermal-mitigation-qc2\n"
        "\t\t\t\t= <1500000 1500000 1500000 1500000 1450000 1400000 1350000\n"
        "\t\t\t\t   1300000 1150000 1100000 1000000 900000 850000 750000\n"
        "\t\t\t\t   650000 500000>;\n"
        "\tqcom,thermal-fcc-qc3-normal\n"
        "\t\t\t\t= <6000000 5000000 4500000 4000000 3500000 3000000 2900000\n"
        "\t\t\t\t   2800000 2700000 2600000 2400000 2200000 2000000 2000000\n"
        "\t\t\t\t   750000 700000>;\n"
        "\tqcom,thermal-fcc-qc3-cp\n"
        "\t\t\t\t= <6000000 5000000 4500000 4000000 3500000 3300000 3200000\n"
        "\t\t\t\t   3100000 3000000 2800000 2600000 2400000 2200000 2000000\n"
        "\t\t\t\t   2000000 200000>;\n"
        "\tqcom,thermal-mitigation-pd-base\n"
        "\t\t\t\t= <6000000 5000000 4500000 4000000 3400000 3300000 3200000\n"
        "\t\t\t\t   3100000 3000000 2800000 2600000 2400000 2200000 2000000\n"
        "\t\t\t\t   1000000 700000>;\n"
        "\tqcom,thermal-fcc-pps-cp\n"
        "\t\t\t\t= <6000000 5500000 5000000 4500000 4100000 3900000 3500000\n"
        "\t\t\t\t   3200000 3100000 2800000 2600000 2400000 2200000 2000000\n"
        "\t\t\t\t   1000000 700000>;",
        "\tqcom,thermal-mitigation = <6000000 5000000 4500000 4000000 3500000 3000000 2900000\n"
        "\t\t\t\t   2800000 2600000 2400000 2000000 1600000 1300000 1000000\n"
        "\t\t\t\t   600000 300000>;\n"
        "\tqcom,thermal-mitigation-icl\n"
        "\t\t\t\t = <3000000 3000000 3000000 2400000 2200000 2100000 2000000\n"
        "\t\t\t\t   2000000 2000000 1900000 1600000 1400000 1200000 1000000\n"
        "\t\t\t\t   750000 500000>;\n"
        "\tqcom,thermal-mitigation-dcp\n"
        "\t\t\t\t= <1800000 1800000 1800000 1800000 1800000 1800000 1800000\n"
        "\t\t\t\t   1800000 1800000 1700000 1400000 1200000 1000000 800000\n"
        "\t\t\t\t   600000 400000>;\n"
        "\tqcom,thermal-mitigation-qc2\n"
        "\t\t\t\t= <1500000 1500000 1500000 1500000 1450000 1400000 1350000\n"
        "\t\t\t\t   1300000 1150000 1100000 1000000 850000 700000 600000\n"
        "\t\t\t\t   500000 300000>;\n"
        "\tqcom,thermal-fcc-qc3-normal\n"
        "\t\t\t\t= <6000000 5000000 4500000 4000000 3500000 3000000 2900000\n"
        "\t\t\t\t   2800000 2700000 2600000 2000000 1600000 1300000 1000000\n"
        "\t\t\t\t   600000 300000>;\n"
        "\tqcom,thermal-fcc-qc3-cp\n"
        "\t\t\t\t= <6000000 5000000 4500000 4000000 3500000 3300000 3200000\n"
        "\t\t\t\t   3100000 3000000 2800000 2000000 1600000 1200000 900000\n"
        "\t\t\t\t   500000 200000>;\n"
        "\tqcom,thermal-mitigation-pd-base\n"
        "\t\t\t\t= <6000000 5000000 4500000 4000000 3400000 3300000 3200000\n"
        "\t\t\t\t   3100000 3000000 2800000 2000000 1600000 1300000 1000000\n"
        "\t\t\t\t   600000 300000>;\n"
        "\tqcom,thermal-fcc-pps-cp\n"
        "\t\t\t\t= <6000000 5500000 5000000 4500000 4100000 3900000 3500000\n"
        "\t\t\t\t   3200000 3100000 2800000 2200000 1800000 1400000 1000000\n"
        "\t\t\t\t   600000 300000>;",
        "sweet-sdmmagpie.dtsi warm pm6150_charger thermal mitigation levels",
    )

    sweet_dtsi_path.write_text(dtsi, encoding="utf-8")


def patch_droidspaces_compat() -> None:
    """Apply Droidspaces-OSS non-GKI kernel patches (cgroup prefix symlinks & optional xt_qtaguid panic fix)."""
    print("-> Applying Droidspaces-OSS non-GKI kernel compatibility patches...")

    # 1. Restore cgroup file prefix symlinks (e.g. cpuset.cpus -> cpus) when mounted with CGRP_ROOT_NOPREFIX
    cgroup_path = pathlib.Path("kernel/cgroup/cgroup.c")
    if not cgroup_path.is_file():
        print(f"ERROR: {cgroup_path} not found", file=sys.stderr)
        sys.exit(1)

    cgroup = cgroup_path.read_text(encoding="utf-8")
    cgroup = replace_once(
        cgroup,
        "\t\tcfile->kn = kn;\n"
        "\t\tspin_unlock_irq(&cgroup_file_kn_lock);\n"
        "\t}\n"
        "\n"
        "\treturn 0;\n"
        "}\n",
        "\t\tcfile->kn = kn;\n"
        "\t\tspin_unlock_irq(&cgroup_file_kn_lock);\n"
        "\t}\n"
        "\n"
        "\tif (cft->ss && (cgrp->root->flags & CGRP_ROOT_NOPREFIX) &&\n"
        "\t    !(cft->flags & CFTYPE_NO_PREFIX)) {\n"
        "\t\tsnprintf(name, CGROUP_FILE_NAME_MAX, \"%s.%s\", cft->ss->name, cft->name);\n"
        "\t\tkernfs_create_link(cgrp->kn, name, kn);\n"
        "\t}\n"
        "\n"
        "\treturn 0;\n"
        "}\n",
        "cgroup.c restore CGRP_ROOT_NOPREFIX file prefix symlinks for Droidspaces/LXC",
    )
    cgroup_path.write_text(cgroup, encoding="utf-8")

    # 2. Optional xt_qtaguid null-devstats panic fix (absent on 4.14 trees that dropped xt_qtaguid for eBPF)
    qtaguid_path = pathlib.Path("net/netfilter/xt_qtaguid.c")
    if qtaguid_path.is_file():
        qtaguid = qtaguid_path.read_text(encoding="utf-8")
        qtaguid = replace_optional(
            qtaguid,
            "\tstruct rtnl_link_stats64 dev_stats, *stats;\n"
            "\tstruct rtnl_link_stats64 no_dev_stats = {0};\n\n\n"
            "\tiface_entry = list_entry(v, struct iface_stat, list);\n\n"
            "\tif (iface_entry->active) {\n"
            "\t\tstats = dev_get_stats(iface_entry->net_dev,\n"
            "\t\t\t\t      &dev_stats);\n"
            "\t} else {\n"
            "\t\tstats = &no_dev_stats;\n"
            "\t}",
            "\tstruct rtnl_link_stats64 *stats;\n"
            "\tstruct rtnl_link_stats64 no_dev_stats = {0};\n\n\n"
            "\tiface_entry = list_entry(v, struct iface_stat, list);\n\n"
            "\tstats = &no_dev_stats;",
            "xt_qtaguid.c avoid dev_get_stats panic in iface_stat_fmt_proc_show",
        )
        qtaguid_path.write_text(qtaguid, encoding="utf-8")
    else:
        print("   - net/netfilter/xt_qtaguid.c not present; skipping optional xt_qtaguid patch")


def main() -> None:
    print("==> Applying upstream kernel source patches...")
    patch_zram_sysctl()
    patch_bakasu_key_permission()
    patch_smb5_charging()
    patch_step_chg_jeita()
    patch_sweet_dtbo()
    patch_ln8000_charger()
    patch_pd_policy_manager()
    patch_thermal_sched_cooling()
    patch_rcu_nohz_compat()
    patch_sched_tracepoints()
    patch_vidc_tracepoints()
    patch_active_drain()
    patch_device_kernel_bugs()
    patch_touchscreen_charger_jitter()
    patch_droidspaces_compat()
    print("==> All source patches applied successfully!")


if __name__ == "__main__":
    main()
