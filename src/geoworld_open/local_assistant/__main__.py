"""Launch the local Streamlit assistant."""
import sys
from pathlib import Path
from streamlit.web import cli

if __name__ == "__main__":
    sys.argv = ["streamlit", "run", str(Path(__file__).with_name("app.py")),
                "--server.address", "127.0.0.1", "--server.port", "8503",
                "--browser.gatherUsageStats", "false", *sys.argv[1:]]
    sys.exit(cli.main())
