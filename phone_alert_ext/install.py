# -*- coding: utf-8 -*-
"""一键安装 / 卸载电话告警扩展。

    python -m phone_alert_ext.install --status    # 查看当前状态
    python -m phone_alert_ext.install --apply     # 安装（自动备份 main.py）
    python -m phone_alert_ext.install --revert    # 卸载（还原备份）

安装只向 main.py 插入一个带标记的代码块（5 行），
界面控件与业务逻辑全部由扩展包在运行时挂载，
因此 ui/dashboard.py 等文件保持零改动。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

BEGIN = "# >>> PHONE_ALERT_EXT:BEGIN"
END = "# <<< PHONE_ALERT_EXT:END"
ANCHOR = 'if __name__ == "__main__":'
BACKUP_SUFFIX = ".phone_alert.bak"

BLOCK_LINES = [
    BEGIN + " (auto-generated; run `python -m phone_alert_ext.install --revert` to remove)",
    "try:",
    "    from phone_alert_ext.integration import install_phone_alert",
    "    install_phone_alert(Controller)",
    "except Exception as _phone_alert_exc:  # 扩展缺失时不影响主程序",
    '    print(f"[phone_alert_ext] skipped: {_phone_alert_exc}")',
    END,
]


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def main_file() -> Path:
    return project_root() / "main.py"


def read_text(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def write_text(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def is_installed(text: str) -> bool:
    return BEGIN in text


def do_status() -> int:
    path = main_file()
    if not path.exists():
        print(f"[错误] 未找到 {path}")
        return 1
    text = read_text(path)
    backup = path.with_suffix(path.suffix + BACKUP_SUFFIX)
    print(f"main.py      : {path}")
    print(f"已安装       : {'是' if is_installed(text) else '否'}")
    print(f"备份文件     : {'存在 ' + backup.name if backup.exists() else '无'}")
    return 0


def do_apply() -> int:
    path = main_file()
    text = read_text(path)

    if is_installed(text):
        print("[跳过] 电话告警扩展已经安装。")
        return 0
    if ANCHOR not in text:
        print(f"[错误] 在 main.py 中找不到入口标记: {ANCHOR}")
        return 1

    backup = path.with_suffix(path.suffix + BACKUP_SUFFIX)
    if not backup.exists():
        shutil.copyfile(path, backup)
        print(f"[备份] {backup.name}")

    newline = "\r\n" if "\r\n" in text else "\n"
    block = newline.join(BLOCK_LINES) + newline + newline

    index = text.find(ANCHOR)
    line_start = text.rfind("\n", 0, index) + 1
    write_text(path, text[:line_start] + block + text[line_start:])

    print("[完成] 已在 main.py 注入扩展入口。")
    print("下一步：设置环境变量 STEPONEAI_API_KEY，然后 python main.py")
    return 0


def do_revert() -> int:
    path = main_file()
    backup = path.with_suffix(path.suffix + BACKUP_SUFFIX)

    if backup.exists():
        shutil.copyfile(backup, path)
        backup.unlink()
        print("[完成] 已从备份还原 main.py，扩展已卸载。")
        return 0

    text = read_text(path)
    if not is_installed(text):
        print("[跳过] 未检测到已安装的扩展。")
        return 0

    start = text.find(BEGIN)
    line_start = text.rfind("\n", 0, start) + 1
    end_index = text.find(END, start)
    if end_index == -1:
        print("[错误] 标记块不完整，请手动检查 main.py。")
        return 1
    end_line = text.find("\n", end_index)
    tail = "" if end_line == -1 else text[end_line + 1:]
    write_text(path, text[:line_start] + tail)
    print("[完成] 已按标记移除扩展代码块。")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="电话告警扩展：安装 / 卸载 / 查看状态"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="安装扩展")
    group.add_argument("--revert", action="store_true", help="卸载扩展并还原")
    group.add_argument("--status", action="store_true", help="查看安装状态")
    args = parser.parse_args(argv)

    if args.apply:
        return do_apply()
    if args.revert:
        return do_revert()
    return do_status()


if __name__ == "__main__":
    sys.exit(main())