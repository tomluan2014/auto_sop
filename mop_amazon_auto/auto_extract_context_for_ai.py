import os
import json
from google import genai
from google.genai import types
from PIL import Image
import time

# ================= 配置区 =================
API_KEY = os.getenv("GEMINI_API_KEY")
MODEL_NAME = "gemini-2.5-flash"

# 默认读取 auto 模式结果
INPUT_DIR = "mop_amazon_auto"
CLEAN_FILE = "actions_clean.json"
RAW_FILE = "actions.json"

OUTPUT_FILE = "Amazon_SOP_Draft_Gemini.md"
# ========================================


# 初始化 Gemini 客户端
client = None
try:
    if not API_KEY:
        raise ValueError("❌ 错误：未找到 GEMINI_API_KEY 环境变量。请先设置 GEMINI_API_KEY。")
    client = genai.Client(api_key=API_KEY)
except Exception as e:
    print(f"❌ 客户端初始化失败: {e}")


def load_image(image_path):
    """加载图片文件为 PIL.Image 对象"""
    return Image.open(image_path)


def generate_step_description(step_data: dict, image_path: str) -> str:
    """发送图片 + 元数据到 Gemini，生成单步 SOP 描述"""
    if not client:
        return f"**操作:** 点击了 {step_data.get('text', '目标元素')} (AI 客户端未初始化)"

    print(f"🤖 正在分析步骤 {step_data.get('step_id')}...")

    try:
        image_part = load_image(image_path)
    except Exception as e:
        print(f"❌ 图片加载失败: {e}")
        return f"**操作:** 用户操作了 {step_data.get('text', '目标元素')} (图片加载失败)"

    tag = step_data.get("tag") or ""
    text = (step_data.get("text") or "").strip()
    action_type = step_data.get("action_type") or ""
    template_zh = step_data.get("action_template_zh") or ""
    url = step_data.get("url") or ""

    system_prompt = """
    你是一位创建标准操作流程 (SOP/MOP) 的专家技术文档工程师。
    你的任务是根据【用户操作】和【截图】生成清晰、可执行的说明。

    要求：
    1. 使用简体中文；
    2. 每条描述只包含一个动作；
    3. 以粗体动词开头（如：**点击**、**输入**、**选择**）；
    4. 语言自然，语义完整；
    5. 不要输出“步骤1/Step 1”等编号。
    """

    user_prompt = f"""
    操作元数据：
    - 标签: {tag}
    - 文本: "{text}"
    - 动作类型: {action_type}
    - 中文模板: "{template_zh}"
    - 页面: {url}

    请结合截图与这些元数据，生成一个自然的操作说明句子。
    """

    contents = [image_part, types.Part.from_text(text=user_prompt)]
    config = types.GenerateContentConfig(system_instruction=system_prompt)

    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=contents,
            config=config,
        )
        return (response.text or "").strip()
    except Exception as e:
        print(f"❌ Gemini API 请求失败: {e}")
        return f"**操作:** 用户操作了 {text or '目标元素'} (AI 生成失败：{str(e)[:80]}...)"


def load_actions_from_dir(input_dir: str):
    """优先读 actions_clean.json"""
    clean_path = os.path.join(input_dir, CLEAN_FILE)
    raw_path = os.path.join(input_dir, RAW_FILE)
    if os.path.exists(clean_path):
        print(f"📂 使用清洗后文件: {clean_path}")
        with open(clean_path, "r", encoding="utf-8") as f:
            return json.load(f), clean_path
    if os.path.exists(raw_path):
        print(f"📂 使用原始文件: {raw_path}")
        with open(raw_path, "r", encoding="utf-8") as f:
            return json.load(f), raw_path
    raise FileNotFoundError("❌ 未找到 actions_clean.json 或 actions.json")


def main():
    if not client:
        print("❌ 请先设置 GEMINI_API_KEY 环境变量。")
        return

    try:
        actions, json_path = load_actions_from_dir(INPUT_DIR)
    except Exception as e:
        print(f"❌ 读取动作文件失败: {e}")
        return

    if not actions:
        print("⚠️ 动作列表为空，请先运行录制脚本。")
        return

    print(f"📄 从 {json_path} 读取 {len(actions)} 个步骤，开始生成文档...")

    doc_content = [
        "# 标准操作流程 (SOP) - 草稿",
        f"**生成时间:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "**说明:** 本文档由 Google Gemini AI 自动生成。",
        "---",
        "",
    ]

    for i, step in enumerate(actions):
        img_rel_path = (step.get("screenshot_file") or "").replace("\\", "/")
        full_img_path = os.path.join(INPUT_DIR, img_rel_path).replace("\\", "/")

        if os.path.exists(full_img_path):
            description = generate_step_description(step, full_img_path)
        else:
            description = f"**操作:** {step.get('text', '未知操作')} (图片丢失)"
            print(f"⚠️ 图片丢失: {full_img_path}")

        markdown_path = f"{INPUT_DIR}/{img_rel_path}".replace("\\", "/")

        step_block = f"""
### 步骤 {i+1}
{description}

![步骤 {i+1} 截图]({markdown_path})

"""
        doc_content.append(step_block)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(doc_content))

    print("\n✅ 文档生成完成!")
    print(f"📄 位置: {os.path.abspath(OUTPUT_FILE)}")


if __name__ == "__main__":
    main()
