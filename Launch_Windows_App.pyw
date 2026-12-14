"""Double-clickable Windows desktop launcher (no console window)."""

import app

if __name__ == "__main__":
    import sys

    sys.argv = [sys.argv[0], "--desktop"]
    app.main()
