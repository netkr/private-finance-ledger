#!/usr/bin/env python3
"""
Backup the ledger.db with timestamp. Sets 0600 on copy.
Uses SQLite's online backup API so data still in the WAL file is included
(a plain file copy of ledger.db can miss recent commits in WAL mode).
"""

import sys
import os
import sqlite3
import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import get_data_dir, get_db_path, set_file_permissions


def backup_db(data_dir: str = None, verbose: bool = True) -> str:
    data_dir = get_data_dir(data_dir)
    db_path = get_db_path(data_dir)
    if not os.path.exists(db_path):
        print(f"数据库不存在: {db_path}，无需备份。")
        return ""
    backups_dir = os.path.join(data_dir, "backups")

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = os.path.join(backups_dir, f"ledger_{ts}.db")

    # Create the target file with 0600 before writing any data into it
    fd = os.open(backup_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(backup_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    set_file_permissions(backup_path, 0o600)

    if verbose:
        print(f"备份已创建: {backup_path}（{os.path.getsize(backup_path)} 字节）")
    return backup_path


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="备份私人账本数据库")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    backup_db(args.data_dir, verbose=not args.quiet)
