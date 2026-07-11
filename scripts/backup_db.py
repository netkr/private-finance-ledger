#!/usr/bin/env python3
"""
Backup the ledger.db with timestamp. Sets 0600 on copy.
"""

import sys
import os
import shutil
import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import get_data_dir, get_db_path, set_file_permissions, expand_path

def backup_db(data_dir: str = None, verbose: bool = True) -> str:
    data_dir = data_dir or get_data_dir()
    db_path = get_db_path(data_dir)
    if not os.path.exists(db_path):
        print(f"No DB found at {db_path}. Nothing to backup.")
        return ""
    backups_dir = os.path.join(data_dir, "backups")
    os.makedirs(backups_dir, mode=0o700, exist_ok=True)

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_name = f"ledger_{ts}.db"
    backup_path = os.path.join(backups_dir, backup_name)

    shutil.copy2(db_path, backup_path)
    set_file_permissions(backup_path, 0o600)

    if verbose:
        print(f"Backup created: {backup_path}")
        print(f"Size: {os.path.getsize(backup_path)} bytes")
    return backup_path

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    bp = backup_db(args.data_dir, verbose=not args.quiet)
    if bp:
        print(f"Backup complete: {bp}")
