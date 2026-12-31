#!/usr/bin/env python3
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
SRC_TEST = ROOT / "tests" / "FULL01"
DST_H01 = ROOT / "tests" / "H01"
ORACLE = ROOT / "script" / "oracle_validator.py"


def main() -> None:
    if DST_H01.exists():
        shutil.rmtree(DST_H01)
    DST_H01.mkdir(parents=True)
    exp_files_dir = DST_H01 / "expected_files"
    exp_files_dir.mkdir()

    # 只複製純輸入檔 (不帶 state_*.txt)
    input_names = set()
    for p in SRC_TEST.iterdir():
        if p.is_file() and (p.name == "input.txt" or p.name.startswith(("stock_", "load_"))):
            shutil.copy2(p, DST_H01 / p.name)
            input_names.add(p.name)

    # 用 Oracle 在隔離暫存目錄執行，產生標準輸出與預期存檔
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        for name in input_names:
            shutil.copy2(DST_H01 / name, td / name)
        res = subprocess.run(
            [sys.executable, str(ORACLE)],
            input=(td / "input.txt").read_bytes(),
            cwd=td,
            capture_output=True,
            check=True,
        )
        (DST_H01 / "expected_output.txt").write_bytes(res.stdout)
        for p in td.iterdir():
            if p.is_file() and p.name not in input_names:
                shutil.copy2(p, exp_files_dir / p.name)

    print(f"Packed {DST_H01} with {len(list(exp_files_dir.iterdir()))} expected_files.")


if __name__ == "__main__":
    main()