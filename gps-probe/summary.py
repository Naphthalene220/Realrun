"""Summarize the latest quality probe session in a saved logcat file."""
from collections import Counter
from pathlib import Path
import sys

lines = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
events = [line.split("GpsProbe: ", 1)[1] for line in lines if "GpsProbe: " in line]
starts = [i for i, line in enumerate(events) if line.startswith("Start ")]
if not starts:
    sys.exit("未找到 Start，请确认日志包含本轮采样的开头。")
events = events[starts[-1]:]
print(events[0])
for source, fields in (("GPS", "acc visible used"), ("AMap", "acc code type"),
                       ("Quality", "status sdkSv wifi network")):
    counts = Counter()
    for line in events:
        if line.startswith(source + " "):
            values = dict(item.split("=", 1) for item in line.split() if "=" in item)
            counts[tuple(values.get(k, "-") for k in fields.split())] += 1
    print(source, fields, "count")
    for values, count in counts.items():
        print(" ", *values, count)
print(events[-1] if events[-1].startswith("End ") else "缺少结束记录，本轮统计可能不完整。")
