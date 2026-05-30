# 课题组分子对接平台运行手册

## 1. 本地安装依赖

```powershell
python -m pip install -r requirements.txt
```

如果当前环境不能联网，需要先在可联网机器下载 wheel 包，再离线安装。

如果 Windows 用户目录没有写入权限，可以把依赖安装到项目内：

```powershell
python -m pip install -r requirements.txt --target .vendor
```

## 2. 启动开发服务

```powershell
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

如果依赖安装在 `.vendor`，先设置：

```powershell
$env:PYTHONPATH='.vendor'
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

浏览器访问：

```text
http://127.0.0.1:8000
```

首次启动会自动创建默认管理员：

```text
username: admin
password: admin123
```

上线前必须通过管理员界面创建新管理员，并停止使用默认密码。

## 3. 关键目录

- `data/platform.sqlite3`：SQLite 数据库。
- `web_jobs/<user_id>/<job_id>/`：每个用户、每个任务独立文件目录。
- `web/`：前端静态文件。

## 4. PyRx/Vina 路径

默认使用：

```text
D:\PyRx\python.exe
D:\PyRx\vina.exe
D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_receptor4.py
D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_ligand4.py
```

如需改路径，设置环境变量：

```powershell
$env:PYRX_ROOT='D:\PyRx'
$env:VINA_EXE='D:\PyRx\vina.exe'
$env:PYRX_PYTHON='D:\PyRx\python.exe'
$env:PREPARE_RECEPTOR='D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_receptor4.py'
$env:PREPARE_LIGAND='D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_ligand4.py'
```

## 5. 云服务器部署建议

第一阶段推荐单台 Linux 云服务器：

1. 安装 Python 3.11+、Vina、Open Babel、AutoDockTools 或等价准备工具。
2. 安装依赖：`python -m pip install -r requirements.txt`。
3. 使用 `uvicorn app:app --host 127.0.0.1 --port 8000` 运行应用。
4. 用 `nginx` 反向代理到 `127.0.0.1:8000`。
5. 用 `systemd` 设置开机自启。
6. 定期备份：
   - `data/platform.sqlite3`
   - `web_jobs/`

## 6. 当前限制

- SDF ligand 目前会提示需要 Open Babel 转换，建议第一版上传 `.mol2` 或 `.pdbqt`。
- 后台队列是单进程内存队列，适合课题组低并发试用；服务重启会丢失正在排队但未执行的任务。
- 文件清理机制尚未自动化，需后续增加定期清理旧任务。
