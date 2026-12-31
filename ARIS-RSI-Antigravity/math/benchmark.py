"""Compare an identical one-hop packet before/after adding unrelated goals."""
from contextlib import closing
from pathlib import Path
import math
import platform
import sqlite3
import statistics
from tempfile import TemporaryDirectory
import time

from memory import build, connect, pack, packet

runs=300
source=Path(__file__).with_name("demo.jsonl")
results=[]
reference=None
with TemporaryDirectory() as d:
    for extra in (0,10000):
        data=Path(d)/"data.jsonl"
        db=Path(d)/"index.sqlite"
        with data.open("w",encoding="utf-8") as out:
            out.write(source.read_text(encoding="utf-8"))
            for i in range(extra):
                out.write(pack({"id":f"U{i}@1","ctx":"OPT@1","kind":"goal",
                                "name":f"无关目标 {i}","statement":f"独立检索测试样本 {i}"})+"\n")
        start=time.perf_counter()
        count=build(data,db)["indexed"]
        build_s=time.perf_counter()-start
        with closing(connect(db)) as c:
            def query():
                return pack(packet(c,"OPT@1","T@2",4096)).encode("utf-8")
            for _ in range(20):
                response=query()
            if reference is None:reference=response
            assert response==reference
            latency=[]
            for _ in range(runs):
                start=time.perf_counter_ns()
                current=query()
                latency.append((time.perf_counter_ns()-start)/1e6)
                assert current==reference
            results.append({"records":count,"extra_unrelated_goals":extra,
                            "source_bytes":data.stat().st_size,"packet_bytes":len(response),
                            "rebuild_seconds":round(build_s,4),
                            "p50_ms":round(statistics.median(latency),4),
                            "p95_ms":round(sorted(latency)[math.ceil(runs*.95)-1],4)})
print(pack({"python":platform.python_version(),"sqlite":sqlite3.sqlite_version,
            "runs_per_case":runs,"warmups":20,"query":"OPT@1 / T@2, one hop incl. JSON serialization",
            "results":results}))
