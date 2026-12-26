# Architecture diagram sources

The system diagram uses two vertical paths to stay legible within a repository page. Solid arrows describe daily retrieval and reviewed maintenance. Dashed boxes separate research, prototype and planned capabilities. Captions remain in the document.

Run with Python and Matplotlib 3.11.2, choosing a new output directory:

```console
python -I -B docs/diagrams/render_system_architecture.py NEW_OUTPUT_DIRECTORY
```

The renderer writes SVG, PDF and a 240 dpi PNG, refuses existing output files and checks text bounds. Inspect the result at document width before publication. SVG retains editable text; PDF embeds the font.

The [previous Mermaid source](system-architecture-previous.mmd) is preserved for comparison. Its long horizontal layout was replaced after a GitHub rendering review on 2026-12-26. The current [architecture page](../architecture.md#system-architecture) uses the vertically arranged SVG.
