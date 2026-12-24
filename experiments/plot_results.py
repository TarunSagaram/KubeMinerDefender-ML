#!/usr/bin/env python3
"""Draw the README charts from the result CSV files, as SVG in a light and a dark version.
Standard library only.  usage: python experiments/plot_results.py"""
import csv
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
THEMES = {
    "light": {"surface": "#ffffff", "text": "#191919", "muted": "#666666", "grid": "#e8e8e8",
              "edge": "#e0e0e0", "s": ["#257de0", "#f47230", "#00b894"]},
    "dark": {"surface": "#191919", "text": "#efefef", "muted": "#9c9c9c", "grid": "#2f2f2f",
             "edge": "#333333", "s": ["#338ced", "#e76624", "#00a888"]},
}
W = 820


def read(version, name):
    with open(ROOT / "results" / version / name, newline="") as f:
        return list(csv.DictReader(f))


def read_overhead(version):
    """(CPU percent, memory MiB) without and with the defense. The first column holds unquoted commas."""
    lines = (ROOT / "results" / version / "overhead.csv").read_text().splitlines()[1:]
    return [tuple(float(v) for v in line.rsplit(",", 2)[1:]) for line in lines]


class Chart:
    def __init__(self, theme, height, title, subtitle, legend):
        self.t, self.h, self.parts = THEMES[theme], height, []
        self.rect(0.5, 0.5, W - 1, height - 1, self.t["surface"], rx=8, stroke=self.t["edge"])
        self.text(24, 32, title, size=17, weight=600)
        self.text(24, 53, subtitle, color="muted")
        x = 24
        for i, name in enumerate(legend):
            self.rect(x, 69, 12, 12, self.t["s"][i], rx=3)
            self.text(x + 18, 80, name)
            x += 18 + 7 * len(name) + 28

    def rect(self, x, y, w, h, fill, rx=0, stroke=None):
        edge = f' stroke="{stroke}"' if stroke else ""
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}"{edge}/>')

    def column(self, x, base, w, h, fill):
        """A column with a rounded top and a square foot."""
        h = max(h, 1.5)
        r = min(4, h, w / 2)
        self.parts.append(f'<path d="M{x:.1f} {base:.1f}v{-(h - r):.1f}q0 {-r:.1f} {r:.1f} {-r:.1f}h{w - 2 * r:.1f}'
                          f'q{r:.1f} 0 {r:.1f} {r:.1f}v{h - r:.1f}z" fill="{fill}"/>')

    def text(self, x, y, s, size=13, color="text", anchor="start", weight=400):
        s = s.replace("&", "&amp;").replace("<", "&lt;")
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{self.t[color]}" '
                          f'text-anchor="{anchor}" font-weight="{weight}">{s}</text>')

    def grid(self, left, right, base, top, maximum, step, fmt="{:.0f}"):
        for i in range(int(round(maximum / step)) + 1):
            y = base - (base - top) * i * step / maximum
            self.rect(left, y - 0.5, right - left, 1, self.t["grid"])
            self.text(left - 8, y + 4, fmt.format(i * step), size=12, color="muted", anchor="end")

    def save(self, name):
        body = "\n".join(self.parts)
        (OUT / name).write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {self.h}" width="{W}" height="{self.h}" '
            f'font-family="{FONT}">\n{body}\n</svg>\n', encoding="utf-8", newline="\n")


def cpu_used(theme):
    paper = {int(r["second_of_minute"]): float(r["cpu_seconds_used"]) for r in read("baseline", "cpu.csv")}
    ours = {int(r["second_of_minute"]): float(r["cpu_seconds_used"]) for r in read("final", "cpu.csv")}
    c = Chart(theme, 380, "CPU a busy miner used before it was removed",
              "CPU seconds, miner limited to 0.25 CPU. Four runs, started at different points in the minute.",
              ["Paper's pipeline", "Improved"])
    left, right, base, top, high = 60, W - 24, 325, 110, 12
    c.grid(left, right, base, top, high, 3)
    band = (right - left) / len(paper)
    for n, second in enumerate(sorted(paper)):
        mid = left + band * (n + 0.5)
        for i, value in enumerate((paper[second], ours[second])):
            x, h = mid - 25 + i * 26, (base - top) * value / high
            c.column(x, base, 24, h, c.t["s"][i])
            c.text(x + 12, base - h - 7, f"{value:g}", size=12, anchor="middle")
        c.text(mid, base + 20, f"started at second {second}", size=12, color="muted", anchor="middle")
    c.save(f"cpu-used-{theme}.svg")


def time_to_stop(theme):
    def series(version, column, scale=1.0):
        return sorted((int(r["second_of_minute"]), float(r[column]) * scale) for r in read(version, "timing.csv"))

    lines = [series("baseline", "start_to_pod_gone_s"), series("final", "start_to_pod_gone_s"),
             series("final", "start_to_cpu_lowered_ms", 0.001)]
    c = Chart(theme, 420, "Time until the miner is stopped",
              "Seconds from process start, 20 miners started across the one-minute cleanup cycle.",
              ["Paper: pod gone", "Improved: pod gone", "Improved: CPU cut to 10m"])
    left, right, base, top, high = 60, W - 24, 360, 108, 80
    c.grid(left, right, base, top, high, 20)

    def px(second):
        return left + 14 + (right - left - 28) * second / 57

    for i, points in enumerate(lines):
        xy = [(px(s), base - (base - top) * v / high) for s, v in points]
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
        c.parts.append(f'<polyline points="{path}" fill="none" stroke="{c.t["s"][i]}" stroke-width="2" '
                       'stroke-linejoin="round" stroke-linecap="round"/>')
        for x, y in xy:
            c.parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{c.t["s"][i]}" '
                           f'stroke="{c.t["surface"]}" stroke-width="2"/>')
    for second in range(0, 58, 6):
        c.text(px(second), base + 19, str(second), size=12, color="muted", anchor="middle")
    c.text((left + right) / 2, base + 42, "second of the minute in which the miner started", size=12,
           color="muted", anchor="middle")
    c.save(f"time-to-stop-{theme}.svg")


def overhead(theme):
    paper, ours = read_overhead("baseline"), read_overhead("final")
    c = Chart(theme, 360, "What the defense itself costs",
              "Average of 20 samples of the whole cluster, before and after installing the defense.",
              ["Paper's pipeline", "Improved"])
    panels = [("CPU, percent of one CPU", 0, 40, 10, 60), ("Memory, MiB", 1, 2400, 600, W / 2 + 46)]
    base, top = 305, 130
    for title, column, high, step, left in panels:
        right = left + 325
        c.text(left - 36, 112, title, weight=600)
        c.grid(left, right, base, top, high, step)
        for n, label in enumerate(("without the defense", "with the defense")):
            mid = left + (right - left) * (n + 0.5) / 2
            for i, rows in enumerate((paper, ours)):
                value = rows[n][column]
                x, h = mid - 25 + i * 26, (base - top) * value / high
                c.column(x, base, 24, h, c.t["s"][i])
                c.text(x + 12 + (-4 if i == 0 else 4), base - h - 7, f"{value:g}", size=12, anchor="middle")
            c.text(mid, base + 20, label, size=12, color="muted", anchor="middle")
    c.save(f"overhead-{theme}.svg")


def training(theme):
    text = (ROOT / "results" / "ml" / "training.txt").read_text(encoding="utf-8")
    found = re.findall(r"epoch +(\d+)/\d+: train loss \S+ accuracy (\S+) \| validation loss \S+ accuracy (\S+)", text)
    rows = [(int(e), 100 * float(a), 100 * float(b)) for e, a, b in found]
    c = Chart(theme, 380, "The model while it learned",
              "Percent of 10-second windows judged correctly, by epoch. Validation runs were not trained on.",
              ["Training", "Validation"])
    left, right, base, top = 60, W - 24, 320, 108
    c.grid(left, right, base, top, 100, 25)

    def px(epoch):
        return left + 14 + (right - left - 28) * epoch / 60

    for i in (0, 1):
        xy = [(px(r[0]), base - (base - top) * r[i + 1] / 100) for r in rows]
        c.parts.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in xy)}" fill="none" '
                       f'stroke="{c.t["s"][i]}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
        for x, y in xy:
            c.parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{c.t["s"][i]}" '
                           f'stroke="{c.t["surface"]}" stroke-width="2"/>')
    for epoch in range(0, 61, 10):
        c.text(px(epoch), base + 19, str(epoch), size=12, color="muted", anchor="middle")
    c.text((left + right) / 2, base + 42, "epoch", size=12, color="muted", anchor="middle")
    c.save(f"ml-training-{theme}.svg")


def attacks(theme):
    rows = json.loads((ROOT / "results" / "ml" / "attacks.json").read_text())
    names = {"xmrig-pool": "plain XMRig", "disguised": "renamed", "xmrig-slow10": "slowed", "mixed-node": "in a web server",
             "own-miner": "written anew", "stop-and-go": "stop and go", "decoy": "behind a decoy"}
    rounds = max(r["round"] for r in rows) + 1
    c = Chart(theme, 360, "Which level catches which miner",
              f"Rounds, out of {rounds}, in which each miner was noticed.", ["Rules only", "Model only", "Both together"])
    left, right, base, top = 60, W - 24, 305, 118
    c.grid(left, right, base, top, rounds, 1)
    band = (right - left) / len(names)
    for n, (program, label) in enumerate(names.items()):
        mine = [r for r in rows if r["program"] == program]
        mid = left + band * (n + 0.5)
        for i, test in enumerate((lambda r: r["rules"], lambda r: r["model"], lambda r: r["rules"] or r["model"])):
            value = sum(bool(test(r)) for r in mine)
            x = mid - 32 + i * 22
            if value:
                c.column(x, base, 20, (base - top) * value / rounds, c.t["s"][i])
            else:
                c.text(x + 10, base - 6, "0", size=12, color="muted", anchor="middle")
        c.text(mid, base + 20, label, size=12, color="muted", anchor="middle")
    c.save(f"ml-attacks-{theme}.svg")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for theme in THEMES:
        cpu_used(theme)
        time_to_stop(theme)
        overhead(theme)
        training(theme)
        if (ROOT / "results" / "ml" / "attacks.json").exists():
            attacks(theme)
    print("\n".join(sorted(p.name for p in OUT.glob("*.svg"))))
