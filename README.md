# PDF Text Editor

A Windows desktop tool for editing text directly inside PDFs — both **digital text PDFs and scanned/image PDFs** are supported. Manual editing runs fully offline and never overwrites the original file. It also includes an optional **AI Assistant** that uses your locally installed OpenCode 2.x service to modify the currently open PDF with natural-language instructions.

## Features

### Digital text pages
- Extract visible text and turn it into clickable blocks: click to select, double-click to edit, replace or delete in place.
- Three-level font matching: reuse the embedded font first, then match a system font by name, then fall back to the closest font.
- Preserve font size, color and baseline; shrink text or wrap lines automatically when it overflows.
- Add new text boxes with font, size, color, bold/italic, alignment, auto-fit and auto-wrap controls.

### Scanned pages / image PDFs
- Opening a scanned page triggers offline OCR automatically (RapidOCR + ONNX Runtime, built-in Chinese/English models, no internet required).
- Blue dashed boxes mark editable text lines; replace one or more lines in place.
- Repair the local paper background before overlaying new text, preserving the rest of the page.
- New text is real selectable/searchable vector text; stale hidden OCR layers are removed.
- Visual font matching estimates font family, size, weight, color and slant from the original glyphs; you can override the font in the editor.

### Built-in AI Assistant (natural language PDF editing)
- Click **AI Assistant** in the toolbar to open the right-side chat panel and type instructions such as “change Party A on page 1 to …” or “add a line at the end”.
- Connects to a locally installed **OpenCode 2.x** background service and calls PDF tools through the app's built-in MCP bridge. No bundled Node/OpenCode runtime is required.
- Edits target the document currently open in memory: the canvas updates live and changes use the same undo stack as manual edits.
- Nothing is saved automatically; saving only happens when explicitly requested (or via **Save As…**), and the original PDF is never overwritten.
- Portable single-exe layout: dedicated OpenCode workspace and config are generated under `%LOCALAPPDATA%\PDFTextEditor`.
- **Switchable models**: the chat header has a **Model** dropdown and **Variant** dropdown listing models available in local OpenCode (provider/name shown), plus “Follow OpenCode default”. Selecting a model immediately switches the current session through OpenCode's session-model API and persists the choice across new conversations and restarts.

### General
- **English / Chinese UI switching**: click the **EN / 中文** button in the top bar to switch the interface instantly; the language preference is remembered.
- Automatic digital/scanned/mixed page detection.
- Add Text tool: drag a text box directly on the page.
- Undo / redo (up to 80 steps).
- Password-protected PDFs: prompt for the password on open.
- Zoom (Ctrl+wheel, toolbar buttons, fit width), page thumbnail navigation, drag-and-drop file opening.
- Save as a new PDF with automatic font subsetting to keep file size reasonable.
- PySide6 modern UI; manual editing and OCR run fully offline.

## Quick Start

Run the packaged single-file executable:

```
dist\PDFTextEditor.exe
```

No Python installation is needed. On first launch the single-file exe extracts its runtime, which may take a few seconds. You can also drag a PDF file onto the window or the exe icon.

**Copying just this single exe to another Windows PC works too** (including the AI Assistant), provided that PC has:

1. **OpenCode 2.x CLI** installed (`opencode` in `PATH`, or at a default location such as `~/.opencode/bin/opencode.exe`);
2. OpenCode already logged in and configured with a working model/provider;
3. Network access to your configured model service when using the AI Assistant (manual editing works offline).

No Python, source files, samples or config files need to be copied. On first run the app creates its state and dedicated OpenCode workspace under `%LOCALAPPDATA%\PDFTextEditor`.

### Steps

1. Click **Open** (or the welcome page's “Open PDF File”) and choose a PDF.
2. **Edit text**: click text on the page to select → double-click it (or press `Enter` / click **Edit Text** on the right) → modify and click **Apply** or press `Ctrl+Enter`.
3. **Delete text**: select it and press `Delete`, or clear the text in the edit dialog.
4. **Add text**: click **＋ Add Text** in the toolbar, drag a text box on the page, type the content and confirm.
5. The first time a scanned page is opened, OCR runs automatically; blue dashed boxes show editable regions once ready.
6. **Ask the AI Assistant**: open **AI Assistant** in the top bar, type an instruction such as “change Party A on page 1 to …” and press Enter. Preview the result on the canvas and undo if needed; the file is written only when you ask to save or click **Save As…**. Use the **Model** dropdown to change models at any time.
7. Click **Save As…** in the top-right corner and enter a new filename. The original PDF is never overwritten.
8. Click **EN / 中文** in the top bar to switch the interface language instantly.

### Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+O` | Open PDF |
| `Ctrl+S` | Save as new PDF |
| `Ctrl+Z` / `Ctrl+Y`, `Ctrl+Shift+Z` | Undo / redo |
| `Enter` | Edit selected text (`Ctrl+Enter` applies in the edit dialog) |
| `Delete` | Delete selected text (undoable) |
| `Esc` | Cancel Add Text / clear selection |
| `Ctrl+T` | Toggle Add Text tool |
| `Ctrl+R` | Run OCR on current page |
| `Ctrl+0` | Fit width |
| `Ctrl+=` / `Ctrl+-` / `Ctrl+wheel` | Zoom in / out / zoom |

## AI Assistant Details

### Example prompts
- `Change Party A on page 1 from "Star River Technology Co., Ltd." to "Beijing Xinghe Digital Technology Co., Ltd."`
- `Change the red amount line on page 1 to RMB eighty thousand yuan only` (works on scanned pages too; pages without OCR are OCR'd automatically first)
- `Add a line at the end of the document: For internal use only`
- `Change the selected text to new content`
- `Undo the last change` / `Save as edited.pdf`

Click an example in the chat empty state to fill the input, then edit and send. `Enter` sends, `Shift+Enter` inserts a newline; click **Stop** to interrupt generation. The header supports **New chat**, history switching, and **Model / Variant** selection. History sessions are stored by local OpenCode; reopening the app restores the last session.

### Behavior guarantees
- **All edits use the existing editor capabilities**: digital PDFs reuse embedded/system fonts, color, size and baseline; scanned pages use OCR text blocks, background repair and visual font matching; added text is vector text. Tool calls reuse the same `DocumentSession`, `EditOp` and undo stack, so the canvas updates live and `Ctrl+Z` / `Ctrl+Y` work like manual edits.
- **No auto-save**: tool descriptions and workspace rules instruct the model to save only when explicitly asked. `save_pdf` defaults to creating `<original>_edited.pdf` beside the original and refuses to overwrite the original; when the target exists it requires explicit `overwrite=true`.
- **Page navigation on edits**: when the assistant edits or adds text, the canvas jumps to the corresponding page and selects the edited block; the right panel and thumbnails stay in sync.
- **On-demand OCR on scanned pages**: before viewing or editing text on an unrecognized scanned page, the assistant triggers page OCR and waits for completion (the UI shows recognition progress).
- **Permissions**: the dedicated workspace auto-allows only this app's `pdf_editor_live_*` tools (which modify in-memory undoable document state). Other OpenCode tool permissions follow your own configuration; if extra authorization is needed, the chat panel shows an Allow once / Always allow / Reject card.

### Tools exposed to the model
- `get_document_info` — read current page count and page states
- `list_blocks` — list selectable text blocks on a page
- `search_text` — search across pages
- `ocr_page` — run OCR on demand for a scanned page
- `edit_text` — replace a text block in place
- `add_text` — add a vector text box
- `delete_text` — delete a text block
- `undo` / `redo` — navigate the editor undo stack
- `save_pdf` — save to a new PDF (never overwrites the original)

### Connection and portability
The app starts its own loopback-only MCP server on `127.0.0.1` (default port `38917`, fallback ports if occupied) and writes a dedicated workspace config under `%LOCALAPPDATA%\PDFTextEditor\opencode-workspace`:
- `opencode.json` registers the remote MCP server `pdf_editor_live` with a random bearer token and auto-allows only `pdf_editor_live_*` tools.
- `AGENTS.md` explains the workspace rules.

OpenCode 2.x is discovered via `opencode service status` / `opencode service start`; authentication uses the local service password from `service.json`. The app verifies `/api/info` reports a 2.x version and communicates over HTTP API + SSE event stream. Model list comes from `GET /api/model?directory=...`; switching uses `POST /api/session/{id}/model`.

### Privacy notes
- Manual editing and OCR are fully offline.
- When you click Send, only the current table/code or document context needed by the assistant and your prompt are sent through local OpenCode to your configured model provider. The latter may be a cloud service and may incur usage costs.
- The model list and session model selection are stored locally (`state.json`); no credentials are stored by this app. Do not send sensitive PDF content to a cloud model without permission.

## Font Matching

### Digital PDFs
1. If the original embedded font can fully represent all characters in the new text, reuse it.
2. Otherwise try a system font with the same name and style.
3. Fall back to the closest available font, forcing a CJK-capable font for Chinese characters.

### Scanned pages
- Visual font matching crops and straightens glyphs from the original image, renders candidates from candidate fonts, and scores similarity plus width ratio.
- Font size and baseline are derived from ink height ratios and stored as the first-line baseline of the edit operation.
- Matching runs automatically when editing; you can switch fonts manually in the edit dialog.

## Known Limitations
- Overwriting original files is intentionally blocked; use **Save As…**.
- Replacing digital PDF text keeps the original start position and does not support changing alignment.
- PDFs with unusual fonts or complex shaping (e.g. RTL/Indic scripts) may fall back to a substitute font.
- Visual font matching on scanned pages is an estimate; always check the preview and adjust if needed.
- AI Assistant requires a separately installed and configured OpenCode 2.x; the bundled exe does not include Node/OpenCode.

## Development & Testing

Requirements: Windows 10/11, Python 3.10+, common Windows fonts (SimSun, SimHei, Microsoft YaHei, KaiTi, FangSong, etc.).

```powershell
# Install dependencies
pip install -r requirements.txt

# Run from source
python main.py
python main.py samples\mixed.pdf

# Generate test sample PDFs if the samples folder is empty
python tests\make_samples.py

# Core tests (no GUI)
python tests\test_core.py

# Headless UI interaction flow tests
python tests\test_ui_flow.py

# Offline AI tool tests: MCP protocol, auth, tools, on-demand OCR, save protection, panel layout
python tests\test_ai_tools.py

# Offline AI chat panel tests: states, examples, rendering, tool cards, permission cards, stop
python tests\test_ai_chat_ui.py

# Model selection and English/Chinese UI switching tests
python tests\test_i18n_models.py

# Packaged exe smoke tests (launch, digital/scan OCR, AI connection inside exe)
python tests\test_exe.py

# Rebuild icon and package single-file exe
python tools\build.py
```

### Project Structure
```
main.py                 Entry point
pdf_editor/
  document.py           Document session, edit ops and undo stack
  fonts.py              Font matching, subsetting
  digital.py            Digital PDF text extraction/rewrite
  scan.py               Offline OCR engine
  layout.py             Text layout and fitting
  models.py             Data models
  i18n.py / i18n_en.py / i18n_app.py   English/Chinese localization
  ui/                   Main window, dialogs, welcome page, theme
  ai/
    opencode_client.py  OpenCode 2.x HTTP/SSE client (models, sessions, prompts)
    chat_worker.py      Background chat worker
    chat_panel.py       AI chat panel UI
    mcp_server.py       Built-in loopback MCP server
    pdf_tools.py        Tools exposed to the model
    workspace.py        Portable workspace/state helpers
assets/                 Icons
tests/                  Test suite
samples/                Generated test PDFs (not committed; generated by tests/make_samples.py)
tools/                  Icon builder and PyInstaller build script
PDFTextEditor.spec      PyInstaller configuration
```

## Third-Party Components & License
- PySide6 (Qt for Python) — LGPLv3
- PyMuPDF — AGPLv3 / commercial license
- RapidOCR / ONNX Runtime — Apache-2.0 / MIT
- OpenCV, NumPy, Pillow — Apache-2.0 / BSD / HPND

This project's own source is released under the MIT License (see `LICENSE`). Third-party components remain under their respective licenses.
