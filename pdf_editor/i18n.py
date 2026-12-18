"""Lightweight Chinese/English UI translation (no Qt Linguist required): wrap strings with trf(); retranslate existing windows after switching language."""
from __future__ import annotations

import re
from typing import Any, Iterable

_language = "zh"

# Prefer complete phrases (to avoid jumbled word order when Chinese words are split)
_EXACT: dict[str, str] = {
    # General
    "屏幕取字": "Screen OCR",
    "文字编辑器": "PDF Text Editor",
    "PDF 文字编辑器": "PDF Text Editor",
    "PDF 编辑器": "PDF Editor",
    "设置": "Settings",
    "取消": "Cancel",
    "保存": "Save",
    "确定": "OK",
    "关闭": "Close",
    "打开": "Open",
    "退出": "Exit",
    "重试": "Retry",
    "停止": "Stop",
    "发送": "Send",
    "删除": "Delete",
    "完成": "Done",
    "复制": "Copy",
    "导出": "Export",
    "默认": "Default",
    "模型": "Model",
    "任务": "Task",
    "语言": "Language",
    "历史对话": "History",
    "新对话": "New chat",
    "未连接": "Not connected",
    "连接中": "Connecting",
    "已连接": "Connected",
    "连接失败": "Connection failed",
    "已标定": "Calibrated",
    "未标定": "Not calibrated",
    "标定错误": "Calibration error",
    "识别失败": "Recognition failed",
    "识别完成": "Recognition complete",
    "正在识别…": "Recognizing…",
    "正在分析…": "Analyzing…",
    "已取消": "Canceled",
    "已保存设置": "Settings saved",
    "已取消": "Canceled",
    # OCR Interface
    "框选识别": "Region OCR",
    "滚动捕获": "Scroll Capture",
    "整窗识别": "Window OCR",
    "重拍上次区域": "Recapture last region",
    "曲线取点": "Curve Digitizer",
    "曲线取点     ": "Curve Digitizer     ",
    "复制 TSV（整表）": "Copy TSV (table)",
    "复制 TSV（含表头）": "Copy TSV (with header)",
    "复制选中": "Copy selection",
    "更多复制": "More copy",
    "导出文件": "Export",
    "撤销表格编辑": "Undo table edit",
    "数据表": "Data Table",
    "代码 / 文本": "Code / Text",
    "首行是表头": "First row is header",
    "首列是行名": "First column is row names",
    "原图对照": "Source Image",
    "AI 分析": "AI Analysis",
    "AI 助手": "AI Assistant",
    "分析结果": "Result",
    "任务": "Task",
    "转成 MATLAB 代码": "Convert to MATLAB code",
    "转成 Python 代码": "Convert to Python code",
    "分析这批数据": "Analyze this data",
    "修正 OCR 错误并整理代码": "Fix OCR errors and format code",
    "自定义问题（基于当前内容）": "Custom question (based on current content)",
    "发送到 OpenCode": "Send to OpenCode",
    "复制回复": "Copy reply",
    "复制代码块": "Copy code block",
    "另存代码…": "Save code…",
    "跟随 OpenCode 默认": "Follow OpenCode default",
    "打开/收起 AI 分析": "Open/close AI analysis",
    "保存为…": "Save as…",
    "另存代码": "Save code",
    "将发送：": "Will send: ",
    "还没有分析结果": "No analysis result yet",
    "正在分析，请稍候…": "Analyzing, please wait…",
    "正在等待回复…": "Waiting for reply…",
    "热键修饰键": "Hotkey modifiers",
    "自动滚动起始步长": "Auto-scroll step",
    "最大捕获帧数": "Max capture frames",
    "最大拼接高度": "Max stitch height",
    "自动滚动前延时": "Delay before auto-scroll",
    "OCR 速度": "OCR speed",
    "极速模式（关闭文字方向分类，文字正向时识别更快）": "Fast mode (skip text orientation classification; faster for upright text)",
    "启用 AI 分析（把识别结果发送到本机 OpenCode）": "Enable AI analysis (send OCR result to local OpenCode)",
    "AI 分析": "AI Analysis",
    "AI 内容默认关闭": "AI is disabled by default",
    "语言 / Language": "Language / 语言",
    "简体中文": "简体中文",
    "English": "English",
    "页面": "Pages",
    "选中文字": "Selected Text",
    "页面信息": "Page Info",
    "未打开文件": "No file opened",
    "适配宽度": "Fit width",
    "打开 PDF": "Open PDF",
    "添加文字": "Add Text",
    "编辑文字": "Edit Text",
    "删除文字": "Delete Text",
    "撤销": "Undo",
    "重做": "Redo",
    "保存为": "Save As",
    "文字属性": "Text Properties",
    "内容": "Content",
    "字体": "Font",
    "字号": "Font Size",
    "颜色": "Color",
    "对齐": "Alignment",
    "加粗": "Bold",
    "斜体": "Italic",
    "确定修改": "Apply",
    "页面缩略图": "Page Thumbnails",
    "AI 助手": "AI Assistant",
    "新对话": "New chat",
    "历史对话": "History",
    "助手正在处理中": "Assistant is working",
    "用一句话修改当前 PDF": "Edit the current PDF with one sentence",
    "Enter 发送 · Shift+Enter 换行": "Enter to send · Shift+Enter for newline",
    "收起 AI 助手": "Collapse AI assistant",
    "收起 AI 分析": "Collapse AI analysis",
    "帮助": "Help",
    "关于": "About",
    "提示": "Notice",
    "警告": "Warning",
    "错误": "Error",
}

# Phrase-level replacements (applied in descending length order; supports f-string dynamic messages)
_PHRASES: list[tuple[str, str]] = [
    ("屏幕取字", "Screen OCR"),
    ("PDF 文字编辑器", "PDF Text Editor"),
    ("文字编辑器", "Text Editor"),
    ("PDF 编辑器", "PDF Editor"),
    ("框选并进入滚动捕获", "Capture region for scroll capture"),
    ("滚轮完全驱动不了", "If the mouse wheel cannot drive it at all"),
    ("自定义问题（基于当前内容）", "Custom question (based on current content)"),
    ("修正 OCR 错误并整理代码", "Fix OCR errors and format code"),
    ("转成 MATLAB 代码", "Convert to MATLAB code"),
    ("转成 Python 代码", "Convert to Python code"),
    ("分析这批数据", "Analyze this data"),
    ("框选识别", "Region OCR"),
    ("滚动捕获上次区域", "Scroll capture last region"),
    ("滚动捕获", "Scroll Capture"),
    ("整窗识别", "Window OCR"),
    ("重拍上次区域", "Recapture last region"),
    ("曲线取点", "Curve Digitizer"),
    ("复制 TSV（整表）", "Copy TSV (table)"),
    ("复制 TSV（含表头）", "Copy TSV (with header)"),
    ("复制选中", "Copy selection"),
    ("更多复制", "More copy"),
    ("复制为 MATLAB 代码", "Copy as MATLAB code"),
    ("复制为 Python 代码", "Copy as Python code"),
    ("复制为 Python 列表", "Copy as Python list"),
    ("复制为 Markdown 表格", "Copy as Markdown table"),
    ("复制为 CSV", "Copy as CSV"),
    ("复制为 HTML 表格", "Copy as HTML table"),
    ("复制回复", "Copy reply"),
    ("复制代码块", "Copy code block"),
    ("复制全部", "Copy all"),
    ("另存代码…", "Save code…"),
    ("导出文件", "Export"),
    ("导出 CSV…", "Export CSV…"),
    ("导出 TSV…", "Export TSV…"),
    ("导出 MATLAB 代码 (.m)…", "Export MATLAB code (.m)…"),
    ("导出 Python 代码 (.py)…", "Export Python code (.py)…"),
    ("导出 CSV", "Export CSV"),
    ("导出 TSV", "Export TSV"),
    ("导出 MATLAB", "Export MATLAB"),
    ("导出 Python", "Export Python"),
    ("另存代码/文本…", "Save code/text…"),
    ("另存为", "Save as"),
    ("撤销表格编辑", "Undo table edit"),
    ("撤销编辑", "Undo edits"),
    ("撤销", "Undo"),
    ("重做", "Redo"),
    ("数据表", "Data Table"),
    ("代码 / 文本", "Code / Text"),
    ("首行是表头", "First row is header"),
    ("首列是行名", "First column is row names"),
    ("原图对照", "Source Image"),
    ("AI 分析", "AI Analysis"),
    ("AI 助手", "AI Assistant"),
    ("AI 回复已复制到剪贴板", "AI reply copied to clipboard"),
    ("AI 代码块已复制到剪贴板", "AI code block copied to clipboard"),
    ("AI 代码已另存为", "AI code saved to"),
    ("分析结果", "Result"),
    ("将发送：", "Will send: "),
    ("还没有分析结果", "No analysis result yet"),
    ("正在分析，请稍候…", "Analyzing, please wait…"),
    ("正在等待回复…", "Waiting for reply…"),
    ("跟随 OpenCode 默认", "Follow OpenCode default"),
    ("发送到 OpenCode", "Send to OpenCode"),
    ("可选补充要求，例如：写成函数并加注释；自定义问题必填", "Optional extra instructions, e.g. write a function with comments; required for custom question"),
    ("默认关闭；只有你点击下方按钮才会发送。发送的是当前识别文本（不含截图），会经本机 OpenCode 转交给你配置的模型服务（可能是云端）。", "Disabled by default; nothing is sent until you click the button below. Only the current recognized text (no screenshot) is sent through local OpenCode to your configured model provider (possibly cloud)."),
    ("OpenCode 连接后将显示版本与模型", "OpenCode version and model will appear after connecting"),
    ("正在连接本机 OpenCode，准备独立分析会话…", "Connecting to local OpenCode and preparing an analysis session…"),
    ("正在连接本机 OpenCode…", "Connecting to local OpenCode…"),
    ("OpenCode 暂不可用", "OpenCode unavailable"),
    ("OpenCode 暂不可用，请检查安装与配置。", "OpenCode unavailable. Please check installation and configuration."),
    ("连接 OpenCode 出错，请重试。", "Failed to connect to OpenCode. Please retry."),
    ("默认开启：关闭 0°/180° 方向分类，速度更快；竖排或横向文字不受影响。如果截图文字上下颠倒（180°），取消勾选后重新识别即可自动转正。", "On by default: skips 0°/180° orientation classification for faster recognition; upright and portrait text are unaffected. For upside-down (180°) text, uncheck and re-run OCR."),
    ("默认 Ctrl+Alt+Shift：比 Alt+Shift 更不容易和 MATLAB / 输入法快捷键冲突。至少保留 Ctrl 或 Alt 之一。", "Default Ctrl+Alt+Shift avoids conflicts with MATLAB / IME hotkeys better than Alt+Shift. Keep at least Ctrl or Alt."),
    ("默认关闭。开启后仍需你在结果窗口手动点击发送；发送的是当前表格/代码文本（不含截图），会经本机 OpenCode 转交给你配置的模型服务（可能是云端）。", "Off by default. Even when enabled, you must click Send in the result window. Only the current table/code text (no screenshot) is sent through local OpenCode to your configured model provider (possibly cloud)."),
    ("支持歪斜/旋转/轻微透视 · 半自动锚点追踪 · 结果进入表格并可导出", "Handles rotation/perspective · semi-auto anchor tracking · result goes to editable table & export"),
    ("选择 1–4 号点，在左图点击对应刻度/网格位置，并填写该点的数据 X、Y；4 个点不要共线。X、Y 轴均按“向上/向右增大”，支持旋转和轻微透视。", "Pick point 1–4, click the corresponding tick/grid position on the left image, and enter its data X, Y. The 4 points must not be collinear; X increases right and Y increases up. Rotation and slight perspective are supported."),
    ("选择 1–4 号点，在左图点击对应刻度位置，并填写其数据 X、Y（4 点不要共线）。", "Pick point 1–4, click the corresponding tick on the left image, and enter its data X/Y (4 non-collinear points)."),
    ("切到“加曲线锚点”，在目标曲线上点击起止点和 1–3 个中间锚点（峰谷/拐点处最好也点一下）；程序会按锚点附近取色并追踪。同色重叠时可多加点或手动修正表格。", "Switch to Add Curve Anchors, click start/end and 1–3 intermediate anchors on the target curve (include peaks/valleys). Color is sampled near anchors for tracking. For overlapping same-color curves, add more anchors or fix the table manually."),
    ("标定取点：请点击图上第 {n} 个参考点对应的刻度位置。", "Calibration: click the tick position for reference point {n} on the image."),
    ("拖动框选识别区域 · 右键 / Esc 取消", "Drag to select OCR region · Right-click / Esc to cancel"),
    ("拖动框选识别区域（仅当前显示器） · 右键 / Esc 取消", "Drag to select OCR region (current monitor) · Right-click / Esc to cancel"),
    ("正在识别文字（首次加载模型可能需要几秒）…", "Recognizing text (first model load may take a few seconds)…"),
    ("正在识别文字，请稍候…", "Recognizing text, please wait…"),
    ("正在识别文字，请稍候…（首次运行可能需要加载模型）", "Recognizing text, please wait… (first run may load models)"),
    ("正在识别长图分片", "Recognizing long-image tile"),
    ("完成后自动填充表格/代码", "table/code will be filled automatically"),
    ("完成后自动拼表", "table will be built automatically"),
    ("正在取消识别…", "Canceling recognition…"),
    ("正在取消滚动捕获…", "Canceling scroll capture…"),
    ("正在完成滚动并准备识别…", "Finishing scroll capture and preparing OCR…"),
    ("正在滚动捕获…", "Scroll capturing…"),
    ("正在识别…", "Recognizing…"),
    ("正在识别中，请稍候。", "Recognition is already running, please wait."),
    ("正在框选区域", "Selecting a region"),
    ("正在滚动捕获", "Scroll capture is running"),
    ("正在识别文字", "Recognizing text"),
    ("AI 正在分析", "AI is analyzing"),
    ("请先选择自动滚动 / 手动滚动 / 取消", "Please choose auto-scroll / manual-scroll / cancel first"),
    ("，请先完成或取消当前操作。", ", please finish or cancel the current operation first."),
    ("正在框选区域，请先完成或取消当前操作。", "A region selection is in progress; finish or cancel it first."),
    ("已取消", "Canceled"),
    ("已保存设置", "Settings saved"),
    ("识别完成", "Recognition complete"),
    ("识别失败", "Recognition failed"),
    ("捕获失败", "Capture failed"),
    ("就绪", "Ready"),
    ("未标定", "Not calibrated"),
    ("已标定", "Calibrated"),
    ("标定错误", "Calibration error"),
    ("标定失败：", "Calibration failed: "),
    ("标定：", "Calibration: "),
    ("未取点", "No point"),
    ("当前：", "Current: "),
    ("当前表格", "Current table"),
    ("当前", "Current"),
    ("窗口", "Window"),
    ("设置", "Settings"),
    ("工作方式", "How it works"),
    ("框选", "Region capture"),
    ("① 框选：拖动框住屏幕上的表格或代码（冻结画面、不遮挡内容）", "① Capture: drag to select a table or code on screen (frozen image, no overlap)"),
    ("② 滚动捕获：几百行内容可选“自动滚动”，或“手动滚动”后缓慢向下滚，自动配准拼接成长图", "② Scroll Capture: for hundreds of lines use Auto-scroll, or Manual-scroll slowly; frames are registered and stitched into a long image"),
    ("③ 结果：表格进入可编辑网格（复制 TSV / MATLAB / Python / CSV）；代码进入带行号的编辑器", "③ Result: tables go to an editable grid (copy TSV / MATLAB / Python / CSV); code goes to a line-numbered editor"),
    ("④ 曲线取点：框选平滑曲线/QE 图，4 点标定后按锚点追踪单条曲线，数据进入表格可导出", "④ Curve Digitizer: capture a smooth/QE chart, calibrate with 4 points, trace one curve using anchors, edit & export x-y data"),
    ("⑤ 低置信度格/字符会高亮，可对照左侧原图逐项核对；AI 分析默认关闭，手动点击才会发送", "⑤ Low-confidence cells/chars are highlighted for checking against the source image; AI analysis is off by default and only sends when clicked"),
    ("热键在后台一直有效；滚动中按", "Hotkeys stay active in background; during scrolling press"),
    ("可提前完成并识别。", "to finish and recognize early."),
    ("隐藏到托盘", "Hide to tray"),
    ("隐藏到托盘", "Hide to tray"),
    ("显示主界面", "Show main window"),
    ("重拍上次区域", "Recapture last region"),
    ("还没有上次框选区域", "No last region yet"),
    ("用上次框选的区域重新截屏识别（适合结果刷新）", "Screenshot the last selected region again (useful when results refresh)"),
    ("滚动上次区域", "Scroll last region"),
    ("滚动捕获上次区域", "Scroll-capture last region"),
    ("还没有上次滚动区域", "No last scroll region yet"),
    ("用上次的滚动区域重新捕获（适合反复导出长结果）", "Re-capture the last scroll region (useful for repeated exports)"),
    ("抓取当前前台窗口（例如外层 RDP 客户端）的可见区域并识别", "Capture the visible area of the foreground window (e.g. outer RDP client) and OCR it"),
    ("几百行输出：自动滚屏或手动滚动拼接", "Hundreds of lines: auto or manual scroll + stitch"),
    ("拖拽选区，识别表格 / 代码 / 文本", "Drag to select and OCR tables / code / text"),
    ("框选平滑曲线图，标定坐标轴后按锚点追踪单条曲线", "Capture a smooth chart, calibrate axes and trace one curve with anchors"),
    ("以锚点追踪当前曲线", "Trace current curve"),
    ("按锚点追踪当前曲线", "Trace current curve from anchors"),
    ("加曲线锚点", "Add curve anchors"),
    ("标定取点", "Calibration point"),
    ("清除锚点", "Clear anchors"),
    ("曲线", "Curve"),
    ("曲线名/变量名", "Curve / variable name"),
    ("已删除曲线", "Deleted curve"),
    ("已删除曲线 ", "Deleted curve "),
    ("已追踪 ", "Traced "),
    ("个点", "points"),
    ("颜色", "color"),
    ("低置信/推断", "low-confidence/inferred"),
    ("个低置信/推断点已在表格中标黄，可手动核对修正。", "low-confidence/inferred points highlighted in the table for review."),
    ("个低置信/推断点已在表格中标黄，可手动核对修正", "low-confidence/inferred points highlighted in the table for review"),
    ("结果已填入表格，可直接编辑或复制导出。", "Result filled into the table; edit, copy or export directly."),
    ("尚未标定", "Not calibrated"),
    ("尚未标定，无法新建对话。", "Not calibrated"),
    ("移动鼠标查看数据坐标", "Move mouse to view data coordinates"),
    ("移动鼠标查看数据坐标", "Move mouse to view data coordinates"),
    ("像素", "px"),
    ("数据", "Data"),
    ("已复制", "Copied"),
    ("整表 TSV（含表头 x、y）", "full TSV table (with x, y header)"),
    ("已复制当前曲线为 CSV。", "Copied current curve as CSV."),
    ("已复制 MATLAB 代码（变量名取曲线名，列名取表头）。", "Copied MATLAB code (variable name = curve name, columns = header)."),
    ("已复制 Python 代码。", "Copied Python code."),
    ("已复制 Markdown 表格。", "Copied Markdown table."),
    ("已复制整表 TSV", "Copied full table TSV"),
    ("已复制选区：", "Copied selection: "),
    ("已复制整表（TSV，可直接粘贴到 Excel / MATLAB）", "Copied full table (TSV, paste into Excel / MATLAB)"),
    ("已复制选中文本", "Copied selected text"),
    ("已复制全部文本", "Copied all text"),
    ("已粘贴并覆盖", "Pasted and overwrote"),
    ("个单元格（Ctrl+Z 可撤销）", "cells (Ctrl+Z to undo)"),
    ("已撤销表格编辑", "Undid table edit"),
    ("已重做表格编辑", "Redid table edit"),
    ("没有可撤销的表格编辑", "No table edit to undo"),
    ("没有可重做的表格编辑", "No table edit to redo"),
    ("已导出：", "Exported: "),
    ("已保存：", "Saved: "),
    ("当前没有可复制的文本", "No text to copy"),
    ("当前没有可保存的内容", "Nothing to save"),
    ("请先在编辑器中选中文字", "Select text in the editor first"),
    ("另存为", "Save as"),
    ("保存失败", "Save failed"),
    ("导出失败", "Export failed"),
    ("写入文件失败：", "Failed to write file: "),
    ("无法生成发送内容", "Cannot build message"),
    ("生成要发送的文本时出错：", "Error building text to send: "),
    ("没有内容", "No content"),
    ("当前没有可发送的识别内容。", "There is no recognized content to send."),
    ("提示", "Notice"),
    ("内容较长", "Content is long"),
    ("本次将发送约 ", "About "),
    (" 个字符，可能超出模型上下文或产生较多 token 消耗。\n是否继续发送？", " characters will be sent; this may exceed the model context or consume many tokens.\nContinue?"),
    ("选择“自定义问题”时，请在补充要求里填写你的问题。", "For \"Custom question\", please enter your question in the extra instructions."),
    ("无法生成发送内容", "Cannot generate content"),
    ("另存 AI 生成的代码", "Save AI-generated code"),
    ("已另存：", "Saved as: "),
    # Table and Editor
    ("数据", "Data"),
    ("低置信度", "low confidence"),
    ("异常数值", "invalid numbers"),
    ("格", "cells"),
    ("含表头/行名格式", "with header/row-name format"),
    ("表格名称：", "Table name: "),
    ("数据区", "Data area"),
    ("首行为列名", "first row is header"),
    ("首列已作为行名", "first column is row names"),
    ("本页尚未修改", "No edits on this page"),
    ("电子文字页", "Digital text page"),
    ("扫描图片页", "Scanned image page"),
    ("混合页面", "Mixed page"),
    ("页面", "Page"),
    ("未打开文件", "No file opened"),
    ("选择文件", "Choose file"),
    ("所有文件", "All files"),
    ("PDF 文件", "PDF files"),
    ("保存 PDF", "Save PDF"),
    ("打开 PDF 文件", "Open PDF file"),
    ("另存为新 PDF", "Save as new PDF"),
    ("文件名", "File name"),
    ("修改后记得保存", "Remember to save after editing"),
    ("缩放", "Zoom"),
    ("适配宽度", "Fit width"),
    ("放大", "Zoom in"),
    ("缩小", "Zoom out"),
    ("编辑选中文字", "Edit selected text"),
    ("修改文字", "Edit text"),
    ("添加文本", "Add text"),
    ("删除", "Delete"),
    ("确定", "OK"),
    ("取消", "Cancel"),
    ("应用", "Apply"),
    ("重置", "Reset"),
    ("关闭", "Close"),
    ("打开", "Open"),
    ("保存", "Save"),
    ("设置", "Settings"),
    ("重试", "Retry"),
    ("停止", "Stop"),
    ("发送", "Send"),
    ("新对话", "New chat"),
    ("历史对话", "History"),
    ("模型", "Model"),
    ("默认", "Default"),
    ("任务", "Task"),
    ("提示", "Notice"),
    ("警告", "Warning"),
    ("错误", "Error"),
    ("失败", "failed"),
    ("成功", "succeeded"),
    ("请稍候", "please wait"),
    ("正在", "Now "),
    ("正在连接", "Connecting"),
    ("正在处理", "Processing"),
    ("正在加载", "Loading"),
    ("正在识别", "Recognizing"),
    ("正在分析", "Analyzing"),
    ("正在等待", "Waiting"),
    ("正在捕获", "Capturing"),
    ("正在滚动", "Scrolling"),
    ("正在取消", "Canceling"),
    ("正在完成", "Finishing"),
    ("正在预热", "Warming up"),
    ("已完成", "Done"),
    ("已连接", "Connected"),
    ("未连接", "Not connected"),
    ("未打开", "Not opened"),
    ("未找到", "Not found"),
    ("无法", "Unable to "),
    ("不能", "Cannot "),
    ("请", "Please "),
    ("是否继续", "Continue?"),
    ("是否继续发送？", "Continue sending?"),
    ("上下文", "context"),
    ("模型上下文", "model context"),
    ("剪贴板", "clipboard"),
    ("文件", "file"),
    ("文件夹", "folder"),
    ("目录", "directory"),
    ("路径", "path"),
    ("工作区", "workspace"),
    ("会话", "session"),
    ("对话", "conversation"),
    ("问题", "question"),
    ("回复", "reply"),
    ("结果", "result"),
    ("内容", "content"),
    ("文本", "text"),
    ("文字", "text"),
    ("代码", "code"),
    ("表格", "table"),
    ("网格", "grid"),
    ("行", "rows"),
    ("列", "columns"),
    ("单元格", "cell"),
    ("选区", "selection"),
    ("原图", "source image"),
    ("长图", "long image"),
    ("分片", "tile"),
    ("滚动", "scroll"),
    ("截图", "screenshot"),
    ("图像", "image"),
    ("图片", "image"),
    ("窗口", "window"),
    ("区域", "region"),
    ("屏幕", "screen"),
    ("热键", "hotkey"),
    ("全局", "global"),
    ("快捷键", "shortcut"),
    ("修饰键", "modifiers"),
    ("字母", "letter"),
    ("语言", "language"),
    ("中文", "Chinese"),
    ("英文", "English"),
    ("极速模式", "Fast mode"),
    ("方向分类", "orientation classification"),
    ("对数坐标", "log scale"),
    ("坐标轴", "axes"),
    ("标定", "Calibration"),
    ("锚点", "anchor"),
    ("曲线", "curve"),
    ("追踪", "trace"),
    ("颜色", "color"),
    ("参考点", "reference point"),
    ("刻度", "tick"),
    ("数据", "data"),
    ("像素", "pixel"),
    ("置信度", "confidence"),
    ("低置信度", "low confidence"),
    ("异常", "invalid"),
    ("数值", "numeric"),
    ("表头", "header"),
    ("行名", "row names"),
    ("列名", "column names"),
    ("变量名", "variable name"),
    ("另存为", "Save as"),
    ("导出", "Export"),
    ("粘贴", "Paste"),
    ("清空", "Clear"),
    ("插入", "Insert"),
    ("图片", "image"),
    ("字体", "Font"),
    ("字号", "Size"),
    ("对齐", "Align"),
    ("加粗", "Bold"),
    ("斜体", "Italic"),
    ("颜色", "Color"),
    ("撤销", "Undo"),
    ("重做", "Redo"),
    ("关闭", "Close"),
    ("收起", "Collapse"),
    ("刷新", "Refresh"),
    ("重命名", "Rename"),
    ("选择", "Select"),
    ("搜索", "Search"),
    ("查找", "Find"),
    ("显示", "Show"),
    ("隐藏", "Hide"),
    ("删除", "Delete"),
    ("添加", "Add"),
    ("新建", "New"),
    ("打开", "Open"),
    ("保存", "Save"),
    ("取消", "Cancel"),
    ("确认", "Confirm"),
    ("确定", "OK"),
    ("应用", "Apply"),
    ("关闭", "Close"),
]

try:
    from .i18n_en import EXTRA_EXACT, EXTRA_PHRASES, EXTRA_REGEX
except Exception:
    EXTRA_EXACT, EXTRA_PHRASES, EXTRA_REGEX = {}, [], []
try:
    from .i18n_app import EXTRA_EXACT as _APP_EXACT, EXTRA_PHRASES as _APP_PHRASES, EXTRA_REGEX as _APP_REGEX
except Exception:
    _APP_EXACT, _APP_PHRASES, _APP_REGEX = {}, [], []
_extra_exact = dict(EXTRA_EXACT)
_extra_exact.update(_APP_EXACT)
_extra_phrases = list(EXTRA_PHRASES) + list(_APP_PHRASES)
_extra_regex = list(EXTRA_REGEX) + list(_APP_REGEX)
_EXACT.update(_extra_exact)
_PHRASES.extend(_extra_phrases)

# Remove duplicates and sort by source phrase length descending (longer phrases first)
_seen_src: set[str] = set()
_ORDERED_PHRASES: list[tuple[str, str]] = []
for _src, _dst in sorted(_PHRASES, key=lambda kv: len(kv[0]), reverse=True):
    if not _src or _src in _seen_src:
        continue
    _seen_src.add(_src)
    _ORDERED_PHRASES.append((_src, _dst))

_ORDERED_EXACT = sorted(_EXACT.items(), key=lambda kv: len(kv[0]), reverse=True)
_REVERSE_EXACT_MAP: dict[str, str] = {}
for _k, _v in _EXACT.items():
    if _v and _k and _v != _k:
        _prev = _REVERSE_EXACT_MAP.get(_v)
        if _prev is None or len(_k) > len(_prev):
            _REVERSE_EXACT_MAP[_v] = _k
_ORDERED_REVERSE_EXACT = sorted(_REVERSE_EXACT_MAP.items(), key=lambda kv: len(kv[0]), reverse=True)
_ORDERED_REVERSE_PHRASES = sorted(
    ((dst, src) for src, dst in _ORDERED_PHRASES if dst and src and dst != src), key=lambda kv: len(kv[0]), reverse=True
)
_PUNCT_EN = {
    "（": " (", "）": ") ", "，": ", ", "。": ". ", "；": "; ", "：": ": ", "！": "! ", "？": "? ",
    "、": ", ", "“": "\"", "”": "\"", "‘": "'", "’": "'", "【": "[", "】": "]", "《": "<", "》": ">",
}
_PUNCT_ZH = {
    " (": "（", ") ": "）", ", ": "，", ". ": "。", "; ": "；", ": ": "：", "! ": "！", "? ": "？",
}
_ASCII_WORD_RE_CACHE: dict[str, re.Pattern[str]] = {}


def get_language() -> str:
    return _language


def set_language(lang: str) -> None:
    global _language
    text = str(lang or "").strip().lower()
    _language = "en" if text.startswith("en") else "zh"


def _apply_rules(text: str, exact: list[tuple[str, str]], phrases: list[tuple[str, str]], direction: str) -> str:
    for src, dst in exact:
        if src == text:
            text = dst
            break
    if direction == "zh":
        text = _apply_reverse_phrases(text, phrases)
    else:
        for src, dst in phrases:
            if src in text:
                text = text.replace(src, dst)
    if direction == "en":
        for src, dst in _PUNCT_EN.items():
            text = text.replace(src, dst)
    return text


def _apply_reverse_phrases(text: str, phrases: list[tuple[str, str]]) -> str:
    for src, dst in phrases:
        if src not in text:
            continue
        # Replace English-only words using word boundaries to avoid affecting other English identifiers
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _./()+\-]*", src):
            pat = _ASCII_WORD_RE_CACHE.get(src)
            if pat is None:
                pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(src) + r"(?![A-Za-z0-9_])")
                _ASCII_WORD_RE_CACHE[src] = pat
            text = pat.sub(dst, text)
        else:
            text = text.replace(src, dst)
    return text


def translate_to_en(text: str) -> str:
    if not isinstance(text, str) or not text:
        return text
    if not re.search(r"[\u4e00-\u9fff]", text):
        return text
    exact_hit = _EXACT.get(text)
    if exact_hit is not None:
        out = exact_hit
        for src_p, dst_p in _PUNCT_EN.items():
            out = out.replace(src_p, dst_p)
        return out
    for pat, repl in _extra_regex:
        try:
            text = re.sub(pat, repl, text)
        except Exception:
            pass
    return _apply_rules(text, _ORDERED_EXACT, _ORDERED_PHRASES, "en")


def translate_to_zh(text: str) -> str:
    if not isinstance(text, str) or not text:
        return text
    out = _apply_rules(text, _ORDERED_REVERSE_EXACT, _ORDERED_REVERSE_PHRASES, "zh")
    for src, dst in _PUNCT_ZH.items():
        out = out.replace(src, dst)
    return out


def translate_text(text: str, lang: str) -> str:
    return translate_to_en(text) if str(lang).lower().startswith("en") else translate_to_zh(text)


def trf(text: Any) -> Any:
    """Translate text: return as-is in Chinese mode; translate via phrase/exact tables in English mode."""
    if not isinstance(text, str) or _language != "en":
        return text
    return translate_to_en(text)


def retranslate_widget_tree(root: Any, lang: str | None = None) -> None:
    """Switch text on existing Qt windows/widgets to the target language (static UI + common status text)."""
    if root is None:
        return
    target = _language if lang is None else ("en" if str(lang).lower().startswith("en") else "zh")

    def conv(s: Any) -> Any:
        if not isinstance(s, str) or not s:
            return s
        if target == "en":
            return translate_to_en(s)
        if re.search(r"[\u4e00-\u9fff]", s):
            return s
        return translate_to_zh(s)

    try:
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import (
            QAbstractButton,
            QComboBox,
            QLabel,
            QLineEdit,
            QPlainTextEdit,
            QTextEdit,
            QWidget,
        )
    except Exception:
        return

    skip_names = {
        "AssistantMarkdown", "UserText", "AssistantBubble", "UserBubble", "ToolCard", "PermissionCard",
        "CodeEditor", "AiResponse", "CurveCanvas", "ImageViewer", "CanvasScroll", "PageCanvas",
    }

    def skipped(obj: Any) -> bool:
        if getattr(obj, "objectName", lambda: "")() in skip_names:
            return True
        try:
            parent = obj.parent()
            while parent is not None:
                if callable(getattr(parent, "objectName", None)) and parent.objectName() in skip_names:
                    return True
                parent = parent.parent()
        except Exception:
            pass
        return False

    objs: list[Any] = [root]
    try:
        objs.extend(root.findChildren(QWidget))
    except Exception:
        pass
    try:
        objs.extend(root.findChildren(QAction))
    except Exception:
        pass
    seen: set[int] = set()
    for obj in objs:
        if obj is None or id(obj) in seen:
            continue
        seen.add(id(obj))
        if skipped(obj):
            continue
        try:
            if isinstance(obj, QWidget):
                t = obj.windowTitle()
                if t:
                    nt = conv(t)
                    if nt != t:
                        obj.setWindowTitle(nt)
                tip = obj.toolTip()
                if tip:
                    nt = conv(tip)
                    if nt != tip:
                        obj.setToolTip(nt)
            if isinstance(obj, QLabel):
                t = obj.text()
                nt = conv(t)
                if nt != t:
                    obj.setText(nt)
            elif isinstance(obj, QAbstractButton):
                t = obj.text()
                nt = conv(t)
                if nt != t:
                    obj.setText(nt)
            elif isinstance(obj, QComboBox):
                for i in range(obj.count()):
                    t = obj.itemText(i)
                    nt = conv(t)
                    if nt != t:
                        obj.setItemText(i, nt)
            elif isinstance(obj, QLineEdit):
                t = obj.placeholderText()
                if t:
                    nt = conv(t)
                    if nt != t:
                        obj.setPlaceholderText(nt)
            elif isinstance(obj, (QPlainTextEdit, QTextEdit)):
                t = obj.placeholderText()
                if t:
                    nt = conv(t)
                    if nt != t:
                        obj.setPlaceholderText(nt)
            if isinstance(obj, QAction):
                t = obj.text()
                nt = conv(t)
                if nt != t:
                    obj.setText(nt)
                tip = obj.toolTip()
                if tip:
                    nt = conv(tip)
                    if nt != tip:
                        obj.setToolTip(nt)
        except Exception:
            continue


def retranslate_app(app: Any, lang: str | None = None) -> None:
    if lang is not None:
        set_language(lang)
    try:
        for w in app.topLevelWidgets():
            retranslate_widget_tree(w)
    except Exception:
        pass
