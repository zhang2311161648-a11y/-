# 项目说明

本项目是一个“蛋白质预处理 + 网络药理学分子对接自动化网站”的原型。目标流程是：

1. 上传蛋白质 PDB 文件。
2. 后端分析结构，识别水分子、原配体、杂离子、缓冲液/溶剂分子。
3. 生成清洗后的受体文件，命名为 `xxx.receptor.clean.pdb`。
4. 进入对接页面，上传 clean receptor 和一个或多个 ligand 文件。
5. 选择 docking box 模式。
6. 输出每个 ligand 的最低结合能、结果表和最佳结合构象文件。

## 当前主要文件

- `app.py`
  - Python 标准库实现的本地 HTTP 后端。
  - 不依赖 FastAPI。
  - 提供页面静态文件服务和三个 API：
    - `POST /api/analyze`
    - `POST /api/clean`
    - `POST /api/dock`

- `web/index.html`
  - 网站主页面。
  - 包含蛋白上传、预处理结果、clean receptor 下载、对接上传、box 设置、结果表展示。

- `web/app.js`
  - 前端交互逻辑。
  - 负责上传文件、调用 API、渲染分析结果、切换 box 模式、展示多 ligand 对接结果。

- `web/styles.css`
  - 页面样式。
  - 已加入蛋白结构图和分子对接示意图。

- `web_jobs/`
  - 网站运行时生成的任务目录。
  - 每次上传会生成一个 job id 子目录。
  - clean receptor、对接结果表、最佳配体文件保存在这里。

- `receptors/`
  - 示例受体文件目录。
  - 已知示例包括 `4EJN.pdb`、`1M17.pdb` 等。

- `ligands/`
  - 示例 ligand 文件目录。
  - 已知示例包括 `MOL000483.mol2`、`MOL010396.mol2` 等。

- `run_vina_*.ps1`
  - 早期 PowerShell 对接脚本。
  - 展示了当前机器上 PyRx/Vina 相关路径的使用方式。

## 当前后端能力

### 蛋白分析

`app.py` 中的 `analyze_pdb(path)` 会解析 PDB 中的 `ATOM` 和 `HETATM` 行。

当前识别逻辑：

- 水分子：`HOH`, `WAT`, `H2O`, `DOD`
- 常见离子：`NA`, `MG`, `ZN`, `CA`, `CL`, `FE` 等
- 常见缓冲液/溶剂：`SO4`, `PO4`, `EDO`, `GOL`, `DMS`, `PEG` 等
- 原配体候选：非水、非简单离子、非常见缓冲液的小分子 HETATM group

原配体候选按原子数排序，默认取原子数最多的作为 primary ligand。

### Clean receptor 生成

`clean_pdb(source, target, options)` 根据前端勾选项删除：

- 水分子
- 原配体
- 缓冲液/溶剂
- 杂离子

默认保留金属离子，除非用户选择删除杂离子且不保留金属。

生成文件命名规则：

```text
xxx.receptor.clean.pdb
```

### Docking box

当前提供两个 box 模式：

1. 推荐 box
   - 如果检测到原配体，则使用原配体中心坐标作为中心。
   - box size = 原配体 xyz extent + 10 A padding，最小 20 A。

2. PyRx maximize
   - 根据整个受体 `ATOM` 坐标范围计算。
   - center = 受体 ATOM 坐标 min/max 的中点。
   - size = 受体 ATOM 坐标范围，最小 22 A。

用 `4EJN.pdb` 测试时：

```text
recommended:
center = 35.389, 43.721, 18.443
size   = 21.069, 20.949, 24.958

maximize:
center = 32.971, 45.016, 15.712
size   = 47.839, 58.641, 61.742
```

### 多 ligand 对接

第二页 ligand 上传框已经支持多文件上传。

每个 ligand 会独立生成：

```text
ligand文件名 best binding.csv
ligand文件名 best binding.pdb
```

例如：

```text
MOL000483 best binding.csv
MOL000483 best binding.pdb
```

当前 `/api/dock` 仍是原型模拟结果，不是真实 Vina 对接。它会为每个 ligand 生成 9 个 rank，并返回最低 binding energy。

## 运行方式

默认运行：

```powershell
python app.py
```

默认地址：

```text
http://127.0.0.1:8000
```

如果 8000 端口被旧进程占用，可以指定端口：

```powershell
$env:PORT='8001'
python app.py
```

## 验证命令

Python 语法检查：

```powershell
python -m py_compile app.py
```

前端 JS 语法检查：

```powershell
node --check web\app.js
```

快速验证 box 和输出文件名：

```powershell
python -c "import app, os, tempfile, json; a=app.analyze_pdb('receptors/4EJN.pdb'); print(json.dumps({'recommended':a['boxes']['recommended'],'maximize':a['boxes']['maximize']}, ensure_ascii=False)); d=tempfile.mkdtemp(dir='web_jobs'); rows=app.simulated_docking('MOL000483.mol2', a['boxes']['recommended']); csv,pdb=app.write_docking_outputs(d, 'MOL000483.mol2', rows, a['boxes']['recommended']); print(os.path.basename(csv)); print(os.path.basename(pdb));"
```

## 已知运行状态和限制

- 当前 8000 端口上可能存在旧版 `app.py` 服务进程。
- 如果浏览器刷新后仍显示旧行为，需要先关闭旧 Python 服务，再启动新版 `app.py`。
- 当前 `/api/dock` 是模拟对接结果，用于验证网站流程和文件输出命名。
- 真实分子对接尚未接入 `vina.exe`。
- 当前没有异步任务队列；长时间真实 docking 接入后，应改为 job queue 或后台任务模式。
- 当前没有用户系统，也没有任务清理机制；`web_jobs/` 会持续积累任务输出。

## 已知 PyRx/Vina 信息

早期脚本显示 PyRx/Vina 相关路径可能是：

```text
D:\PyRx\python.exe
D:\PyRx\vina.exe
D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_receptor4.py
D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_ligand4.py
```

已有脚本：

- `run_vina_1M17_AQ4.ps1`
- `run_vina_4EJN_0R4.ps1`
- `run_vina_4EJN_maximize.ps1`

这些脚本可以作为把 `/api/dock` 从模拟结果替换成真实 Vina 对接的参考。

## 后续真实 Vina 接入建议

真实接入点在 `app.py` 的 `handle_dock()`。

建议实现步骤：

1. 保存上传的 clean receptor 和多个 ligand。
2. 调用 `prepare_receptor4.py` 生成 receptor `.pdbqt`。
3. 对每个 ligand：
   - 如果是 `.mol2` 或 `.sdf`，先转换/准备成 `.pdbqt`。
   - 调用 `prepare_ligand4.py`。
   - 调用 `vina.exe`，使用前端传入的 box 参数。
   - 解析 Vina log 的 rank 结果。
   - 将最佳 pose 转换或保存为 `ligand文件名 best binding.pdb`。
   - 将结果保存为 `ligand文件名 best binding.csv`。
4. 返回每个 ligand 的最低结合能和下载链接。

真实对接时间可能较长，因此正式版本应避免让 HTTP 请求一直阻塞。
