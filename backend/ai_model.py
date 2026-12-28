"""Step 9: run a small, free Hugging Face model on this computer.

The model only turns a sentence into search details. It never makes up routes.
If it is not installed, chat.py uses simple keyword matching instead.
"""
import json
import os
import threading

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

# ---------- SETTINGS ----------
# For a smaller and faster model, use "Qwen/Qwen2.5-0.5B-Instruct".
MODEL_NAME = "Qwen/Qwen2.5-1.5B-Instruct"
MAX_NEW_TOKENS = 160

# "off" = not installed, "loading", or "ready".
status = "off"
_model = _tokenizer = None
_one_at_a_time = threading.Lock()


# ---------- LOAD THE MODEL ----------
# Runs in the background when the app starts, so the page opens at once.
# local_files_only means that this never starts a surprise download.
def load():
    global _model, _tokenizer, status
    status = "loading"
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        _tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, local_files_only=True)
        _model = AutoModelForCausalLM.from_pretrained(
            MODEL_NAME, local_files_only=True, dtype=torch.bfloat16)
        _model.eval()
        status = "ready"
    except Exception as error:       # not installed, not downloaded or not enough memory
        status = "off"
        print(f"Chatbot AI is off, using keyword matching ({type(error).__name__}).")


def start():
    threading.Thread(target=load, daemon=True).start()


# ---------- ASK THE MODEL ----------
# Sends the instructions and examples, and reads the JSON in the answer.
# Returns None if the model is not ready or the answer is not valid JSON.
def ask(messages):
    if status != "ready":
        return None
    import torch
    with _one_at_a_time, torch.inference_mode():
        inputs = _tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt", return_dict=True)
        output = _model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False,
                                 temperature=None, top_p=None, top_k=None)
    text = _tokenizer.decode(output[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
    try:
        answer = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        return None
    return answer if isinstance(answer, dict) else None
