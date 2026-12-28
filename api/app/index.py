import os, sys
os.chdir("/tmp")
if os.environ.get("VERCEL_URL"):
    os.environ["RENDER_EXTERNAL_URL"] = f"https://{os.environ['VERCEL_URL']}"
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import app
