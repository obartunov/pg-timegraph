# PGKG + TimeGraph

Open PGKG-TimeGraph.html in a modern browser. No installation, server or network is required. Links to the evidence repository require access. Use the SVG / JSON open button to restore B02.svg, PGKG.svg or T03.svg in this viewer. Data include a subset of private repository evidence. Keep within the same access scope.

To rebuild, use Python 3.10+ and Node.js 20+ with a clean checkout of obartunov/pg-timegraph at 3895b348f9230cb0e5d039df356688fced9221f4. Run from this directory.

    python3 build.py /path/to/pg-timegraph
    node test.js
    sha256sum -c SHA256SUMS

The test uses the embedded JS with a minimal document stub. It regenerates three example exports and checks state roundtrips without exercising native browser dialogs. No database or SQL execution. See PGKG-TimeGraph-Kimi.md for scope.
