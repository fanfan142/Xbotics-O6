import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Importing app.services.camera_service resolves and copies the MediaPipe model
# into Path.home()/.cache at import time; keep tests away from the real profile.
_TEST_HOME = tempfile.mkdtemp(prefix="xbotics_o6_tests_home_")
for _env_name in ("USERPROFILE", "HOME"):
    os.environ[_env_name] = _TEST_HOME
atexit.register(shutil.rmtree, _TEST_HOME, ignore_errors=True)
