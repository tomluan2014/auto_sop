import asyncio
import json
import os
import time

from playwright.async_api import async_playwright


class AutoRecorder:
    """
    自动录制模式：
    - 监听页面中的 click 事件
    - 每次点击自动截图 + 记录元素信息 + 动作类型
    - 输出到 mop_amazon_auto 目录
    """
    def __init__(self, output_dir: str = "mop_amazon_auto", use_element_clip: bool = True):
        self.output_dir = output_dir
        self.images_dir = os.path.join(output_dir, "images")
        os.makedirs(self.images_dir, exist_ok=True)

        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None

        self.actions_log = []
        self.step_counter = 0
        self.running = True

        self.event_queue: asyncio.Queue = asyncio.Queue()
        self.last_event_sig = None
        self.last_event_time = 0.0

        self.viewport_width = 1920
        self.viewport_height = 1080

        # 🔴 原来是写死 True，这里改成用参数
        self.use_element_clip = use_element_clip
    # ---------- 浏览器生命周期 ----------

    async def start_browser(self, url: str):
        print(f"🚀 启动 Auto Recorder，目标: {url}")

        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            headless=False,
            args=["--start-maximized"],
        )
        self.context = await self.browser.new_context(
            viewport={"width": self.viewport_width, "height": self.viewport_height}
        )
        self.page = await self.context.new_page()

        # 暴露 Python 函数给页面 JS 调用
        await self.page.expose_function("reportUserEvent", self.on_dom_event)

        # 注入 JS：监听 click 事件 + 智能上溯父节点
        await self.page.add_init_script(
            """
            (() => {
                function findSemanticTarget(start) {
                    if (!start) return null;

                    let best = start;
                    let bestRect = start.getBoundingClientRect();

                    // 向上找 3 层，看是否有更“宽/高”的容器，更有语义
                    let current = start;
                    let depth = 0;
                    while (depth < 3 && current.parentElement) {
                        const parent = current.parentElement;
                        const rect = parent.getBoundingClientRect();

                        // 如果父节点比当前大很多，认为它更有语义
                        const area = bestRect.width * bestRect.height;
                        const parentArea = rect.width * rect.height;
                        const growEnough =
                            parentArea > 0 &&
                            area > 0 &&
                            (parentArea / area) > 1.5 &&   // 面积大 50% 以上
                            rect.width >= 60 &&
                            rect.height >= 30;

                        if (growEnough) {
                            best = parent;
                            bestRect = rect;
                        }

                        current = parent;
                        depth++;
                    }

                    return { node: best, rect: bestRect };
                }

                function getElementInfo(target) {
                    if (!target) return null;

                    // 找“最佳容器”，而不是死盯最内层 span/input
                    const result = findSemanticTarget(target);
                    const node = result.node || target;
                    const rect = result.rect || node.getBoundingClientRect();

                    let text = (node.innerText || "").trim();
                    if (!text) {
                        text =
                            node.getAttribute("aria-label") ||
                            node.getAttribute("alt") ||
                            node.getAttribute("title") ||
                            "";
                    }

                    return {
                        tag: node.tagName,
                        text: text.substring(0, 120),
                        inputType: node.type || null,
                        role: node.getAttribute("role") || null,
                        href: node.href || null,
                        checked:
                            typeof node.checked === "boolean"
                                ? node.checked
                                : null,
                        id: node.id || null,
                        name: node.name || null,
                        className: node.className || null,
                        placeholder: node.placeholder || null,
                        boundingBox: {
                            x: rect.x,
                            y: rect.y,
                            width: rect.width,
                            height: rect.height,
                        },
                    };
                }

                window.addEventListener(
                    "click",
                    (event) => {
                        try {
                            const info = getElementInfo(event.target);
                            const payload = {
                                eventType: "click",
                                timestamp: Date.now(),
                                url: window.location.href,
                                element: info,
                            };
                            if (window.reportUserEvent) {
                                window.reportUserEvent(payload);
                            }
                        } catch (e) {
                            console.error("auto-recorder error:", e);
                        }
                    },
                    true
                );
            })();
            """
        )

        # 再导航到目标页面（确保脚本生效）
        try:
            await self.page.goto(url)
            print("✅ 页面已加载，开始自动录制点击事件。")
            print("💡 在页面上进行操作，脚本会自动截图并记录。")
            print("   录制结束后，在终端按 Ctrl + C 退出。\n")
        except Exception as e:
            print(f"❌ 页面导航失败: {e}")

    async def stop(self):
        """保存 actions.json 并关闭浏览器"""
        print("\n🛑 正在保存录制数据...")

        try:
            os.makedirs(self.output_dir, exist_ok=True)
            out_path = os.path.join(self.output_dir, "actions.json")
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(self.actions_log, f, ensure_ascii=False, indent=2)
            print(f"📄 actions.json 已保存: {os.path.abspath(out_path)}")
        except Exception as e:
            print(f"❌ 保存 actions.json 失败: {e}")

        try:
            if self.browser:
                try:
                    await self.browser.close()
                except Exception as e:
                    print(f"⚠️ 关闭浏览器时异常（忽略）: {e}")
            if self.playwright:
                try:
                    await self.playwright.stop()
                except Exception as e:
                    print(f"⚠️ 停止 Playwright 时异常（忽略）: {e}")
        finally:
            print(f"✨ Auto 录制完成，共记录 {len(self.actions_log)} 个步骤。")

    # ---------- 事件处理 & 录制逻辑 ----------

    async def on_dom_event(self, event: dict):
        """被 JS 调用，将事件放入队列"""
        await self.event_queue.put(event)

    async def process_events_loop(self):
        """从队列读取事件，逐个处理"""
        print("🎧 Auto 事件处理循环已启动。")

        while self.running:
            try:
                event = await self.event_queue.get()
                await self.handle_single_event(event)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"⚠️ 处理事件时异常: {e}")

        print("🎧 事件处理循环已结束。")

    # ---------- 简易规则降噪 + 动作识别 ----------

    def should_skip_event(self, event: dict) -> bool:
        """
        简易规则降噪：
        - 忽略没有 element 信息的事件
        - 忽略点击 HTML/BODY
        - 忽略极小的点击区域（宽或高太小）
        - 忽略纯布局 DIV/SPAN（无文本、无链接、无角色）
        """
        element = event.get("element")
        if not element:
            return True

        tag = (element.get("tag") or "").upper()
        text = (element.get("text") or "").strip()
        role = (element.get("role") or "").strip()
        href = element.get("href")
        bb = element.get("boundingBox") or {}

        # 1. HTML / BODY 基本无意义
        if tag in ("HTML", "BODY"):
            return True

        # 2. 极小区域（可能是边框、幽灵点）
        try:
            w = float(bb.get("width") or 0)
            h = float(bb.get("height") or 0)
            if (w <= 2) or (h <= 2):
                return True
        except Exception:
            pass

        # 3. 纯布局 DIV/SPAN，没文本、没链接、没 role
        if tag in ("DIV", "SPAN") and (not text) and (not href) and (not role):
            return True

        return False

    def infer_action_type(self, event: dict) -> str:
        """
        根据 tag / inputType / role / 文本 等简单规则推断动作类型
        """
        element = event.get("element") or {}
        tag = (element.get("tag") or "").upper()
        input_type = (element.get("inputType") or "").lower()
        role = (element.get("role") or "").lower()
        text = (element.get("text") or "").lower()
        href = element.get("href")

        # 输入类
        if tag in ("INPUT", "TEXTAREA"):
            if input_type in ("text", "search", "email", "password", "number", "url", "tel", ""):
                return "input_text"
            if input_type == "checkbox":
                return "toggle_checkbox"
            if input_type == "radio":
                return "toggle_radio"

        # 下拉/选择器
        if tag == "SELECT" or role == "combobox":
            return "select_option"

        # 按钮
        if tag == "BUTTON" or role == "button":
            if any(word in text for word in ["search", "go", "查找", "搜索"]):
                return "submit_form"
            if any(word in text for word in ["login", "log in", "sign in", "signin", "登录"]):
                return "submit_form"
            return "click_button"

        # 链接 / 导航
        if tag == "A" or role == "link" or href:
            return "navigate_link"

        # 复选框 / 单选框
        if role == "checkbox":
            return "toggle_checkbox"
        if role == "radio":
            return "toggle_radio"

        # 其他点击型交互
        return "click_other"

    def build_clip_from_bounding_box(self, bb: dict, text: str):
        """
        智能裁剪区域：
        - 基于元素面积动态决定放大比例 & padding
        - 小元素（按钮、输入框）会被放大更多，带上更多上下文
        - 大区域只做轻微放大，避免截得太大
        - 始终限制在 viewport 内
        - 如数据异常，返回 None，让上层自动回退整屏截图
        """
        if not bb:
            return None

        try:
            x = float(bb.get("x", 0.0))
            y = float(bb.get("y", 0.0))
            w = float(bb.get("width", 0.0))
            h = float(bb.get("height", 0.0))
        except Exception:
            return None

        # 元素本身太小，没法有语义，直接走整屏
        if w <= 5 or h <= 5:
            return None

        area = w * h

        # 文本长度，用来判断是不是小按钮 / 短文案
        text_len = len((text or "").strip())

        # --- 动态放大策略 ---
        # 小面积：按钮 / 小输入框 → 放大很多
        # 中等面积：卡片、条目 → 适中放大
        # 大面积：整块容器 → 轻微放大即可
        if area < 30_000:  # 小元素
            base_scale = 3.2
            padding = 40.0
        elif area < 120_000:  # 中等元素
            base_scale = 2.2
            padding = 25.0
        else:  # 大区域
            base_scale = 1.4
            padding = 15.0

        # 短文本的按钮（如 "Go"、"OK"）再额外放大一点
        if text_len <= 2:
            base_scale *= 1.3
        elif text_len <= 6:
            base_scale *= 1.1

        # 以元素中心为基准放大
        cx = x + w / 2.0
        cy = y + h / 2.0
        new_w = w * base_scale
        new_h = h * base_scale

        x = cx - new_w / 2.0
        y = cy - new_h / 2.0
        w = new_w
        h = new_h

        # 再加一圈固定 padding
        x -= padding
        y -= padding
        w += padding * 2
        h += padding * 2

        # 限制在 viewport 范围内
        x = max(0.0, x)
        y = max(0.0, y)
        max_w = self.viewport_width - x
        max_h = self.viewport_height - y
        w = min(w, max_w)
        h = min(h, max_h)

        # 最后再 sanity check 一下
        if w <= 20 or h <= 20:
            return None

        return {
            "x": x,
            "y": y,
            "width": w,
            "height": h,
        }

        """
        根据元素的 boundingBox 生成 screenshot clip：
        - 先用元素自身 rect
        - 再按文本长度动态放大范围（短文本按钮放大更多）
        - 限制在 viewport 内部
        - 如果数据明显异常，返回 None（上层自动 fallback）
        """
        if not bb:
            return None

        try:
            x = float(bb.get("x", 0.0))
            y = float(bb.get("y", 0.0))
            w = float(bb.get("width", 0.0))
            h = float(bb.get("height", 0.0))
        except Exception:
            return None

        # 元素太小，不值得裁剪，直接用整屏
        if w <= 5 or h <= 5:
            return None

        # 动态放大因子：文本越短，周围越要多给一点上下文
        text_len = len((text or "").strip())
        if text_len <= 2:
            scale = 2.6  # 比如 "Go", "OK"
        elif text_len <= 6:
            scale = 2.0
        else:
            scale = 1.6

        # 以元素中心为基准放大
        cx = x + w / 2.0
        cy = y + h / 2.0
        new_w = w * scale
        new_h = h * scale

        x = cx - new_w / 2.0
        y = cy - new_h / 2.0
        w = new_w
        h = new_h

        # 再加一点固定 padding
        padding = 10.0
        x -= padding
        y -= padding
        w += padding * 2
        h += padding * 2

        # 限制在 viewport 范围内
        x = max(0.0, x)
        y = max(0.0, y)
        max_w = self.viewport_width - x
        max_h = self.viewport_height - y
        w = min(w, max_w)
        h = min(h, max_h)

        # 再次检查合法性
        if w <= 10 or h <= 10:
            return None

        return {
            "x": x,
            "y": y,
            "width": w,
            "height": h,
        }

    async def handle_single_event(self, event: dict):
        """将一个 click 事件转换为一步录制（截图 + 记录）"""
        if not self.page:
            return

        event_type = event.get("eventType")
        if event_type != "click":
            return

        # 1. 规则降噪（结构层面）
        if self.should_skip_event(event):
            return

        element = event.get("element") or {}
        url = event.get("url")
        ts_ms = event.get("timestamp", int(time.time() * 1000))

        tag = (element.get("tag") or "UNKNOWN").upper()
        text = (element.get("text") or "").strip()

        # 2. 短时间重复点击去重（0.5 秒内对同一元素的重复点击忽略）
        sig = (tag, text, url)
        now = time.monotonic()
        if self.last_event_sig == sig and (now - self.last_event_time) < 0.5:
            return
        self.last_event_sig = sig
        self.last_event_time = now

        # 3. 推断动作类型
        action_type = self.infer_action_type(event)

        # 4. 生成 step id / 文件名
        self.step_counter += 1
        timestamp_str = time.strftime("%H%M%S", time.localtime(ts_ms / 1000))
        filename = f"step_{self.step_counter:02d}_{timestamp_str}.png"
        img_path = os.path.join(self.images_dir, filename)

        print(f"⚡ [Auto Step {self.step_counter}] {action_type}: [{tag}] {text!r}")

        # 5. 截图逻辑：优先元素裁剪，失败则回退到整屏（视口）截图
        try:
            clip = None
            if self.use_element_clip:
                bb = element.get("boundingBox") or {}
                clip = self.build_clip_from_bounding_box(bb, text)

            if clip:
                # 元素区域 + 上下文截图
                await self.page.screenshot(path=img_path, clip=clip)
            else:
                # 回退到当前视口整屏截图（就是你之前验证过的逻辑）
                await self.page.screenshot(path=img_path, full_page=False)

        except Exception as e:
            print(f"❌ 截图失败，尝试回退到整屏: {e}")
            try:
                await self.page.screenshot(path=img_path, full_page=False)
            except Exception as e2:
                print(f"❌ 回退截图也失败: {e2}")

        # 6. 记录结构化数据
        record = {
            "step_id": self.step_counter,
            "event_type": event_type,
            "action_type": action_type,
            "tag": tag,
            "text": text,
            "timestamp": timestamp_str,
            "url": url,
            "screenshot_file": f"images/{filename}",
            "element": {
                "input_type": element.get("inputType"),
                "role": element.get("role"),
                "href": element.get("href"),
                "checked": element.get("checked"),
                "id": element.get("id"),
                "name": element.get("name"),
                "class_name": element.get("className"),
                "placeholder": element.get("placeholder"),
                "bounding_box": element.get("boundingBox"),
            },
        }
        self.actions_log.append(record)


async def main():
    url = "https://www.amazon.com"

    # 从环境变量读取是否启用元素裁剪截图（默认启用）
    use_clip_env = os.getenv("AUTO_RECORDER_USE_CLIP", "1")
    use_clip = use_clip_env != "0"

    recorder = AutoRecorder(output_dir="mop_amazon_auto", use_element_clip=use_clip)

    await recorder.start_browser(url)

    # 启动事件处理循环
    event_task = asyncio.create_task(recorder.process_events_loop())

    try:
        while True:
            await asyncio.sleep(0.5)
    except KeyboardInterrupt:
        print("\n🧹 收到退出信号 (Ctrl + C)，准备停止录制...")
    finally:
        recorder.running = False
        event_task.cancel()
        await recorder.stop()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 录制已中断（KeyboardInterrupt），数据已经保存。")
