"""Launch the local experimental assistant from an installed GeoWorld checkout."""
from __future__ import annotations

import argparse
from pathlib import Path

def main(argv=None):
    parser = argparse.ArgumentParser(description="Launch the local GeoWorld Assistant")
    parser.add_argument("--port", type=int, default=8503)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    try:
        from streamlit.web import cli
    except ImportError:
        parser.exit(1, "Install Streamlit with: python -m pip install -e '.[demo]'\n")
    import sys
    sys.argv = ["streamlit", "run", str(Path(__file__).with_name("app.py")),
                "--browser.gatherUsageStats", "false", "--server.address", "127.0.0.1", "--server.port", str(args.port)]
    return cli.main()

if __name__ == "__main__":
    main()
