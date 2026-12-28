"""Sao lưu mọi tệp .db trong lúc bot vẫn chạy, giữ 7 bản gần nhất. Dữ liệu khách đã xoá vì vậy còn trong bản sao thêm tối đa 7 ngày."""

import sqlite3
import sys
import time
from pathlib import Path

KEEP = 7
data, out = map(Path, sys.argv[1:3])
out.mkdir(parents=True, exist_ok=True)
for junk in out.glob("*.part"):
    junk.unlink()
for path in sorted(data.glob("*.db")):
    target = out / f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}.db"
    part = target.with_suffix(".part")  # bản hỏng giữa chừng không bao giờ được tính là một bản sao lưu
    source, copy = sqlite3.connect(path), sqlite3.connect(part)
    try:
        source.backup(copy)
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok", path
    finally:
        source.close()
        copy.close()
    part.replace(target)
    for old in sorted(out.glob(f"{path.stem}-*.db"))[:-KEEP]:
        old.unlink()
    print("đã sao lưu", target.name)
