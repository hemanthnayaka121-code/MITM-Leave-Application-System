"""Entry point to launch the separate HOD Leave Approval Portal."""

import os
import sys
from pathlib import Path

HOD_PORTAL_DIR = Path(__file__).resolve().parent
if str(HOD_PORTAL_DIR) not in sys.path:
    sys.path.insert(0, str(HOD_PORTAL_DIR))

from backend.app import create_app

app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
    app.run(host="127.0.0.1", port=int(os.environ.get("HOD_PORTAL_PORT", "5002")), debug=debug_mode)
