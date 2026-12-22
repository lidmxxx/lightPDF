# 轻压 PDF

轻压 PDF 是一个本地优先的 PDF 压缩工具，提供浏览器界面，以及可打包为 Windows `.exe` 和 macOS `.app` 的桌面版本。它以可预期的目标体积压缩文档，并在下载前验证输出文件的大小和页数。

## 特性

- 三档压缩：清晰、均衡、极致；
- 根据原文件大小实时估算各档结果，不用手动填写固定上限；
- “清晰”档压缩成功后不超过 20 MB，“极致”档不超过 1.95 MB，适配常见的 20 MB 和 2 MB 上传限制；
- 使用 PDFium 按阅读器的最终合成效果渲染，正确处理透明图层、蒙版、阴影和混合模式；
- 通常只需一次逐页渲染和编码，并按页分配字节预算，减少反复重建整份 PDF 的耗时；
- 压缩后重新打开文件，核对页数和最终体积，通过校验后才允许下载；
- 文件只在本机回环地址处理，不上传到第三方服务；
- 支持浏览器模式和无终端窗口的桌面模式。

## 压缩档位

| 档位 | 目标比例 | 29 MB 文件的估算结果 | 适用场景 |
| --- | ---: | ---: | --- |
| 清晰 | 原文件约 36%，且不超过 20 MB | 约 10.4 MB | 演示、阅读、限 20 MB 的上传平台 |
| 均衡 | 原文件约 18% | 约 5.2 MB | 邮件、日常分享 |
| 极致 | 原文件约 7%，且不超过 1.95 MB | 不超过 1.95 MB | 有 2 MB 限制的上传平台 |

例如，64 MB 的 PDF 按 36% 估算为 23.04 MB，“清晰”档会自动将目标限制在 20 MB（20,000,000 字节）。程序仍以 180 DPI 开始渲染，优先调整 JPEG 质量，必要时才降低分辨率。只有体积和页数都通过校验，才能下载或保存。

目标体积是压缩预算，不会为了接近目标而向文件填充无用数据，因此实际结果可能更小。很小的原文件会直接保留原始内容，不做无意义的重编码。

## 下载桌面版

仓库只保存源代码、文档和 GitHub Actions 配置，不保存 PDF 样例、用户文件、可执行程序或构建缓存。

维护者可以在 GitHub 的 **Actions → Build desktop apps → Run workflow** 中手动触发构建，也可以推送形如 `v2.0.0` 的标签。构建结束后，在对应任务的 **Artifacts** 中下载：

- `LightPDF-macOS`：包含 `轻压 PDF.app` 的 ZIP 包；
- `LightPDF-Windows`：单文件 `LightPDF.exe`。

当前自动构建产物未进行商业代码签名。macOS 首次打开时可能需要右键选择“打开”；Windows 也可能显示 SmartScreen 提示。面向公众正式分发时，建议配置 Apple Developer ID 签名与公证，以及 Windows 代码签名证书。

## 从源码运行

需要 Python 3.10 或更高版本。

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Windows PowerShell：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

程序默认打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。若不希望自动打开浏览器：

```bash
python app.py --no-browser
```

停止服务请在启动它的终端按 `Ctrl+C`。

## 使用方法

1. 拖入或选择一个 PDF 文件；
2. 选择“清晰 / 均衡 / 极致”档位；
3. 点击“开始压缩”并等待校验完成；
4. 浏览器版点击下载，桌面版通过系统“另存为”窗口保存结果。

单个文件最大支持 1 GB。运行时文件保存在本机临时目录；浏览器模式下，已完成或失败的任务会在过期后清理，正常停止程序时也会清理任务文件。桌面版关闭窗口后会清理本次会话的全部临时文件。

## 本地构建

桌面构建依赖在 `requirements-desktop.txt` 中。PyInstaller 需要在目标操作系统上构建，不能在 macOS 上直接生成 Windows 程序，反之亦然。

macOS：

```bash
./scripts/build_macos.sh
```

输出为 `dist/轻压 PDF.app` 和 `dist/LightPDF-macOS.zip`。

Windows PowerShell：

```powershell
.\scripts\build_windows.ps1
```

输出为 `dist\LightPDF.exe`。Windows 桌面版使用系统 WebView2；精简系统若未安装该组件，需要先安装 Microsoft Edge WebView2 Runtime。

应用图标由 `packaging/generate_icons.py` 在构建时生成，因此二进制图标文件不进入仓库。

## 测试与仓库审计

```bash
python -m unittest discover -s tests -v
python scripts/check_repository.py
```

测试覆盖目标体积、页数校验、透明图层合成、小文件无损复制和桌面保存流程。仓库审计脚本会检查 Git 已跟踪文件，若发现 PDF、安装包、压缩包、构建目录、缓存或异常大文件则失败。GitHub Actions 会在测试和桌面构建前执行同一检查。

## 项目结构

```text
.
├── app.py                         # 本地 HTTP 服务与任务管理
├── desktop.py                     # pywebview 桌面入口
├── pdf_compressor.py              # 压缩、体积预算与输出校验
├── static/                        # 单页界面
├── tests/                         # 自动化测试
├── packaging/                     # 图标生成器与 PyInstaller 配置
├── scripts/                       # 本地构建和仓库审计脚本
└── .github/workflows/             # CI 与跨平台构建
```

## 工作原理与限制

为了兼顾速度、视觉一致性和严格的输出体积，程序会使用 PDFium 将每页按阅读器最终显示效果渲染，再以受预算约束的图像写回 PDF。该方式可以避免透明图层被错误替换成白块，但也意味着：

- 压缩后的文字通常不能复制、搜索或被屏幕阅读器识别；
- 表单、链接、附件、批注、书签等交互结构不会保留；
- 原有数字签名会失效；
- 受密码保护的 PDF 需要先解除密码；
- 极致档会明显降低分辨率，不适合归档或印刷。

请保留原始 PDF。对法律文件、无障碍文档、印刷稿或必须保留数字签名的文件，不建议使用栅格化压缩。

## 隐私与安全

默认服务只监听 `127.0.0.1`，浏览器中的“上传”仅发生在本机浏览器和本机进程之间。不要在不受信任的网络中将 `--host` 改为公共地址。若发现安全问题，请避免在公开 Issue 中附带真实 PDF 或敏感信息。

## 参与贡献

欢迎提交 Issue 和 Pull Request。提交前请：

1. 不要加入任何真实或测试 PDF；
2. 不要提交 `build/`、`dist/`、虚拟环境或桌面安装包；
3. 运行测试与 `scripts/check_repository.py`；
4. 保持界面简洁，并为行为变化补充测试。

## 开源协议

本项目使用 [MIT License](LICENSE)。
