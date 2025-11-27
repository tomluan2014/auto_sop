import os
import json
from typing import List, Dict
from PIL import Image
import numpy as np


# ===== 配置区 =====
INPUT_DIR = "mop_amazon_auto"
INPUT_FILE = "actions.json"
OUTPUT_FILE = "actions_clean.json"
# =================


# 为不同动作类型准备一个简单的中文模板，后面喂给 Gemini 用
ACTION_TEMPLATES_ZH = {
    "input_text": "在输入框中输入或编辑内容：{text}",
    "toggle_checkbox": "勾选或取消勾选复选框：{text}",
    "toggle_radio": "选择单选项：{text}",
    "select_option": "在下拉菜单或选择器中选择：{text}",
    "submit_form": "提交当前表单或执行搜索操作（如：{text}）。",
    "click_button": "点击页面上的按钮：{text}",
    "navigate_link": "点击链接或跳转入口：{text}",
    "click_other": "与页面上的元素进行一次点击操作：{text}",
}


def load_actions(path: str) -> List[Dict]:
    """从 JSON 文件中读取原始录制步骤"""
    if not os.path.exists(path):
        raise FileNotFoundError(f"找不到输入文件: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError("actions.json 格式错误：顶层应为列表。")

    return data

def is_blank_image(img_path, threshold=10):
    """
    检查截图是否几乎是空白（亮度方差极小）
    threshold: 方差阈值，越小越严格
    """
    try:
        img = Image.open(img_path).convert("L")  # 转灰度
        arr = np.array(img)
        std = arr.std()
        # 方差小于阈值表示画面几乎全白或均匀
        return std < threshold
    except Exception:
        return False


def is_noise_step(step):
    tag = (step.get("tag") or "").upper()
    text = (step.get("text") or "").strip()
    element = step.get("element") or {}
    href = element.get("href") or ""
    placeholder = (element.get("placeholder") or "").strip()
    screenshot = step.get("screenshot_file")

    if tag in ("HTML", "BODY"):
        return True

    if not text and not href and not placeholder:
        return True

    # 图片亮度检测（空白截图）
    if screenshot:
        img_path = os.path.join(INPUT_DIR, screenshot)
        if os.path.exists(img_path) and is_blank_image(img_path):
            return True

    return False



def dedupe_steps(steps: List[Dict]) -> List[Dict]:
    """
    简单去重逻辑（按顺序）：
    - 连续两个步骤，如果 url / action_type / tag / text 完全相同，则认为是重复，保留第一个
    """
    if not steps:
        return []

    cleaned = []
    last = None

    for step in steps:
        if last is not None:
            same_url = (step.get("url") == last.get("url"))
            same_type = (step.get("action_type") == last.get("action_type"))
            same_tag = ((step.get("tag") or "").upper() == (last.get("tag") or "").upper())
            same_text = ((step.get("text") or "").strip() == (last.get("text") or "").strip())

            if same_url and same_type and same_tag and same_text:
                # 认为是重复点击，不再记录
                # 你可以在这里打印调试信息：
                # print(f"🔁 去重步骤: {step.get('step_id')} (与 {last.get('step_id')} 相同)")
                continue

        cleaned.append(step)
        last = step

    return cleaned


def attach_action_template(step: Dict) -> None:
    """
    根据 action_type 和 text 生成一个中文模板描述，
    写入 step['action_template_zh'] 字段，方便后面喂给 Gemini。
    """
    action_type = step.get("action_type") or "click_other"
    text = (step.get("text") or "").strip()

    template = ACTION_TEMPLATES_ZH.get(action_type, ACTION_TEMPLATES_ZH["click_other"])
    # 避免模板里出现空字符串，给个兜底
    text_for_tpl = text or "目标元素"

    step["action_template_zh"] = template.format(text=text_for_tpl)


def postprocess_actions(actions: List[Dict]) -> List[Dict]:
    """
    入口：对原始 actions 列表做：
    1. 噪音过滤
    2. 连续重复步骤去重
    3. 重新编号 step_id
    4. 附加中文动作模板
    """
    # 1. 过滤噪音
    filtered = [s for s in actions if not is_noise_step(s)]

    # 2. 去重（只去重相邻的重复项）
    deduped = dedupe_steps(filtered)

    # 3. 重新编号，并保留 original_step_id
    for i, step in enumerate(deduped, start=1):
        orig_id = step.get("step_id")
        step["original_step_id"] = orig_id
        step["step_id"] = i

        # 4. 附加中文模板
        attach_action_template(step)

    return deduped


def main():
    input_path = os.path.join(INPUT_DIR, INPUT_FILE)
    output_path = os.path.join(INPUT_DIR, OUTPUT_FILE)

    print(f"📂 正在读取原始录制数据: {os.path.abspath(input_path)}")
    try:
        actions = load_actions(input_path)
    except Exception as e:
        print(f"❌ 读取输入文件失败: {e}")
        return

    print(f"   共有 {len(actions)} 条原始步骤。")

    cleaned = postprocess_actions(actions)

    print(f"✨ 清洗完成，保留 {len(cleaned)} 条有效步骤。")
    print(f"📝 正在写出到: {os.path.abspath(output_path)}")

    try:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(cleaned, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"❌ 写出清洗结果失败: {e}")
        return

    print("✅ 后处理完成！可以使用 actions_clean.json 作为生成 MOP 的输入。")


if __name__ == "__main__":
    main()
