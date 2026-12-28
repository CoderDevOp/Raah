"""Starts Raah, the journey planner.

Run:  python app.py      then open http://127.0.0.1:8000
"""
import uvicorn

from backend import ai_model
from backend.api import app

# ---------- RUN ----------
# Start the server on this computer only.
if __name__ == "__main__":
    ai_model.start()        # loads the chatbot model in the background
    uvicorn.run(app, host="127.0.0.1", port=8000)
