import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_DB = Path(__file__).resolve().parent / ".test_learn_games.sqlite"

# Set the test database before any app import. load_dotenv() will not override this.
os.environ["DATABASE_URL"] = "sqlite:///" + TEST_DB.as_posix()
os.environ.setdefault("OTP_PEPPER", "test-otp-pepper-value-32-chars-min")
os.environ.setdefault("SESSION_SECRET_KEY", "test-session-secret-key-32-chars-min")
os.environ.setdefault("ENV", "dev")

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if TEST_DB.exists():
    TEST_DB.unlink()
