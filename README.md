# Hal's Docking Platform

课题组内部使用的蛋白预处理与 AutoDock Vina 分子对接自动化平台。

## 功能

- 用户登录，管理员创建课题组成员账号
- 每个用户只能看到自己的任务和文件
- 上传 PDB 后自动分析：
  - 水分子数量
  - 原配体
  - 原配体中心坐标
  - 杂离子和缓冲液/溶剂
  - 推荐清洗建议
- 生成 `xxx.receptor.clean.pdb`
- 支持推荐 box 和 PyRx maximize box
- 支持一次上传多个 ligand
- 后台调用 AutoDock Vina
- 输出每个 ligand 的：
  - `ligand名 best binding.csv`
  - `ligand名 best binding.pdb`

## 本地运行

安装依赖：

```powershell
python -m pip install -r requirements.txt
```

如果 Windows 用户目录没有权限，可以安装到项目内：

```powershell
python -m pip install -r requirements.txt --target .vendor
$env:PYTHONPATH=".vendor"
```

启动：

```powershell
python -m uvicorn app:app --host 127.0.0.1 --port 8012
```

访问：

```text
http://127.0.0.1:8012
```

默认账号：

```text
username: admin
password: admin123
```

上线前必须修改默认密码。

## PyRx/Vina 默认路径

程序默认读取：

```text
D:\PyRx\python.exe
D:\PyRx\vina.exe
D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_receptor4.py
D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_ligand4.py
```

如路径不同，可用环境变量覆盖，详见 `RUNBOOK.md`。

## 不上传到仓库的内容

- `.vendor/`
- `.venv/`
- `node_modules/`
- `data/`
- `web_jobs/`
- `docking_results*/`
- 日志和临时 session 文件

这些属于依赖、数据库、运行结果或临时文件，不应提交到 GitHub。
