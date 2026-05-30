const state = { user: null, jobs: [], currentJob: null, boxes: null, timer: null };
const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: options.body instanceof FormData ? {} : { "Content-Type": "application/json" },
    ...options,
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) throw new Error(data.detail || data.error || "请求失败");
  return data;
}

function showView(id) {
  document.querySelectorAll(".panel").forEach((el) => el.classList.toggle("active", el.id === id));
  document.querySelectorAll(".nav").forEach((el) => el.classList.toggle("active", el.dataset.view === id));
  if (state.timer && id !== "detailView") clearInterval(state.timer);
}

function row(k, v) { return `<tr><th>${k}</th><td>${v ?? ""}</td></tr>`; }
function fmtBox(b) { return b ? `center (${b.center_x}, ${b.center_y}, ${b.center_z}), size (${b.size_x}, ${b.size_y}, ${b.size_z})` : "-"; }
function statusText(s) { return ({ analyzed: "已分析", cleaned: "已清洗", queued: "等待中", running: "运行中", success: "成功", failed: "失败" })[s] || s; }
function selectedBoxMode() { return document.querySelector("input[name=boxMode]:checked")?.value || "recommended"; }
function fillBox(box) { [["centerX","center_x"],["centerY","center_y"],["centerZ","center_z"],["sizeX","size_x"],["sizeY","size_y"],["sizeZ","size_z"]].forEach(([id,key]) => $(id).value = box[key]); }
function applyBox() { if (state.boxes) fillBox(state.boxes[selectedBoxMode()] || state.boxes.recommended); }

function renderShell() {
  $("loginView").classList.add("hidden");
  $("appView").classList.remove("hidden");
  $("currentUser").textContent = state.user.username;
  $("currentRole").textContent = state.user.role;
  $("adminNav").classList.toggle("hidden", state.user.role !== "admin");
}

async function loadMe() {
  try {
    const data = await api("/api/auth/me");
    state.user = data.user;
    renderShell();
    await loadJobs();
  } catch {
    $("loginView").classList.remove("hidden");
    $("appView").classList.add("hidden");
  }
}

async function loadJobs() {
  const data = await api("/api/jobs");
  state.jobs = data.jobs;
  $("jobsTable").innerHTML = data.jobs.map((job) => `
    <tr><td>${job.title}</td><td><span class="status ${job.status}">${statusText(job.status)}</span></td><td>${job.stage}</td><td>${new Date(job.created_at).toLocaleString()}</td><td><button class="small" data-job="${job.id}">查看</button></td></tr>
  `).join("") || `<tr><td colspan="5">暂无任务</td></tr>`;
  document.querySelectorAll("[data-job]").forEach((btn) => btn.onclick = () => openJob(btn.dataset.job));
}

async function loadUsers() {
  if (state.user?.role !== "admin") return;
  const data = await api("/api/admin/users");
  $("usersTable").innerHTML = data.users.map((u) => `<tr><td>${u.username}</td><td>${u.role}</td><td>${new Date(u.created_at).toLocaleString()}</td></tr>`).join("");
}

function renderResults(job, files) {
  const rows = job.best?.results?.map((item) => `
    <tr><td>${item.ligand}</td><td>${item.best.binding_energy}</td><td>${item.best.rmsd_lb}</td><td>${item.best.rmsd_ub}</td><td><a href="/api/jobs/${job.id}/files/${item.results_csv_file_id}/download">结果表</a> · <a href="/api/jobs/${job.id}/files/${item.best_pose_file_id}/download">最佳配体</a></td></tr>
  `).join("");
  return `${job.error ? `<div class="error">${job.error}</div>` : ""}${job.best?.best_overall ? `<div class="ok">总体最低结合能：${job.best.best_overall.ligand} / ${job.best.best_overall.best.binding_energy} kcal/mol</div>` : ""}${rows ? `<div class="table"><table><thead><tr><th>Ligand</th><th>Best energy</th><th>RMSD lower</th><th>RMSD upper</th><th>下载</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}<h3>任务文件</h3><ul class="files">${files.map((f) => `<li><span>${f.kind}: ${f.original_name}</span><a href="/api/jobs/${job.id}/files/${f.id}/download">下载</a></li>`).join("")}</ul>`;
}

async function openJob(jobId) {
  const data = await api(`/api/jobs/${jobId}`);
  const job = data.job;
  $("detailTitle").textContent = `任务详情：${job.title}`;
  $("detailContent").innerHTML = `<div class="summary"><div>状态<br><b>${statusText(job.status)}</b></div><div>阶段<br><b>${job.stage}</b></div><div>Box<br><b>${job.box_mode || "-"}</b></div></div>${job.analysis ? `<h3>结构分析</h3><div class="table"><table><tbody>${row("水分子数量", job.analysis.water_count)}${row("原配体", job.analysis.primary_ligand ? job.analysis.primary_ligand.name : "无")}${row("推荐 box", fmtBox(job.analysis.boxes.recommended))}${row("PyRx maximize", fmtBox(job.analysis.boxes.maximize))}</tbody></table></div>` : ""}${renderResults(job, data.files)}`;
  showView("detailView");
  if (["queued", "running"].includes(job.status)) { if (state.timer) clearInterval(state.timer); state.timer = setInterval(() => openJob(jobId), 3000); }
}

$("loginForm").onsubmit = async (event) => { event.preventDefault(); try { const data = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ username: $("loginUsername").value, password: $("loginPassword").value }) }); state.user = data.user; renderShell(); await loadJobs(); } catch (e) { alert(e.message); } };
$("logoutButton").onclick = async () => { await api("/api/auth/logout", { method: "POST", body: "{}" }); location.reload(); };
$("refreshJobs").onclick = loadJobs;
$("backToJobs").onclick = async () => { showView("jobsView"); await loadJobs(); };
document.querySelectorAll(".nav").forEach((btn) => btn.onclick = async () => { showView(btn.dataset.view); if (btn.dataset.view === "jobsView") await loadJobs(); if (btn.dataset.view === "adminView") await loadUsers(); });
document.querySelectorAll("input[name=boxMode]").forEach((input) => input.onchange = applyBox);

$("proteinForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    const data = await api("/api/jobs/protein", { method: "POST", body: new FormData(event.target) });
    state.currentJob = data.job; state.boxes = data.job.analysis.boxes; fillBox(state.boxes.recommended);
    const a = data.job.analysis; const lig = a.primary_ligand;
    $("analysisTable").innerHTML = [row("总原子数", a.atom_count), row("水分子数量", a.water_count), row("原配体", lig ? `${lig.name} / center ${lig.center.x}, ${lig.center.y}, ${lig.center.z}` : "无"), row("推荐 box", fmtBox(a.boxes.recommended)), row("PyRx maximize", fmtBox(a.boxes.maximize))].join("");
    $("suggestions").innerHTML = a.suggestions.map((s) => `<li>${s}</li>`).join("");
    $("analysisBlock").classList.remove("hidden");
    await loadJobs();
  } catch (e) { alert(e.message); }
};

$("cleanButton").onclick = async () => {
  if (!state.currentJob) return;
  try {
    const data = await api(`/api/jobs/${state.currentJob.id}/clean`, { method: "POST", body: JSON.stringify({ remove_waters: $("removeWaters").checked, remove_ligands: $("removeLigands").checked, remove_buffers: $("removeBuffers").checked, remove_ions: $("removeIons").checked, keep_metals: $("keepMetals").checked }) });
    state.currentJob = data.job; $("dockForm").classList.remove("hidden"); await loadJobs();
  } catch (e) { alert(e.message); }
};

$("dockForm").onsubmit = async (event) => {
  event.preventDefault();
  if (!state.currentJob) return;
  const form = new FormData();
  form.append("box_mode", selectedBoxMode());
  [["center_x","centerX"],["center_y","centerY"],["center_z","centerZ"],["size_x","sizeX"],["size_y","sizeY"],["size_z","sizeZ"]].forEach(([k,id]) => form.append(k, $(id).value));
  [...$("ligandFiles").files].forEach((file) => form.append("ligands", file));
  try { const data = await api(`/api/jobs/${state.currentJob.id}/dock`, { method: "POST", body: form }); await openJob(data.job.id); } catch (e) { alert(e.message); }
};

$("createUserForm").onsubmit = async (event) => {
  event.preventDefault();
  try { await api("/api/admin/users", { method: "POST", body: JSON.stringify({ username: $("newUsername").value, password: $("newPassword").value, role: $("newRole").value }) }); event.target.reset(); await loadUsers(); } catch (e) { alert(e.message); }
};

loadMe();
