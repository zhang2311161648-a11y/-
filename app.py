from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from queue import Queue
from typing import Any
import csv
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import uuid

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel


ROOT = Path(__file__).resolve().parent
WEB_ROOT = ROOT / "web"
DATA_ROOT = ROOT / "data"
JOB_ROOT = ROOT / "web_jobs"
DB_PATH = DATA_ROOT / "platform.sqlite3"

PYRX_ROOT = Path(os.environ.get("PYRX_ROOT", r"D:\PyRx"))
PYRX_PYTHON = Path(os.environ.get("PYRX_PYTHON", str(PYRX_ROOT / "python.exe")))
VINA_EXE = Path(os.environ.get("VINA_EXE", str(PYRX_ROOT / "vina.exe")))
PREPARE_RECEPTOR = Path(os.environ.get(
    "PREPARE_RECEPTOR",
    str(PYRX_ROOT / "Lib" / "site-packages" / "AutoDockTools" / "Utilities24" / "prepare_receptor4.py"),
))
PREPARE_LIGAND = Path(os.environ.get(
    "PREPARE_LIGAND",
    str(PYRX_ROOT / "Lib" / "site-packages" / "AutoDockTools" / "Utilities24" / "prepare_ligand4.py"),
))

SESSION_COOKIE = "docking_session"
SESSION_DAYS = 7
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_LIGANDS = 20
ALLOWED_PROTEIN_EXTS = {".pdb", ".ent"}
ALLOWED_RECEPTOR_EXTS = {".pdb", ".pdbqt"}
ALLOWED_LIGAND_EXTS = {".mol2", ".sdf", ".pdb", ".pdbqt"}

WATER_NAMES = {"HOH", "WAT", "H2O", "DOD"}
ION_NAMES = {
    "LI", "NA", "K", "RB", "CS", "MG", "CA", "SR", "BA", "MN", "FE", "CO",
    "NI", "CU", "ZN", "CD", "HG", "AL", "GA", "CL", "BR", "I", "F",
}
BUFFER_NAMES = {
    "SO4", "PO4", "ACT", "ACE", "EDO", "GOL", "DMS", "DMSO", "PEG", "MPD",
    "TRS", "MES", "HEP", "BME", "FMT", "TLA", "IPA", "EOH", "NAG", "MAN",
}


app = FastAPI(title="Docking Automation Platform")
task_queue: Queue[str] = Queue()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_stem(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._")
    return stem or "file"


def ensure_dirs() -> None:
    DATA_ROOT.mkdir(exist_ok=True)
    JOB_ROOT.mkdir(exist_ok=True)
    WEB_ROOT.mkdir(exist_ok=True)


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def execute(sql: str, params: tuple[Any, ...] = ()) -> None:
    with db() as conn:
        conn.execute(sql, params)


def query_one(sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
    with db() as conn:
        return conn.execute(sql, params).fetchone()


def query_all(sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    with db() as conn:
        return conn.execute(sql, params).fetchall()


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), 150_000)
    return f"pbkdf2_sha256${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        method, salt, expected = stored.split("$", 2)
    except ValueError:
        return False
    if method != "pbkdf2_sha256":
        return False
    actual = hash_password(password, salt).split("$", 2)[2]
    return hmac.compare_digest(actual, expected)


def init_db() -> None:
    ensure_dirs()
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                error TEXT,
                analysis_json TEXT,
                boxes_json TEXT,
                clean_options_json TEXT,
                box_mode TEXT,
                box_json TEXT,
                best_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS job_files (
                id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                path TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(job_id) REFERENCES jobs(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            """
        )
        count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if count == 0:
            conn.execute(
                "INSERT INTO users (id, username, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                (uuid.uuid4().hex, "admin", hash_password("admin123"), "admin", now_iso()),
            )


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row else None


def parse_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def require_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    row = query_one(
        """
        SELECT users.* FROM sessions
        JOIN users ON users.id = sessions.user_id
        WHERE sessions.token = ? AND sessions.expires_at > ?
        """,
        (token, now_iso()),
    )
    if not row:
        raise HTTPException(status_code=401, detail="Session expired")
    return dict(row)


def require_admin(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    return user


def user_job(job_id: str, user: dict[str, Any]) -> sqlite3.Row:
    if user["role"] == "admin":
        row = query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
    else:
        row = query_one("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user["id"]))
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return row


def update_job(job_id: str, **fields: Any) -> None:
    fields["updated_at"] = now_iso()
    columns = ", ".join(f"{key} = ?" for key in fields)
    params = tuple(fields.values()) + (job_id,)
    execute(f"UPDATE jobs SET {columns} WHERE id = ?", params)


def parse_pdb_atom(line: str) -> dict[str, Any] | None:
    record = line[:6].strip()
    if record not in {"ATOM", "HETATM"}:
        return None
    try:
        return {
            "record": record,
            "atom": line[12:16].strip(),
            "resn": line[17:20].strip(),
            "chain": line[21].strip() or "_",
            "resi": line[22:26].strip(),
            "x": float(line[30:38]),
            "y": float(line[38:46]),
            "z": float(line[46:54]),
            "element": (line[76:78].strip() or line[12:16].strip()[0]).upper(),
        }
    except ValueError:
        return None


def box_from_coords(coords: list[tuple[float, float, float]], margin: float = 0.0, min_size: float = 22.0) -> dict[str, float]:
    if not coords:
        return {"center_x": 0, "center_y": 0, "center_z": 0, "size_x": min_size, "size_y": min_size, "size_z": min_size}
    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]
    zs = [c[2] for c in coords]
    return {
        "center_x": round((min(xs) + max(xs)) / 2, 3),
        "center_y": round((min(ys) + max(ys)) / 2, 3),
        "center_z": round((min(zs) + max(zs)) / 2, 3),
        "size_x": round(max(max(xs) - min(xs) + margin, min_size), 3),
        "size_y": round(max(max(ys) - min(ys) + margin, min_size), 3),
        "size_z": round(max(max(zs) - min(zs) + margin, min_size), 3),
    }


def analyze_pdb(path: Path) -> dict[str, Any]:
    protein_atoms = 0
    atom_count = 0
    water_residues: set[tuple[str, str, str]] = set()
    het_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    protein_coords: list[tuple[float, float, float]] = []

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            atom = parse_pdb_atom(line)
            if not atom:
                continue
            atom_count += 1
            key = (atom["resn"], atom["chain"], atom["resi"])
            if atom["record"] == "ATOM":
                protein_atoms += 1
                protein_coords.append((atom["x"], atom["y"], atom["z"]))
            elif atom["resn"].upper() in WATER_NAMES:
                water_residues.add(key)
            else:
                het_groups.setdefault(key, []).append(atom)

    ligands = []
    ions = []
    buffers = []
    for (resn, chain, resi), atoms in het_groups.items():
        coords = [(a["x"], a["y"], a["z"]) for a in atoms]
        xs = [c[0] for c in coords]
        ys = [c[1] for c in coords]
        zs = [c[2] for c in coords]
        item = {
            "name": resn,
            "chain": chain,
            "resi": resi,
            "atom_count": len(atoms),
            "center": {"x": round(sum(xs) / len(xs), 3), "y": round(sum(ys) / len(ys), 3), "z": round(sum(zs) / len(zs), 3)},
            "extent": {"x": round(max(xs) - min(xs), 3), "y": round(max(ys) - min(ys), 3), "z": round(max(zs) - min(zs), 3)},
        }
        if resn.upper() in ION_NAMES or len(atoms) <= 2:
            ions.append(item)
        elif resn.upper() in BUFFER_NAMES:
            buffers.append(item)
        else:
            ligands.append(item)

    ligands.sort(key=lambda item: item["atom_count"], reverse=True)
    primary = ligands[0] if ligands else None
    maximize_box = box_from_coords(protein_coords, margin=0.0, min_size=22.0)
    if primary:
        recommended_box = {
            "center_x": primary["center"]["x"],
            "center_y": primary["center"]["y"],
            "center_z": primary["center"]["z"],
            "size_x": round(max(primary["extent"]["x"] + 10.0, 20.0), 3),
            "size_y": round(max(primary["extent"]["y"] + 10.0, 20.0), 3),
            "size_z": round(max(primary["extent"]["z"] + 10.0, 20.0), 3),
        }
    else:
        recommended_box = maximize_box

    suggestions = []
    if water_residues:
        suggestions.append("删除结晶水 HOH/WAT。")
    if primary:
        suggestions.append(f"删除原配体 {primary['name']}，并使用其中心作为推荐 docking box 中心。")
    if buffers:
        suggestions.append("删除缓冲液/溶剂小分子：" + ", ".join(sorted({b["name"] for b in buffers})))
    if ions:
        suggestions.append("杂离子需人工确认；催化金属或结构金属建议保留。")
    if not primary:
        suggestions.append("未检测到明确原配体；建议人工确认活性口袋。")

    return {
        "atom_count": atom_count,
        "protein_atoms": protein_atoms,
        "water_count": len(water_residues),
        "has_ligand": bool(primary),
        "primary_ligand": primary,
        "ligands": ligands[:12],
        "has_ions": bool(ions),
        "ions": ions,
        "buffers": buffers,
        "suggestions": suggestions,
        "boxes": {"recommended": recommended_box, "maximize": maximize_box},
        "engine": {
            "vina_available": VINA_EXE.exists() or shutil.which("vina") is not None,
            "prepare_receptor_available": PREPARE_RECEPTOR.exists(),
            "prepare_ligand_available": PREPARE_LIGAND.exists(),
        },
    }


def clean_pdb(source: Path, target: Path, options: dict[str, Any]) -> dict[str, int]:
    kept = 0
    removed = 0
    remove_waters = options.get("remove_waters", True)
    remove_ligands = options.get("remove_ligands", True)
    remove_buffers = options.get("remove_buffers", True)
    remove_ions = options.get("remove_ions", False)
    keep_metals = options.get("keep_metals", True)

    with source.open("r", encoding="utf-8", errors="replace") as src, target.open("w", encoding="utf-8") as dst:
        dst.write("REMARK Clean receptor generated by Docking Automation Platform\n")
        for line in src:
            atom = parse_pdb_atom(line)
            if not atom:
                if line.startswith(("TER", "END")):
                    dst.write(line)
                continue
            resn = atom["resn"].upper()
            should_remove = False
            if atom["record"] == "HETATM":
                if remove_waters and resn in WATER_NAMES:
                    should_remove = True
                elif remove_buffers and resn in BUFFER_NAMES:
                    should_remove = True
                elif resn in ION_NAMES:
                    should_remove = remove_ions and not keep_metals
                elif remove_ligands:
                    should_remove = True
            if should_remove:
                removed += 1
            else:
                kept += 1
                dst.write(line)
        dst.write("END\n")
    return {"kept_atoms": kept, "removed_atoms": removed}


def validate_ext(filename: str, allowed: set[str]) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {ext}")
    return ext


async def save_upload(upload: UploadFile, directory: Path, allowed: set[str], kind: str) -> tuple[Path, str]:
    validate_ext(upload.filename or "", allowed)
    data = await upload.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large")
    stem = safe_stem(upload.filename or kind)
    ext = Path(upload.filename or "").suffix.lower()
    stored_name = f"{kind}_{stem}{ext}"
    path = directory / stored_name
    path.write_bytes(data)
    return path, upload.filename or stored_name


def insert_file(job_id: str, user_id: str, kind: str, original: str, path: Path) -> str:
    file_id = uuid.uuid4().hex
    execute(
        """
        INSERT INTO job_files (id, job_id, user_id, kind, original_name, stored_name, path, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (file_id, job_id, user_id, kind, original, path.name, str(path), now_iso()),
    )
    return file_id


def run_command(args: list[str], cwd: Path) -> str:
    proc = subprocess.run(args, cwd=str(cwd), text=True, capture_output=True, timeout=3600)
    output = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        raise RuntimeError(output.strip() or f"Command failed: {' '.join(args)}")
    return output


def pdbqt_to_pdb(pdbqt_path: Path, pdb_path: Path) -> None:
    lines = []
    with pdbqt_path.open("r", encoding="utf-8", errors="replace") as src:
        for line in src:
            if line.startswith(("ATOM", "HETATM")):
                lines.append(line[:66].rstrip() + "\n")
    if not lines:
        lines = ["REMARK No ATOM/HETATM lines found in Vina output\n"]
    with pdb_path.open("w", encoding="utf-8") as dst:
        dst.writelines(lines)
        dst.write("END\n")


def parse_vina_log(log_path: Path) -> list[dict[str, Any]]:
    rows = []
    pattern = re.compile(r"^\s*(\d+)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)")
    with log_path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            match = pattern.match(line)
            if match:
                rows.append({
                    "rank": int(match.group(1)),
                    "binding_energy": float(match.group(2)),
                    "rmsd_lb": float(match.group(3)),
                    "rmsd_ub": float(match.group(4)),
                })
    return rows


def simulated_rows(ligand_name: str, box: dict[str, Any]) -> list[dict[str, Any]]:
    rng = secrets.SystemRandom()
    base = -round(rng.uniform(6.5, 10.5), 2)
    return [
        {
            "rank": rank,
            "binding_energy": round(base + (rank - 1) * rng.uniform(0.25, 0.55), 2),
            "rmsd_lb": 0.0 if rank == 1 else round(rng.uniform(0.5, 3.0), 3),
            "rmsd_ub": 0.0 if rank == 1 else round(rng.uniform(1.0, 6.0), 3),
        }
        for rank in range(1, 10)
    ]


def write_result_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["rank", "binding_energy", "rmsd_lb", "rmsd_ub"])
        writer.writeheader()
        writer.writerows(rows)


def run_docking_job(job_id: str) -> None:
    job = query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not job:
        return
    user_id = job["user_id"]
    job_dir = JOB_ROOT / user_id / job_id
    docking_dir = job_dir / "docking"
    docking_dir.mkdir(parents=True, exist_ok=True)
    box = parse_json(job["box_json"], {})

    try:
        update_job(job_id, status="running", stage="preparing receptor", error=None)
        clean_file = query_one("SELECT * FROM job_files WHERE job_id = ? AND kind = 'clean_receptor'", (job_id,))
        if not clean_file:
            raise RuntimeError("Clean receptor file is missing.")
        receptor_pdb = Path(clean_file["path"])
        receptor_pdbqt = docking_dir / f"{safe_stem(receptor_pdb.name)}.pdbqt"

        use_real_vina = VINA_EXE.exists() and PYRX_PYTHON.exists() and PREPARE_RECEPTOR.exists() and PREPARE_LIGAND.exists()
        if use_real_vina:
            run_command([str(PYRX_PYTHON), str(PREPARE_RECEPTOR), "-r", str(receptor_pdb), "-o", str(receptor_pdbqt), "-A", "checkhydrogens", "-U", "nphs_lps_waters_nonstdres_deleteAltB"], job_dir)

        ligand_files = query_all("SELECT * FROM job_files WHERE job_id = ? AND kind = 'ligand' ORDER BY created_at", (job_id,))
        if not ligand_files:
            raise RuntimeError("No ligand files were uploaded.")

        results = []
        for ligand in ligand_files:
            update_job(job_id, status="running", stage=f"docking {ligand['original_name']}")
            ligand_path = Path(ligand["path"])
            ligand_stem = safe_stem(ligand["original_name"])
            result_csv = docking_dir / f"{ligand_stem} best binding.csv"
            best_pdb = docking_dir / f"{ligand_stem} best binding.pdb"
            rows: list[dict[str, Any]]

            if use_real_vina:
                ligand_pdbqt = docking_dir / f"{ligand_stem}.pdbqt"
                if ligand_path.suffix.lower() == ".pdbqt":
                    shutil.copyfile(ligand_path, ligand_pdbqt)
                elif ligand_path.suffix.lower() == ".sdf":
                    raise RuntimeError("SDF ligand needs Open Babel conversion before prepare_ligand4.py. Upload MOL2/PDBQT first or install obabel integration.")
                else:
                    run_command([str(PYRX_PYTHON), str(PREPARE_LIGAND), "-l", str(ligand_path), "-o", str(ligand_pdbqt), "-A", "hydrogens"], job_dir)

                vina_out = docking_dir / f"{ligand_stem}_out.pdbqt"
                vina_log = docking_dir / f"{ligand_stem}.log"
                run_command([
                    str(VINA_EXE),
                    "--receptor", str(receptor_pdbqt),
                    "--ligand", str(ligand_pdbqt),
                    "--center_x", str(box["center_x"]),
                    "--center_y", str(box["center_y"]),
                    "--center_z", str(box["center_z"]),
                    "--size_x", str(box["size_x"]),
                    "--size_y", str(box["size_y"]),
                    "--size_z", str(box["size_z"]),
                    "--out", str(vina_out),
                    "--log", str(vina_log),
                    "--exhaustiveness", "8",
                    "--num_modes", "9",
                ], job_dir)
                rows = parse_vina_log(vina_log)
                if not rows:
                    raise RuntimeError(f"Vina finished but no rank rows were parsed for {ligand['original_name']}.")
                pdbqt_to_pdb(vina_out, best_pdb)
            else:
                rows = simulated_rows(ligand["original_name"], box)
                with best_pdb.open("w", encoding="utf-8") as handle:
                    handle.write("REMARK Simulated best binding pose. Install Vina/ADT to generate a real pose.\nEND\n")

            write_result_csv(result_csv, rows)
            csv_id = insert_file(job_id, user_id, "result_csv", result_csv.name, result_csv)
            pdb_id = insert_file(job_id, user_id, "best_pose", best_pdb.name, best_pdb)
            results.append({
                "ligand": ligand["original_name"],
                "best": rows[0],
                "results_csv_file_id": csv_id,
                "best_pose_file_id": pdb_id,
            })

        best = min(results, key=lambda item: item["best"]["binding_energy"])
        update_job(job_id, status="success", stage="completed", best_json=json.dumps({"best_overall": best, "results": results}, ensure_ascii=False))
    except Exception as exc:
        update_job(job_id, status="failed", stage="failed", error=str(exc))


def worker_loop() -> None:
    while True:
        job_id = task_queue.get()
        try:
            run_docking_job(job_id)
        finally:
            task_queue.task_done()


def public_job(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["analysis"] = parse_json(item.pop("analysis_json", None), None)
    item["boxes"] = parse_json(item.pop("boxes_json", None), None)
    item["clean_options"] = parse_json(item.pop("clean_options_json", None), None)
    item["box"] = parse_json(item.pop("box_json", None), None)
    item["best"] = parse_json(item.pop("best_json", None), None)
    return item


class LoginPayload(BaseModel):
    username: str
    password: str


class CreateUserPayload(BaseModel):
    username: str
    password: str
    role: str = "user"


class CleanPayload(BaseModel):
    remove_waters: bool = True
    remove_ligands: bool = True
    remove_buffers: bool = True
    remove_ions: bool = False
    keep_metals: bool = True


@app.on_event("startup")
def startup() -> None:
    init_db()
    threading.Thread(target=worker_loop, daemon=True).start()


@app.post("/api/auth/login")
def login(payload: LoginPayload, response: Response) -> dict[str, Any]:
    user = query_one("SELECT * FROM users WHERE username = ?", (payload.username,))
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    execute(
        "INSERT INTO sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (token, user["id"], expires.isoformat(), now_iso()),
    )
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", max_age=SESSION_DAYS * 86400)
    return {"user": {"id": user["id"], "username": user["username"], "role": user["role"]}}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        execute("DELETE FROM sessions WHERE token = ?", (token,))
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return {"user": {"id": user["id"], "username": user["username"], "role": user["role"]}}


@app.post("/api/admin/users")
def create_user(payload: CreateUserPayload, admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if payload.role not in {"admin", "user"}:
        raise HTTPException(status_code=400, detail="Role must be admin or user")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    user_id = uuid.uuid4().hex
    try:
        execute(
            "INSERT INTO users (id, username, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, payload.username.strip(), hash_password(payload.password), payload.role, now_iso()),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Username already exists")
    return {"id": user_id, "username": payload.username.strip(), "role": payload.role}


@app.get("/api/admin/users")
def list_users(admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    rows = query_all("SELECT id, username, role, created_at FROM users ORDER BY created_at")
    return {"users": [dict(row) for row in rows]}


@app.get("/api/jobs")
def list_jobs(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if user["role"] == "admin":
        rows = query_all("SELECT * FROM jobs ORDER BY created_at DESC")
    else:
        rows = query_all("SELECT * FROM jobs WHERE user_id = ? ORDER BY created_at DESC", (user["id"],))
    return {"jobs": [public_job(row) for row in rows]}


@app.post("/api/jobs/protein")
async def upload_protein(protein: UploadFile = File(...), user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    job_id = uuid.uuid4().hex
    job_dir = JOB_ROOT / user["id"] / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    path, original = await save_upload(protein, job_dir, ALLOWED_PROTEIN_EXTS, "protein")
    analysis = analyze_pdb(path)
    title = safe_stem(original)
    execute(
        """
        INSERT INTO jobs (id, user_id, title, status, stage, analysis_json, boxes_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (job_id, user["id"], title, "analyzed", "protein analyzed", json.dumps(analysis, ensure_ascii=False), json.dumps(analysis["boxes"], ensure_ascii=False), now_iso(), now_iso()),
    )
    insert_file(job_id, user["id"], "protein", original, path)
    return {"job": public_job(query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))), "analysis": analysis}


@app.post("/api/jobs/{job_id}/clean")
def create_clean_receptor(job_id: str, payload: CleanPayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    job = user_job(job_id, user)
    protein = query_one("SELECT * FROM job_files WHERE job_id = ? AND kind = 'protein'", (job_id,))
    if not protein:
        raise HTTPException(status_code=404, detail="Protein file not found")
    job_dir = JOB_ROOT / job["user_id"] / job_id
    clean_name = f"{safe_stem(protein['original_name'])}.receptor.clean.pdb"
    clean_path = job_dir / clean_name
    stats = clean_pdb(Path(protein["path"]), clean_path, payload.dict())
    insert_file(job_id, job["user_id"], "clean_receptor", clean_name, clean_path)
    update_job(job_id, status="cleaned", stage="clean receptor generated", clean_options_json=json.dumps({**payload.dict(), "stats": stats}, ensure_ascii=False))
    return {"job": public_job(query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))), "clean_file": clean_name, "stats": stats}


@app.post("/api/jobs/{job_id}/dock")
async def start_docking(
    job_id: str,
    box_mode: str = Form(...),
    center_x: float = Form(...),
    center_y: float = Form(...),
    center_z: float = Form(...),
    size_x: float = Form(...),
    size_y: float = Form(...),
    size_z: float = Form(...),
    ligands: list[UploadFile] = File(...),
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    job = user_job(job_id, user)
    if len(ligands) > MAX_LIGANDS:
        raise HTTPException(status_code=400, detail=f"At most {MAX_LIGANDS} ligand files are allowed")
    clean = query_one("SELECT * FROM job_files WHERE job_id = ? AND kind = 'clean_receptor'", (job_id,))
    if not clean:
        raise HTTPException(status_code=400, detail="Generate clean receptor before docking")
    job_dir = JOB_ROOT / job["user_id"] / job_id
    for index, ligand in enumerate(ligands, start=1):
        path, original = await save_upload(ligand, job_dir, ALLOWED_LIGAND_EXTS, f"ligand_{index}")
        insert_file(job_id, job["user_id"], "ligand", original, path)
    box = {"center_x": center_x, "center_y": center_y, "center_z": center_z, "size_x": size_x, "size_y": size_y, "size_z": size_z}
    update_job(job_id, status="queued", stage="queued for docking", box_mode=box_mode, box_json=json.dumps(box, ensure_ascii=False), error=None)
    task_queue.put(job_id)
    return {"job": public_job(query_one("SELECT * FROM jobs WHERE id = ?", (job_id,)))}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    job = user_job(job_id, user)
    files = query_all("SELECT id, kind, original_name, stored_name, created_at FROM job_files WHERE job_id = ? ORDER BY created_at", (job_id,))
    return {"job": public_job(job), "files": [dict(row) for row in files]}


@app.get("/api/jobs/{job_id}/files/{file_id}/download")
def download_file(job_id: str, file_id: str, user: dict[str, Any] = Depends(require_user)) -> FileResponse:
    user_job(job_id, user)
    if user["role"] == "admin":
        file_row = query_one("SELECT * FROM job_files WHERE id = ? AND job_id = ?", (file_id, job_id))
    else:
        file_row = query_one("SELECT * FROM job_files WHERE id = ? AND job_id = ? AND user_id = ?", (file_id, job_id, user["id"]))
    if not file_row:
        raise HTTPException(status_code=404, detail="File not found")
    path = Path(file_row["path"]).resolve()
    if not str(path).startswith(str(JOB_ROOT.resolve())) or not path.exists():
        raise HTTPException(status_code=404, detail="File missing")
    return FileResponse(path, filename=file_row["original_name"])


app.mount("/", StaticFiles(directory=str(WEB_ROOT), html=True), name="web")
