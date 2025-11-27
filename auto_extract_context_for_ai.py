import os
import json
import base64
import time
import requests
from PIL import Image

try:
    from google import genai  # type: ignore
    from google.genai import types  # type: ignore
except Exception:
    genai = None
    types = None

LLM_PROVIDER = (os.getenv("LLM_PROVIDER") or "gemini").lower()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"
ALI_QW_API_KEY = os.getenv("ALI_QW_API_KEY") or os.getenv("DASHSCOPE_API_KEY")
ALI_QW_MODEL = os.getenv("ALI_QW_MODEL") or "qwen-vl-max"
ALI_QW_ENDPOINT = (os.getenv("ALI_QW_ENDPOINT") or "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
INPUT_DIR = os.getenv("MOP_INPUT_DIR") or "mop_amazon_auto"
CLEAN_FILE = "actions_clean.json"
RAW_FILE = "actions.json"
OUTPUT_FILE = os.getenv("OUTPUT_FILE") or f"Amazon_SOP_Draft_auto_{LLM_PROVIDER}.md"


gemini_client = None
if LLM_PROVIDER == "gemini":
    try:
        if not GEMINI_API_KEY:
            raise ValueError("GEMINI_API_KEY is not set.")
        if not genai or not types:
            raise ImportError("google-genai package is not available.")
        gemini_client = genai.Client(api_key=GEMINI_API_KEY)
    except Exception as e:
        print(f"[ERROR] Gemini client init failed: {e}")


def load_image(image_path: str) -> Image.Image:
    return Image.open(image_path)


def build_prompts(step_data: dict) -> tuple[str, str]:
    system_prompt = (
        "You are a documentation engineer writing one clear SOP/MOP instruction per step. "
        "Use Simplified Chinese, start with a bold verb (e.g., **点击**, **输入**, **选择**), "
        "mention where the element is on the page (top/bottom/left/right, nearby labels, color), "
        "and keep it concise without numbering. If the screenshot is unclear, rely on metadata." 
    )

    user_prompt = (
        "Step metadata (use when screenshot is unclear):\n"
        f"- tag: {step_data.get('tag')}\n"
        f"- text: {step_data.get('text')}\n"
        f"- action_type: {step_data.get('action_type')}\n"
        f"- template_zh: {step_data.get('action_template_zh')}\n"
        f"- url: {step_data.get('url')}\n\n"
        "Use the screenshot and metadata to write one actionable sentence in Simplified Chinese. "
        "Start with a bold verb, describe the visible target (color/label/position) if possible, "
        "and keep the wording natural and precise."
    )
    return system_prompt, user_prompt


def describe_with_gemini(system_prompt: str, user_prompt: str, image_path: str) -> str:
    if not gemini_client:
        raise RuntimeError("Gemini client is not ready")

    image_part = load_image(image_path)
    contents = [image_part, user_prompt]
    config = types.GenerateContentConfig(system_instruction=system_prompt)

    response = gemini_client.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config=config,
    )
    return (response.text or "").strip()


def encode_image_b64(image_path: str) -> str:
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def describe_with_aliqw(system_prompt: str, user_prompt: str, image_path: str) -> str:
    if not ALI_QW_API_KEY:
        raise RuntimeError("ALI_QW_API_KEY is not set")

    img_b64 = encode_image_b64(image_path)
    messages = [
        {"role": "system", "content": [{"type": "text", "text": system_prompt}]},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": user_prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
            ],
        },
    ]

    payload = {
        "model": ALI_QW_MODEL,
        "messages": messages,
        "max_tokens": 256,
    }
    url = f"{ALI_QW_ENDPOINT}/chat/completions"
    headers = {"Authorization": f"Bearer {ALI_QW_API_KEY}"}
    resp = requests.post(url, headers=headers, json=payload, timeout=120)
    resp.raise_for_status()
    data = resp.json()
    content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
    if isinstance(content, list):
        text_parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        content = " ".join(filter(None, text_parts))
    if not isinstance(content, str):
        content = str(content)
    return content.strip()


def generate_step_description(step_data: dict, image_path: str) -> str:
    system_prompt, user_prompt = build_prompts(step_data)
    try:
        if LLM_PROVIDER == "aliqw":
            return describe_with_aliqw(system_prompt, user_prompt, image_path)
        if LLM_PROVIDER != "gemini":
            raise RuntimeError(f"Unsupported LLM_PROVIDER: {LLM_PROVIDER}")
        return describe_with_gemini(system_prompt, user_prompt, image_path)
    except Exception as e:
        short_err = str(e)[:200]
        return f"**Operation:** {step_data.get('text') or 'element'} (LLM failed: {short_err})"


def load_actions_from_dir(input_dir: str):
    clean_path = os.path.join(input_dir, CLEAN_FILE)
    raw_path = os.path.join(input_dir, RAW_FILE)
    if os.path.exists(clean_path):
        with open(clean_path, "r", encoding="utf-8") as f:
            return json.load(f), clean_path
    if os.path.exists(raw_path):
        with open(raw_path, "r", encoding="utf-8") as f:
            return json.load(f), raw_path
    raise FileNotFoundError("actions_clean.json or actions.json not found")


def main():
    if LLM_PROVIDER == "gemini" and not gemini_client:
        print("Gemini client is not ready. Set GEMINI_API_KEY.")
        return
    if LLM_PROVIDER == "aliqw" and not ALI_QW_API_KEY:
        print("AliQW client is not ready. Set ALI_QW_API_KEY or DASHSCOPE_API_KEY.")
        return

    try:
        actions, json_path = load_actions_from_dir(INPUT_DIR)
    except Exception as e:
        print(f"Failed to load actions: {e}")
        return

    if not actions:
        print("No actions found. Run recorder first.")
        return

    print(f"Loaded {len(actions)} steps from {json_path}. Generating doc with {LLM_PROVIDER}...")

    doc_content = [
        "# SOP Draft (auto)",
        f"**Generated at:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"**LLM:** {LLM_PROVIDER}",
        "**Note:** Generated from auto pipeline steps.",
        "---",
        "",
    ]

    for i, step in enumerate(actions, start=1):
        img_rel_path = (step.get("screenshot_file") or "").replace("\\", "/")
        full_img_path = os.path.join(INPUT_DIR, img_rel_path).replace("\\", "/")

        if os.path.exists(full_img_path):
            description = generate_step_description(step, full_img_path)
        else:
            description = f"**Operation:** {step.get('text') or 'unknown'} (missing screenshot)"
            print(f"Missing screenshot: {full_img_path}")

        markdown_path = f"{INPUT_DIR}/{img_rel_path}".replace("\\", "/")

        step_block = (
            f"### Step {i}\n"
            f"{description}\n\n"
            f"![Step {i} Screenshot]({markdown_path})\n\n"
        )
        doc_content.append(step_block)

    try:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(doc_content))
    except Exception as e:
        print(f"Failed to write output markdown: {e}")
        return

    print("Document generated.")
    print(f"Location: {os.path.abspath(OUTPUT_FILE)}")


if __name__ == "__main__":
    main()
