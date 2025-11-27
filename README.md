# Auto SOP/LLM Toolchain

用于录制网页操作并通过 LLM（Gemini 或 AliQW/DashScope）生成 SOP 文档的脚本集合。

## 目录结构
- mop_cli.py：入口 CLI，支持 manual/auto 流程与 LLM 选择
- auto_recorder.py：自动录制（Playwright）
- postprocess_actions.py：动作清洗
- auto_extract_context_for_ai.py：auto 模式文档生成
- extract_context_for_ai.py：manual 模式文档生成
- recorder_sop.py：手动录制脚本
- mop_amazon_auto/：auto 录制结果与截图
- mop_amazon_final/：manual 录制结果与截图
- Amazon_SOP_Draft_auto_aliqw.md / Amazon_SOP_Draft_auto_gemini.md：示例输出
- mop_cli_01.zip：原始打包文件（保留）

## 依赖安装（建议虚拟环境）
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install playwright requests pillow google-genai
python -m playwright install chromium  # 安装录制用浏览器
```

## 必要环境变量
- Gemini：`GEMINI_API_KEY`（可选 `GEMINI_MODEL`）
- AliQW/DashScope：`ALI_QW_API_KEY` 或 `DASHSCOPE_API_KEY`（可选 `ALI_QW_MODEL`, `ALI_QW_ENDPOINT`）
- 可选：`LLM_PROVIDER`、`MOP_INPUT_DIR`、`OUTPUT_FILE`

## 使用示例
- 交互菜单：`python mop_cli.py`
- 自动全流程（默认 Gemini）：`python mop_cli.py auto`
- 自动全流程（AliQW）：`python mop_cli.py auto --llm aliqw`
- 禁用元素裁剪截图：`python mop_cli.py auto --no-clip`
- 手动全流程（Gemini）：`python mop_cli.py manual --llm gemini`

## 说明
- 生成的 MD 文档默认保存在项目根目录（自动模式文件名带上所选 LLM）。
- auto/manual 输入目录可用环境变量覆盖。

## 打包文件
- `auto_sop_package.zip`：当前目录内容打包，用于上传 GitHub。
