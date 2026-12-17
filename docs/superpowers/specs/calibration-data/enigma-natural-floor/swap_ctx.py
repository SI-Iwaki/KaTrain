import sys, re
path = sys.argv[1]
lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
for i, l in enumerate(lines):
    if "に差し替えました" in l:
        j = i
        while j > 0 and "Generating move using" not in lines[j]:
            j -= 1
        print("=" * 100)
        print(f"line {i}")
        for k in range(j, i + 1):
            s = lines[k]
            if ("Strategy]" in s or "盤面監視" in s or "差し替" in s or "Move generation" in s) and "Ponder" not in s and "Waiting" not in s and "Regular analysis" not in s:
                print(s[:300])
