<p align="center">
  <img src="assets/icon.png" width="96" alt="CioData logo"/>
</p>

<h1 align="center">CioData · AI 辅助数据筛选器</h1>

<p align="center">
  <b>用自然语言问数据，一条 SQL 都不用写。</b>
</p>

<p align="center">
  中文 · <a href="README.md">English</a> &nbsp;|&nbsp; 纯本地运行 &nbsp;|&nbsp; 零安装便携版 &nbsp;|&nbsp; MIT 开源
</p>

<p align="center">
  <img src="assets/screenshot.png" width="880" alt="CioData 主界面：数据源面板、SQL 编辑器、结果表格、SQL 槽位与 AI 对话"/>
</p>

---

CioData 是一个**本地运行**的桌面小工具（Python + CustomTkinter + Tkinter）：把 Excel / CSV / Databricks 的数据加载进来，用大白话向 AI 提问，它生成 SQL、本地执行、分页展示，并支持一键导出 CSV；另有一个**数据展示页**，把图表 / 透视表 / 数值卡拖到 16:9 大画布上随手拼看板。全程只读，**绝不改动你的原始数据**。

---

## 🚀 快速启动

### 方式一：便携版（推荐，免装 Python）

1. 到 GitHub **Releases** 下载 `CioData_portable_win64.zip`
2. 解压到任意位置（**不要在压缩包预览里双击**）
3. 双击 `启动 CioData.bat`（或 `portable_launcher.py`）
4. 首次自动体检，约几秒后桌面窗口打开 ✅

> 便携版已内置 Python 3.12.10 运行时 + Databricks 连接器，U 盘可携带，没装 Python 的电脑也能跑。

### 方式二：源码运行（开发者）

```bash
git clone <your-fork-or-this-repo>
cd CioData
python launcher.py             # 自动创建 .venv、装依赖（多镜像回退）后启动
# 或直接双击 run.bat（Windows）
python selfcheck.py            # 核心逻辑自检（230 项）
```

`launcher.py` 使用**本机 Python**（推荐 3.12；3.9–3.12 均可，`customtkinter` 在 3.12 上最稳），自动创建本地 `.venv`、按 `requirements.txt` 安装依赖（清华/阿里/官方镜像自动回退），然后启动应用。

需要连 Databricks：双击 **`install_databricks.bat`** 一键装连接器（源码版）。

---

## 🧩 功能一览

| 模块 | 说明 |
|------|------|
| 📁 数据源 | 本地 Excel(.xlsx/.xls)/CSV；Databricks SQL 连接（便携版内置，源码版一键装） |
| 📝 SQL 编辑器 | 行号 + 关键字高亮，Ctrl+Enter 运行，SQLite 方言 |
| 📋 结果表格 | 分页 / 点表头排序 / 双击单元格复制 / 一键导 CSV（UTF-8 BOM） |
| 📊 **数据展示页** | 一键切到 16:9 大画布：拖拽摆放图表 / 透视表 / 数值卡，网格吸附、自由缩放，布局随窗口自适应并自动记忆 |
| 🤖 AI 对话 | 自然语言 → SQL，一键「采用并执行」或「仅采用」 |
| 🧩 **SQL 语句 DIY 存储** | **右侧默认 10 个槽位（可增减 1–50）**：名称显示 + 编辑弹窗（自定义名称/语句）+ 采用（一键置入编辑器） |
| 🧠 AI 后端 | OpenAI 兼容 API / Ollama 本地模型 / Dify，三种互不污染 |
| 🧩 语义层 | YAML 定义业务口径，LLM 只输出意图 JSON，SQL 由代码确定性编译；失败自动兜底并标注 |
| 👁️ 显示字段 | 勾选控制展示列，只影响视图不动数据 |
| 🔄 **关闭后恢复上次会话** | 重开接着上次的进度：数据源、SQL（编辑器文本 + 上次执行的语句）、字段勾选、页码、每页行数、AI 对话 |
| 📜 运行日志 | 每次提问按 Step 线性折叠记录从 YAML 到 SQL 的全过程；仅内存，关闭即清空 |
| 🛠️ YAML 编辑器 | 包内单文件 HTML，浏览器离线打开，表单式维护业务口径 |
| 🌙 主题 / 🌐 语言 | 浅色/暗色一键切换；中文/English 界面切换（状态不丢） |

### 新增：SQL 语句 DIY 存储（v3.4）

右侧上半区默认 10 个槽位，把常用 SQL 存起来随时取用。面板右上角的 `−` / `+` 按钮可随时增减数量（1–50）；减少数量只是隐藏槽位，已存的 SQL 不会删除，加回来还在。

- **名称**：仅展示，在编辑弹窗里改；超过 22 个字符自动以 `…` 省略，保证「编辑 / 采用」按钮始终可见可点
- **编辑**：弹窗自定义名称 + SQL 语句，点「保存」入库
- **采用**：一键把存储的 SQL 送入 SQL 编辑器，供你随后手动执行（空槽自动禁用）

数据持久化在 `settings.json` 的 `sql_snippets` / `sql_snippet_slots`，关掉软件再开仍在。

### 新增：数据展示页（v3.5）

主页面顶栏左侧的 `📊 数据展示页` / `← 数据处理页` 是同一个按钮，点一下就在两页之间来回切。原主页正式命名为**数据处理页**，负责「取数」；新页面负责「看数」。

**切页不丢状态**：两页都常驻内存，切换只是把要显示的那层提到前面，不销毁也不重建。所以从展示页切回来，SQL 文本、执行结果、字段勾选、页码、AI 对话全都在原位；连当前停在哪一页都会记住，下次打开直接回到那一页。

**大画布**：总比例锁定 16:9，等比缩放并居中，窗口拉大拉小画布跟着变、比例永远不变形。画布被等分成 **40 × 22 = 880 个格子**（在 500–1000 的量级里取了中段，既能摆得精细又不至于卡）。顶栏的 `显示切分线` 勾选框控制虚线的显隐，取消勾选就是一整块干净白板。

**三类组件**，都在顶栏一键插入：

| 组件 | 交互 |
|------|------|
| `＋ 图表` | 选类型后弹出类 Excel 数据透视图的配置框：Axis / Legend / Value（每列可各选聚合方式）/ Filters / 排序 / Top N |
| `＋ 表格` | 类 Excel 数据透视表的配置框：行字段（可多选）/ 列字段 / 多度量多聚合 / Filters / 是否显示总计 |
| `＋ 数值` | 绝对数值或百分比（中间显示 `÷`，左右各自独立配置）；聚合支持求和 / 平均 / 最大 / 最小 / 计数，并可加筛选条件 |

三个配置框里可选的列，全部是**数据处理页此刻正在显示的列**（SQL 结果 ∩ 左侧字段勾选），实时同步——在数据页取消勾选一列，展示页的选项里立刻消失，已建的组件会给出「列不存在」提示而不是崩掉。

**拖动与缩放**：按住组件顶部标题栏任意处拖动，按住右下角 `◢` 手柄缩放，落点自动**吸附到格子**，永远不会出现半格的错位。组件的「格子坐标」是唯一真相，渲染时再乘以当前缩放比例，所以窗口缩放后位置大小依然对齐。双击标题重新打开配置框，点 `✕` 删除。

**数值卡的筛选语义**：条件比较符（等于 / 大于 / 大于等于 / 小于 / 小于等于 / 不等于）**先筛行、再做聚合**，不是只数行数。例如「销售额 > 200 的求和」是先把销售额大于 200 的行筛出来，再对这些行的销售额求和。选「计数」时还可以切换成文字匹配：完全对应字段 / 包含字段 / 不包括字段。百分比模式下分母为 0 会明确报错，不会画出一个假的 100%。

**图表能力**（沿用原「一键出图」的全部能力，并搬进画布）：

- **四种图**：柱状 / 折线 / 饼图 / 散点
- **多度量多聚合**：同一张图可以放多个 Value，每个 Value 各选各的聚合方式
- **排序 / Top N / 筛选**：按值升序或降序，只取前 N 项，可叠加维度筛选
- **图例分组**：Legend 选一列后自动拆成多系列
- **不会画出坏图**：散点图需要数值轴，选到文本列会明确报错；饼图只取第一个系列，并在提示里说明

**布局持久化**：所有组件的位置、尺寸、配置（纯 JSON，不含任何界面对象）存在 `settings.json` 的 `dashboard_layout`，关掉再开原样恢复。语言切换或主题切换重建界面时也会先快照再还原。

**数据处理页的出图入口已下线**：结果表格上方的 `📊 出图` 按钮及其整条回调链路已移除，出图统一在展示页做。

---

### 新增：关闭后恢复上次会话

关掉软件再打开，进度还在。启动时自动重新读取上次的数据源、回放上次成功执行的 SQL，并还原 SQL 编辑器文本、字段勾选、页码、每页行数，以及 AI 对话记录。

- **不序列化数据本身**：快照只存「数据源引用（路径 / sheet / 行数上限）」+ 视图状态，只有几 KB，不会把 10 万行数据复制一份存起来，源文件在磁盘上更新后重开拿到的就是新版本。
- **两条 SQL 分别记**：编辑器里的文本（哪怕改了没运行）和上次真正跑出结果表的那条 SQL 分开保存、分别还原。
- **失效时友好降级**：文件被移动/删除，SQL 与配置原样保留并给一句提示；文件变空会明确告知；Databricks **不会自动重连**（启动时不碰 token、不发起网络请求）。
- **不抢用户操作**：如果你在恢复前手动加载了文件，恢复直接让位；恢复也会给 Ollama 本地模型扫描让出后台任务槽。
- **可关闭**：在 `settings.json` 里设 `"restore_session": false`。关闭时快照照常写入，重新打开开关立刻生效。

数据持久化在 `settings.json` 的 `session` / `restore_session`。快照里含**本地文件路径、SQL 文本、AI 对话文本**，全部只留在本机、绝不上传。只有正常关闭窗口才会写入；崩溃或强杀不会破坏上一次的快照。

### 新增：语义层（YAML + LLM + JSON Schema）

右侧 AI 面板顶部新增「🧩 语义层」按钮。加载一份 YAML 后，业务口径由配置文件说了算：

- **LLM 不再直接写 SQL**：它只做意图识别，输出 JSON（`metric` / `filters` / `time_range` / `group_by`）；SQL 100% 由代码按 YAML 确定性拼出。
- **口径不外泄**：给模型的只有「指标名 + 同义词 + 说明 + 可选值」；`condition`、真实列名、时间 SQL 片段永远不进提示词。
- **防静默错配**：用户问的值不在枚举白名单里时，模型必须填 `__OUT_OF_LIST__`，校验层直接判失败走兜底，绝不拿近似值顶替。
- **值映射（前缀 / 分组）**：维度可加 `value_map`，把「逻辑值」映射到 SQL 片段，如 `Wave1: wave LIKE 'Wave1%'`——用户说 Wave1 就能匹配 Wave1.1 / Wave1x。映射表不进提示词，LLM 不能自己写通配符。
- **气泡口径回显**：编译出的 SQL 上方显示「命中：metric=… · 波次=… · 时间=…」，一眼核对系统理解是否正确。
- **失败自动兜底**：未加载 YAML / 两次校验不过 / 编译失败 → 走 Text-to-SQL，气泡标注「Text-to-SQL 兜底模式」。
- **路径自动记忆**：加载过的 YAML 路径写进 `settings.json`，下次启动自动重载。

随包附 `semantic_layer.example.yaml` 骨架，只有占位示例，不塞编造的业务数据。原「🧠 提示词」配置区（模板 / 自定义规则 / 高级 system prompt）已删除，业务口径请写进 YAML 的 `condition`。

### 新增：运行日志（Run Log）

AI 面板顶部可切「对话 / 日志」。每次提问生成一条 Run，按 Step 线性折叠记录：语义层快照 → 组装 Prompt → LLM 意图识别 → JSON 校验 → SQL 编译 → 只读校验；兜底时记录触发原因与兜底提示词。点卡片标题展开看完整输入 / 输出，长文本默认收起但不截断。

日志**只存内存**，关掉程序即清空，不写 `settings.json`、不落文件，也不会记录 API Key / Token。

### 新增：GUI 版 YAML 编辑器

包根目录的 `YAML编辑器.html` 双击用浏览器打开即可（Chrome / Edge 推荐），完全离线、不依赖 Python。表单式维护基本信息 / 指标 / 维度 / 时间预设，同义词和枚举值用逗号分隔输入，底部实时预览 YAML 并即时校验。支持「打开」现有文件继续编辑、「保存」写回原文件（浏览器不支持时下载后手动覆盖）。不懂 YAML 语法也能维护业务口径。

顶部「最近文件」下拉可在最近打开过的 YAML 之间快速切换（Chrome / Edge 会记住文件授权，再次切换无需重选路径，其他浏览器需重新选一次）；「🌐 EN / 中文」按钮一键切换界面语言，骨架示例也会跟着切换，已填内容不会被覆盖。

---

## 🔒 只读保证

数据加载即深拷贝；SQL 在独立内存 SQLite 库执行；写操作（INSERT/UPDATE/DELETE/DROP…）语法层直接拦截；对 Databricks 的查询强制只读（多层校验 + 连接层 `read_only` 双保险）；代码里没有任何回写原始文件的逻辑。导出的 CSV 永远是新文件。

---

## 📊 示例数据

仓库内置两份可直接打开的演示数据，用于快速体验（均为 500 行 × 13 列销售订单：订单编号 / 订单日期 / 城市 / 渠道 / 商品 / 类目 / 客户等级 / 单价 / 数量 / 折扣 / 成本 / 销售额 / 利润）：

| 文件 | 语言 | 生成脚本 |
|------|------|------|
| [示例销售数据.xlsx](示例销售数据.xlsx) | 中文 | `python generate_sample.py` |
| [sample_sales_data_en.xlsx](sample_sales_data_en.xlsx) | English | `python generate_sample_en.py` |

加载后随便用大白话提问，例如「北京地区利润最高的前 10 个商品」。

---

## 📦 依赖

| 包 | 用途 |
|---|---|
| pandas / numpy | 数据处理 |
| openpyxl | 读 .xlsx |
| requests | LLM API 调用 |
| customtkinter | 桌面 UI |
| Pillow | 图像 / 图标 |
| databricks-sql-connector | Databricks 连接（便携版内置） |
| Ollama / Dify（可选外部服务） | AI 后端 |

---

## 📖 详细说明

- [README.md](README.md) — English README 英文说明
- [使用手册.md](使用手册.md) — 图文使用指南
- [便携版说明.md](便携版说明.md) — 便携版打包与运行
- [CioData_开源声明.md](CioData_开源声明.md) — 开源声明（中文）
- [OPEN_SOURCE_STATEMENT.md](OPEN_SOURCE_STATEMENT.md) — open-source statement (English)
- [LICENSE](LICENSE) — MIT 许可证

---

## 🛠️ 代码结构

```
CioData/
├── main.py              # 入口
├── launcher.py          # 源码版启动器（venv + 依赖自检 + 多镜像安装）
├── config.py            # 配置中心 + 四段固定提示词（意图/兜底，中英各一）
├── settings.py          # settings.json 持久化
├── session.py           # 会话快照校验 / 数据源探测 / 重新读取
├── semantic_layer.py    # YAML 加载 / 意图校验 / 确定性 SQL 编译
├── i18n.py              # 中英文界面字符串（323 键全量配对）
├── data_loader.py       # Excel/CSV/Databricks 加载
├── sql_engine.py        # SQLite 内存引擎 + 只读校验 + 超时保护
├── charting.py          # 图表引擎：列类型画像 / 智能选图 / 生成 Figure
├── dashboard.py         # 展示页纯逻辑：网格吸附 / 数值卡 / 透视表 / 图表系列（不依赖 UI）
├── llm_client.py        # OpenAI 兼容 / Dify 客户端 + Ollama 模型扫描
├── ui/                  # CustomTkinter 界面
│   ├── app.py           # 主窗口编排（双页面切换、语言切换重建、会话恢复、窗口图标）
│   ├── sidebar.py       # 左侧配置区
│   ├── workspace.py     # SQL 编辑器 + 结果表格
│   ├── dashboard_page.py    # 展示页：16:9 画布 + 虚线网格 + 拖拽缩放 + 组件托管
│   ├── dashboard_dialogs.py # 展示页配置框：图表 / 透视表 / 数值 / 多选
│   ├── chat_panel.py    # AI 对话 + 语义层入口 + 对话/日志 Tab
│   ├── run_log_view.py  # 运行日志折叠卡片
│   ├── sql_snippets.py  # SQL 语句 DIY 存储（默认 10 槽位，可增减）
│   ├── sql_editor.py    # 行号 + 高亮编辑器
│   ├── data_table.py    # 分页排序表格
│   └── ...
├── selfcheck.py         # 自检（230 项）
├── generate_sample.py   # 中文示例数据生成
├── generate_sample_en.py# 英文示例数据生成
├── assets/              # 图标（icon.png / icon.ico）
├── run.bat              # 源码版启动器（Windows）
├── run.sh               # 源码版启动器（macOS / Linux）
├── semantic_layer.example.yaml # 语义层骨架（随包发布）
├── YAML编辑器.html      # 离线 GUI 版 YAML 编辑器
└── install_databricks.bat # Databricks 连接器一键安装
```

> 注：便携版启动器 `启动 CioData.bat` / `portable_launcher.py` 依赖内置 `runtime/`（数 GB），**仅随 GitHub Release 附件 `CioData_portable_win64.zip` 分发，不纳入本仓库**。本仓库只含源码，需用本机 Python 3.12 运行（见上方「方式二：源码运行」）。

---

## 📜 开源声明

本项目以 **MIT License** 发布（见 [LICENSE](LICENSE)），**保留 "CioData" 冠名**。

### 许可证
你可以自由使用、复制、修改、合并、分发、再授权，包括商用。唯一要求：在副本中保留原版权声明与许可证文本，并保留 "CioData" 冠名及本声明链接。

### 冠名与商标
允许 fork 与二次分发，但请**保留冠名**：不得以 "CioData" 官方名义发布修改版；修改版请在名称中加以区分（如 "XXX（基于 CioData）"）。

### 开源范围
- **本仓库开源的是源码**（Python 源文件 + 文档 + 资源），可查阅、修改、自行运行。
- **便携版（含内置 Python 运行时的 zip）不作为仓库内容**，仅作为 GitHub Release 的二进制附件发布，方便免装 Python 的用户。
- `settings.json`（含 API Key / Databricks Token / 会话快照）属用户本地数据，**不入库**，已在 `.gitignore` 排除。

### 隐私与安全
- 程序**不内置任何 API Key**，所有密钥由用户自行填写，保存在本地 `settings.json`（明文，仅本机使用）。请勿把填写过密钥的 `settings.json` 分享或提交。
- 会话恢复只在启动时重新读取本地文件，**不会**自动重连 Databricks、也不会把快照内容发给任何 AI 服务；快照含本地文件路径、SQL 文本与 AI 对话文本，均只留在本机。
- AI 请求只发送：你选中的列结构（字段名 + 类型 + 示例值）与你的问题文本；**不会上传数据内容本身**——是否接受取决于你所选 AI 服务自身的隐私政策。
- 对 Databricks 的查询强制只读（多层校验 + 连接层 `read_only`），不会改动你的数据仓库。
- 无任何遥测。

### 免责声明
本程序按"现状"提供，不附带任何明示或默示的担保。作者不对因使用本程序产生的任何直接或间接损失负责。使用前请自行评估并在测试环境验证 AI 生成的 SQL。

### 参与贡献
欢迎 Issue 与 Pull Request。提交前请：
1. 保持中英双语文案同步（`i18n.py` 中 zh/en 键一一对应，当前 226 组）；
2. 新增可见文案必须走 `i18n.t()`，不允许硬编码；
3. 遵循现有代码风格（类型提示、中文注释均可）。

---

## 🙏 第三方依赖致谢

CioData 站在巨人的肩膀上，感谢以下开源项目（各依赖以其自身许可证为准）：

| 依赖 | 用途 | 许可证 |
|---|---|---|
| Python | 运行时 | PSF License |
| pandas / numpy | 数据处理 | BSD |
| openpyxl | Excel 读写 | MIT |
| CustomTkinter | 现代化 Tk 界面 | MIT |
| Pillow | 图像 / 图标 | HPND |
| requests | HTTP 客户端 | Apache-2.0 |
| databricks-sql-connector | Databricks 连接 | Apache-2.0 |
| Ollama / Dify（可选外部服务） | AI 后端 | 各自官方许可 |

以上项目均未随本仓库再分发其源码；便携版中包含的副本，其版权归各自作者所有，相应许可证文本已随附。
