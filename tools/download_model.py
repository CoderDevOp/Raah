"""Downloads the chatbot's AI model from Hugging Face (about 3.1 GB, once).

First:  python -m pip install -r requirements-ai.txt
Then:   python -m tools.download_model
"""
from huggingface_hub import snapshot_download

from backend.ai_model import MODEL_NAME

# ---------- RUN ----------
# The model is kept in your user folder (.cache/huggingface), not in this project.
if __name__ == "__main__":
    folder = snapshot_download(MODEL_NAME, allow_patterns=["*.json", "*.txt", "*.safetensors"])
    print(f"Model is ready in {folder}")
