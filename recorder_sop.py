import asyncio
import json
import os
import time

from playwright.async_api import async_playwright
from pynput import keyboard

# --- 热键配置 ---
CTRL_KEY = keyboard.Key.ctrl_l   # 使用左 Ctrl 键（你也可以换成 ctrl_r 或同时支持）
Q_VK = 81                        # Q 键的 virtual-key code（在 Windows 上是 81）
# ----------------


class GlobalHotkeyRecorder:
    def __init__(self, output_dir: str = "mop_amazon_final"):
        self.output_dir = output_dir
        self.images_dir = os.path.join(output_dir, "images")
        os.makedirs(self.images_dir, exist_ok=True)

        self.actions_log = []
        self.step_counter = 0

        self.capture_requested = False
        self.running = True

        # 跟踪 Ctrl 是否按下
        self.ctrl_pressed = False

        # 浏览器相关对象
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None

    # ================= 键盘监听部分 =================

    def on_press(self, key):
        """键盘按下事件回调"""
        try:
            # 1. 记录 Ctrl 被按下
            if key == CTRL_KEY:
                self.ctrl_pressed = True
                # print(f"按键: {key} {repr(key)} (Ctrl 按下)")
                return

            # 2. 检测 Ctrl + Q 组合键
            #    注意：在按住 Ctrl 的时候，key.char 可能是 '\x11'，而不是 'q'
            #    但在 Windows 上，key.vk 仍然是 81（Q 键的虚拟键码）
            vk = getattr(key, "vk", None)
            if self.ctrl_pressed and vk == Q_VK:
                self.capture_requested = True
                print("⌨️ 检测到 Ctrl + Q，准备捕获当前步骤...")
                return

            # 如果要调试，可以打开这行：
            # print(f"按键: {key} {getattr(key, 'char', None)!r}, vk={getattr(key, 'vk', None)}")

        except Exception as e:
            print(f"键监听错误: {e}")

    def on_release(self, key):
        """键盘抬起事件回调"""
        try:
            if key == CTRL_KEY:
                self.ctrl_pressed = False
        except Exception as e:
            print(f"键释放监听错误: {e}")

    # ================= 浏览器 & 截图部分 =================

    async def start_browser(self, url: str):
        print(f"🚀 启动录制浏览器... 目标: {url}")

        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            headless=False,
            args=["--start-maximized"],
        )
        self.context = await self.browser.new_context(
            viewport={"width": 1920, "height": 1080}
        )
        self.page = await self.context.new_page()

        try:
            await self.page.goto(url)
            print("✅ 页面已加载")
        except Exception as e:
            print(f"❌ 页面导航失败: {e}")

    async def capture_logic(self):
        """真正执行截图 + 元素信息采集的逻辑"""
        if not self.page:
            print("⚠️ 浏览器页面尚未初始化，无法截图。")
            return

        self.step_counter += 1
        timestamp = time.strftime("%H%M%S")
        filename = f"step_{self.step_counter:02d}_{timestamp}.png"
        path = os.path.join(self.images_dir, filename)

        print(f"⚡ [Step {self.step_counter}] Ctrl + Q 已触发，开始分析鼠标悬停元素...")

        try:
            # 1. 在页面内查找当前 :hover 的元素，并进行临时高亮
            element_info = await self.page.evaluate(
                """
                () => {
                    try {
                        const hoverList = document.querySelectorAll(':hover');
                        if (!hoverList || hoverList.length === 0) {
                            return null;
                        }

                        // 取最内层的 hover 元素
                        let target = hoverList[hoverList.length - 1];

                        // 常见场景：图片在 <a> 内，把点击目标上提一层
                        if (target.tagName === 'IMG' && target.parentElement && target.parentElement.tagName === 'A') {
                            target = target.parentElement;
                        }

                        const originalOutline = target.style.outline;
                        const originalBoxShadow = target.style.boxShadow;
                        const originalZIndex = target.style.zIndex;

                        // 高亮目标
                        target.style.outline = '4px solid #ff0000';
                        target.style.boxShadow = '0 0 12px rgba(255,0,0,0.7)';
                        target.style.zIndex = '999999';

                        let text =
                            (target.innerText || '').trim() ||
                            target.getAttribute('aria-label') ||
                            target.getAttribute('alt') ||
                            target.getAttribute('title') ||
                            '';

                        text = text.replace(/[\\n\\r]+/g, ' ').trim().substring(0, 80);

                        return {
                            tag: target.tagName,
                            text: text || 'Element',
                        };
                    } catch (e) {
                        console.error('capture evaluate error', e);
                        return null;
                    }
                }
                """
            )

            if not element_info:
                print("   ⚠️ 未检测到悬停元素（鼠标是否在页面内？）")
                # 仍然可以截个全屏，避免丢步骤
                await self.page.screenshot(path=path, full_page=False)
                self.actions_log.append(
                    {
                        "step_id": self.step_counter,
                        "tag": "UNKNOWN",
                        "text": "未识别元素（仅截图）",
                        "timestamp": timestamp,
                        "screenshot_file": f"images/{filename}",
                    }
                )
                print("   ✅ 已保存一张兜底截图。")
                return

            print(f"   🎯 锁定目标: [{element_info['tag']}] {element_info['text']}")

            # 2. 截图（当前视口即可，full_page=False，这样不至于太长）
            await self.page.screenshot(path=path, full_page=False)

            # 3. 记录步骤信息
            self.actions_log.append(
                {
                    "step_id": self.step_counter,
                    "tag": element_info["tag"],
                    "text": element_info["text"],
                    "timestamp": timestamp,
                    "screenshot_file": f"images/{filename}",
                }
            )
            print(f"   ✅ 截图已保存: {path}")

            # 高亮的清理可以简单依赖页面重绘，这里就不再额外清理了

        except Exception as e:
            print(f"   ❌ 捕获失败: {e}")

    async def stop(self):
        """保存 JSON + 安全关闭浏览器/Playwright"""
        print("\n🛑 正在保存录制数据...")

        # 1. 保存 actions.json
        try:
            os.makedirs(self.output_dir, exist_ok=True)
            json_path = os.path.join(self.output_dir, "actions.json")
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(self.actions_log, f, ensure_ascii=False, indent=2)
            print(f"📄 actions.json 已保存: {os.path.abspath(json_path)}")
        except Exception as e:
            print(f"⚠️ 保存 JSON 失败: {e}")

        # 2. 关闭浏览器
        try:
            if self.browser:
                await self.browser.close()
        except Exception as e:
            # 这里就是你之前遇到的异常，现在会被优雅打印并忽略
            print(f"⚠️ 关闭浏览器时异常（忽略）: {e}")

        # 3. 停止 Playwright
        try:
            if self.playwright:
                await self.playwright.stop()
        except Exception as e:
            print(f"⚠️ 停止 Playwright 时异常（忽略）: {e}")

        print(f"✨ 录制完成，共记录 {len(self.actions_log)} 步。")

    # ================= 主控制流程 =================


async def main():
    recorder = GlobalHotkeyRecorder(output_dir="mop_amazon_final")

    # 启动浏览器
    await recorder.start_browser("https://www.amazon.com")

    # 启动键盘监听
    listener = keyboard.Listener(
        on_press=recorder.on_press,
        on_release=recorder.on_release,
    )
    listener.start()

    print("\n" + "=" * 50)
    print("  🎹 键盘控制模式（手动录制）")
    print("  🔥 当前热键: 【Ctrl + Q】")
    print("  使用方法：")
    print("    1. 鼠标悬停在目标元素上（如搜索框、按钮）")
    print("    2. 按下 Ctrl + Q（终端会提示正在捕获）")
    print("    3. 看到 '✅ 截图已保存' 后，继续下一步操作")
    print("    4. 录制完成后，在终端按 Ctrl + C 退出")
    print("=" * 50 + "\n")

    try:
        while recorder.running:
            if recorder.capture_requested:
                recorder.capture_requested = False
                await recorder.capture_logic()
            await asyncio.sleep(0.1)

    except KeyboardInterrupt:
        print("\n检测到退出信号 (Ctrl + C)，准备结束录制...")
    finally:
        # 停止键盘监听
        listener.stop()
        # 保存数据并安全关闭浏览器
        await recorder.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        # 再兜一层，防止在 asyncio.run 外层被打断
        print("\n👋 录制被中断。")
