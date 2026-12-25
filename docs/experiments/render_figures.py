"""Render the study aggregates to a fresh directory. Requires Matplotlib 3.11."""
import argparse
import json
from pathlib import Path

import matplotlib as mpl
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

INK = "#182737"
BLUE = "#23558b"
TEAL = "#007564"
GOLD = "#efb35b"
GRID = "#ccd5dc"


def plot(height):
    fig = Figure(figsize=(6.8, height), dpi=144)
    FigureCanvasAgg(fig)
    return fig


def horizontal(fig, rect, labels, limit, ticks, title, tick_labels=None):
    ax = fig.add_axes(rect)
    ax.set_yticks(range(len(labels)), labels)
    ax.set_ylim(len(labels) - .45, -.55)
    ax.set_xticks(ticks, labels=tick_labels)
    ax.set_xlim(*limit)
    ax.set_xlabel(title)
    ax.grid(axis="x")
    ax.tick_params(axis="y", length=0, pad=7)
    ax.spines["left"].set_visible(False)
    if limit[0] <= 0:
        ax.axvline(0, lw=.7, color="#697783", zorder=1)
    return ax


def value(ax, x, row, label, gap=4):
    ax.annotate(label, (x, row), (gap, 0), textcoords="offset points",
                va="center", ha="left" if gap > 0 else "right", fontsize=8.5,
                bbox=dict(fc="white", ec="none", pad=.35))


def key(ax, columns, height=1.01):
    ax.legend(loc="lower center", bbox_to_anchor=(.5, height),
              ncol=columns, frameon=False, borderaxespad=0, handlelength=1.6,
              handletextpad=.5, columnspacing=1.7)


def embedding(data):
    names = {
        "granite": "Granite 311M R2", "jina": "Jina v5 Nano Retrieval",
        "gemma": "EmbeddingGemma 2 Text", "qwen": "Qwen3 Embedding 0.6B",
        "large": "BGE Large Chinese", "bge-u8": "BGE Small U8",
        "bge-u8-fold": "BGE Small U8, lowercase", "bge-f32": "BGE Small F32",
        "e5-u8": "Multilingual E5 Small U8",
    }
    assert names.keys() == data["models"].keys()
    fig = plot(3.32)
    ax = horizontal(fig, [.267, .17, .70, .713], list(names.values()),
                    (101, 118), range(102, 119, 2), "Queries with the target in the top three")
    for i, name in enumerate(names):
        row = data["models"][name]
        a, b = row["dense_3"], row["hybrid_3"]
        ax.plot([a, b], [i, i], color="#8796a4", lw=1.4, zorder=2)
        # A smaller filled square fits inside the open circle for ties.
        ax.plot(a, i, "o", mfc="white", mec=BLUE, mew=1.35, ms=8,
                label="Dense" if not i else None)
        ax.plot(b, i, "s", color=TEAL, ms=4.1 if a == b else 6,
                label="Hybrid" if not i else None)
        value(ax, min(a, b), i, min(a, b), -7)
        if a != b:
            value(ax, max(a, b), i, max(a, b), 7)
    key(ax, 2)
    return fig


def decisions(data):
    fig = plot(2.05)
    ax = horizontal(fig, [.232, .27, .74, .54], list(data["models"]),
                    (0, 312), range(0, 301, 50), "Accepted claims")
    for i, row in enumerate(data["models"].values()):
        start = 0
        for field, label, color, pattern in [
            ("true_accept", "Full support", TEAL, ""),
            ("partial_accept", "Partial support", GOLD, "///"),
            ("unsupported_accept", "No support", INK, ""),
        ]:
            n = row[field]
            ax.barh(i, n, left=start, height=.58, color=color, hatch=pattern,
                    edgecolor="#734716", linewidth=0, label=label if not i else None)
            start += n
        assert start == row["accepted"]
        value(ax, start, i, str(start))
    key(ax, 3)
    return fig


def recall(data):
    rows = data["macro_sentence_recall_percent"]
    fig = plot(2.78)
    ax = fig.add_axes([.102, .20, .877, .662])
    ax.set_ylim(0, 100)
    ax.set_yticks(range(0, 101, 20))
    ax.set_ylabel("Mean sentence recall (%)")
    ax.set_xticks(range(len(rows)), [r["e5_tokens"] for r in rows])
    ax.set_xlabel("Reading budget per claim (E5 tokens)")
    ax.set_xlim(-.48, len(rows) - .52)
    ax.grid(axis="y")
    for j, (field, label, fill, edge, hatch) in enumerate([
        ("bm25", "BM25", "#cbd2d9", "#637282", ""),
        ("vector", "Dense", "#e8f3ff", BLUE, "///"),
        ("hybrid", "Hybrid", TEAL, TEAL, ""),
        ("anchored_graph", "Anchored graph", "#ffdb98", "#85561a", "xx"),
    ]):
        xs = [i + (j - 1.5) * .206 for i in range(len(rows))]
        ys = [r[field] for r in rows]
        bars = ax.bar(xs, ys, width=.17, color=fill, linewidth=.65,
                      hatch=hatch, edgecolor=edge, label=label)
        ax.bar_label(bars, fmt="%.2f", padding=2, fontsize=8,
                     bbox=dict(fc="white", ec="none", pad=.15))
    key(ax, 4)
    return fig


def passages(data):
    rows = sorted(data["comparisons"], key=lambda r: r["limit"])
    names = [f"{r['limit']}   {r['ranking']}" for r in rows]
    fig = plot(2.76)
    left = horizontal(fig, [.233, .21, .32, .64], names, (-8, 14), [-6, -3, 0, 3, 6, 9, 12],
                      "(a) Change in coverage (claims)")
    right = horizontal(fig, [.639, .21, .343, .64], [""] * len(rows), (-2350, 5000),
                       [-2000, 0, 2000, 4000], "(b) Change in body tokens",
                       ["−2,000", "0", "2,000", "4,000"])
    for ax in (left, right):
        ax.axhline(2.5, lw=.65, color="#acb9c6")
    for i, r in enumerate(rows):
        a, b = -r["lost"], r["gained"]
        assert a + b == r["targeted_covered"] - r["sequential_covered"]
        left.barh(i, a, height=.54, color=GOLD, hatch="///", edgecolor="#734716",
                  linewidth=0, label="Lost" if not i else None)
        left.barh(i, b, height=.54, color=TEAL, label="Gained" if not i else None)
        value(left, a, i, f"−{-a}", -3)
        value(left, b, i, f"+{b}", 3)
        cost = r["targeted_tokens"] - r["sequential_tokens"]
        right.barh(i, cost, height=.54, color=BLUE)
        value(right, cost, i, f"{cost:+,}".replace("-", "−"), 3 if cost > 0 else -3)
    key(left, 2)
    return fig


def reading(data):
    fig = plot(1.87)
    labels = ["Full passage", "Highest-ranked chunk", "Chunk plus targeted\nfollow-up"]
    left = horizontal(fig, [.243, .31, .347, .66], labels, (0, 265), range(0, 251, 50),
                      "(a) Input tokens per correct answer")
    right = horizontal(fig, [.661, .31, .314, .66], [""] * 3, (0, 105), range(0, 101, 25),
                       "(b) Accuracy (%)")
    for i, k in enumerate(("full", "first", "gap")):
        r = data["arms"][k]
        cost = r["input_tokens"] / r["correct"]
        assert round(cost, 2) == r["tokens_per_correct"]
        accuracy = 100 * r["correct"] / data["tasks"]
        for ax, x, c in [(left, cost, BLUE), (right, accuracy, TEAL)]:
            ax.barh(i, x, height=.47, color=c)
            value(ax, x, i, f"{x:.2f}")
    return fig


def reuse(rows):
    fig = plot(1.98)
    labels = []
    for r in rows:
        size = r["byte_limit"]
        unit, divisor = ("MiB", 2**20) if size >= 2**20 else ("KiB", 1024)
        labels.append(f"{size/divisor:g} {unit} ({r['entries']:,})")
    left = horizontal(fig, [.179, .29, .354, .68], labels, (0, 400), range(0, 401, 100),
                      "(a) Passage references")
    right = horizontal(fig, [.602, .29, .375, .68], [""] * len(rows),
                       (0, 255000), [0, 100000, 200000],
                       "(b) Bytes saved", ["0", "100,000", "200,000"])
    for i, r in enumerate(rows):
        assert r["net_bytes"] == r["raw_bytes"] - r["framed_bytes"]
        for ax, number, c in [(left, r["references"], BLUE), (right, r["net_bytes"], TEAL)]:
            if number:
                ax.barh(i, number, height=.5, color=c)
            value(ax, number, i, f"{number:,}")
    return fig


def render(source, output):
    data = json.loads((source / "summary.json").read_bytes())
    budget = json.loads((source / "passage-budget.json").read_bytes())
    figures = [embedding(data["embedding"]), decisions(data["support"]),
               recall(data["wice"]), passages(budget), reading(data["reading"]),
               reuse(data["replay"])]
    output.mkdir(exist_ok=False)
    for name, fig in zip(("embedding", "decisions", "recall", "passages", "reading", "reuse"),
                         figures, strict=True):
        fig.canvas.draw()
        for ext in ("png", "pdf"):
            with (output / f"{name}.{ext}").open("xb") as stream:
                metadata = {"CreationDate": None} if ext == "pdf" else {}
                fig.savefig(stream, format=ext, dpi=400, metadata=metadata)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory with an existing parent")
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    with mpl.rc_context({
        "font.family": "DejaVu Sans", "font.size": 9, "pdf.fonttype": 42,
        "text.color": INK, "axes.labelcolor": INK, "axes.axisbelow": True,
        "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": .65,
        "axes.edgecolor": INK, "axes.labelpad": 5, "legend.fontsize": 9,
        "xtick.color": INK, "ytick.color": INK, "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5, "grid.color": GRID, "grid.linewidth": .45,
        "hatch.linewidth": .6, "savefig.facecolor": "white",
    }):
        render(args.source, args.output)
