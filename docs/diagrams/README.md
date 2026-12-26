# Architecture diagram sources

The system diagram uses two vertical paths to stay legible within a repository page. Solid arrows describe daily retrieval and reviewed maintenance. Dashed boxes separate research, prototype and planned capabilities. Captions remain in the document.

Run with Python and Matplotlib 3.11.2, choosing a new output directory:

```console
python -I -B docs/diagrams/render_system_architecture.py NEW_OUTPUT_DIRECTORY
```

The renderer writes SVG, PDF and a 240 dpi PNG, refuses existing output files and checks text bounds. Inspect the result at document width before publication. SVG retains editable text; PDF embeds the font.

## Distribution overview

The [layout refinement](refine_distributed_layout.py) preserves the original node artwork and adjusts only the top labels and bottom captions. Both side headings share a baseline; current use and planned peer requests occupy distinct rows. The planned-request heading and both explanation lines are centered. The preserved input is `docs/assets/distributed.png`.

With Pillow and the documented fonts, run from the checkout root with a fresh output file:

```console
python -I -B docs/diagrams/refine_distributed_layout.py --input docs/assets/distributed.png --output ../distributed-layout-check.png
```

## Homepage workflow row

The homepage uses a single three-column animation so the cards stay together at different GitHub content widths. Individual animations and larger stills remain in the [use-case guide](../use-cases.md).

The [composition script](combine_use_cases.py) preserves the three timelines and two-play setting. With Pillow, choose a new output directory:

```console
python -I -B docs/diagrams/combine_use_cases.py --input docs/assets/use-cases --output ../workflow-row-01
```

## Previous system layout

The [previous Mermaid source](system-architecture-previous.mmd) is preserved for comparison. Its long horizontal layout was replaced after a GitHub rendering review on 2026-12-26. The current [architecture page](../architecture.md#system-architecture) uses the vertically arranged SVG.
