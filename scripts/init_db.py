"""Create the SQLite database (the app also does this automatically on start)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Config          # noqa: E402
from proctor import database       # noqa: E402

database.init_db(Config.DATABASE)
print(f"Database ready: {Config.DATABASE}")
