"""Linux 로컬 실험에서 지정한 프로세스의 CPU·RSS와 루프백 송신량을 읽는다."""

import os
import re
import time
from pathlib import Path


def process(pid):
    # comm은 공백과 괄호를 포함할 수 있다. utime, stime, starttime, rss를 사용한다.
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    seconds = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    rss = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
    return fields[19], seconds, rss


def transmitted():
    for line in Path("/proc/net/dev").read_text().splitlines():
        if line.strip().startswith("lo:"):
            return int(line.split(":")[1].split()[8])
    raise OSError("로컬 네트워크 정보 없음")


def memory_fraction(proc=Path("/proc/self")):
    # cgroup v2의 현재 경로와 모든 상위 한도 중 사용률이 가장 높은 것을 확인한다.
    membership = (proc / "cgroup").read_text().splitlines()
    group = next((Path(line[3:]) for line in membership if line.startswith("0::")), None)
    if group is None or ".." in group.parts:
        return None
    ratios = []
    for line in (proc / "mountinfo").read_text().splitlines():
        if " - cgroup2 " not in line:
            continue
        root, mount = (
            Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), x)) for x in line.split()[3:5]
        )
        if not group.is_relative_to(root):
            continue
        current = mount / group.relative_to(root)
        while True:
            ratio = group_fraction(current)
            if ratio is not None:
                ratios.append(ratio)
            if current == mount:
                break
            current = current.parent
    return max(ratios, default=None)


def group_fraction(root):
    if not (root / "memory.max").exists():
        return None
    limit = (root / "memory.max").read_text().strip()
    if limit == "max":
        return None
    current = int((root / "memory.current").read_text())
    inactive = dict(line.split() for line in (root / "memory.stat").read_text().splitlines())
    return max(0, current - int(inactive.get("inactive_file", 0))) / max(1, int(limit))


class Resources:
    def __init__(self, pids):
        self.pids = {**pids, "generator": os.getpid()}
        self.start = time.monotonic()
        self.baseline = {key: process(pid) for key, pid in self.pids.items()}
        self.peak = {key: row[2] for key, row in self.baseline.items()}
        self.initial_tx = transmitted()
        self.last = self.baseline
        self.last_tx = self.initial_tx
        self.elapsed = 0
        self.max_memory = None

    def sample(self):
        for key, pid in self.pids.items():
            row = process(pid)
            if self.baseline[key][0] != row[0]:
                raise OSError("모니터링 프로세스 교체")
            self.peak[key] = max(self.peak[key], row[2])
            self.last = {**self.last, key: row}
        self.last_tx = transmitted()
        self.elapsed = time.monotonic() - self.start
        ratio = memory_fraction()
        if ratio is not None:
            self.max_memory = max(self.max_memory or 0, ratio)
            if ratio >= 0.85:
                raise MemoryError("메모리 안전 한도 도달")

    def report(self):
        return {
            "sample_seconds": round(self.elapsed, 3),
            "loopback_tx_bytes": self.last_tx - self.initial_tx,
            "peak_cgroup_pct": None if self.max_memory is None else round(100 * self.max_memory, 2),
            "processes": {
                name: {
                    "peak_rss_mib": round(size / 2**20, 2),
                    "mean_cpu_cores": round(
                        (self.last[name][1] - self.baseline[name][1]) / self.elapsed, 3
                    )
                    if self.elapsed
                    else None,
                }
                for name, size in self.peak.items()
            },
        }
