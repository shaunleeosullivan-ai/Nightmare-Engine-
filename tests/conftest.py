import os

# Keep the module-level app in nebraska.api from touching disk or a real model.
os.environ.setdefault("NEBRASKA_DB", ":memory:")
os.environ.setdefault("NEBRASKA_AI_PROVIDER", "offline")
