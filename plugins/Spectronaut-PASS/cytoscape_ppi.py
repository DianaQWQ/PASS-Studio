"""Built-in Cytoscape 3.10.5 (CyREST) PPI renderer for Report PASS.

Workflow:
1. Auto-locate bundled Cytoscape under ``<plugin>/cytoscape`` (with fallback env/install paths).
2. Lazily launch Cytoscape with its bundled Temurin 17 JDK and manage lifecycle cleanly
   (reuse an already-running CyREST instance without terminating it; close any spawned instance).
3. Keep all connected components in the figure and node/edge tables.
4. Apply Cytoscape native Prefuse Force-Directed layout + non-overlapping circle relaxation.
5. Render uniform-sized circles with gene names centered inside every circle, Degree-mapped
   high-contrast fill colors, and confidence-mapped edge widths/opacity.
6. Export cropped 300 DPI PNG, vector SVG, optional PDF, and editable ``.cys`` session file.
"""

from __future__ import annotations

import csv
import json
import math
import os
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageChops

PLUGIN_ROOT = Path(__file__).resolve().parent
DEFAULT_CYREST_PORT = 1234
DEFAULT_NODE_SIZE = 72.0


def find_cytoscape_home() -> Path | None:
    """Locate bundled or installed Cytoscape directory containing cytoscape.bat."""
    candidates: list[Path] = [PLUGIN_ROOT / "cytoscape"]
    env_home = (os.environ.get("CYTOSCAPE_HOME") or "").strip()
    if env_home:
        candidates.append(Path(env_home))
    candidates.extend([Path(r"D:\Cytoscape"), Path(r"C:\Cytoscape")])
    for root in (Path(r"C:\Program Files"), Path("D:\\")):
        if root.is_dir():
            try:
                for item in sorted(root.glob("Cytoscape*"), reverse=True):
                    if item.is_dir():
                        candidates.append(item)
            except OSError:
                pass
    for c in candidates:
        try:
            if c.is_dir() and (c / "cytoscape.bat").is_file():
                return c.resolve()
        except OSError:
            continue
    return None


def cytoscape_status() -> dict[str, Any]:
    """Return concise status metadata for UI / --check diagnostics."""
    home = find_cytoscape_home()
    if not home:
        return {"available": False, "bundled": False, "home": "", "has_jre": False}
    has_jre = (home / "jre" / "bin" / "java.exe").is_file()
    bundled = home == (PLUGIN_ROOT / "cytoscape").resolve()
    return {
        "available": True,
        "bundled": bundled,
        "home": str(home),
        "has_jre": has_jre,
    }


def filter_main_component(ppi: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of ``ppi`` containing ONLY the largest connected component."""
    nodes = list(ppi.get("nodes") or [])
    edges = list(ppi.get("edges") or [])
    adj: dict[str, list[str]] = {str(n["gene"]): [] for n in nodes}
    for e in edges:
        a, b = str(e["source"]), str(e["target"])
        if a in adj and b in adj and a != b:
            adj[a].append(b)
            adj[b].append(a)

    seen: set[str] = set()
    comps: list[list[str]] = []
    for g in adj:
        if g in seen:
            continue
        stack = [g]
        seen.add(g)
        comp: list[str] = []
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        comps.append(comp)

    comps.sort(key=len, reverse=True)
    main_set = set(comps[0]) if comps else set()
    main_nodes = [n for n in nodes if str(n["gene"]) in main_set]
    main_edges = [
        e for e in edges
        if str(e["source"]) in main_set and str(e["target"]) in main_set and str(e["source"]) != str(e["target"])
    ]
    return {
        **ppi,
        "nodes": main_nodes,
        "edges": main_edges,
        "total_component_count": len(comps),
        "dropped_node_count": len(nodes) - len(main_nodes),
        "dropped_edge_count": len(edges) - len(main_edges),
    }


def _label_font_size(gene: str) -> int:
    n = len(gene)
    if n <= 5:
        return 14
    if n <= 7:
        return 12
    if n <= 9:
        return 10
    if n <= 12:
        return 8
    return 7


def build_cy_json(ppi: dict[str, Any], title: str) -> dict[str, Any]:
    """Convert internal PPI dict to Cytoscape CX/JSON network import payload."""
    default_score = float(ppi.get("score_threshold") or 0.7)
    cy_nodes = []
    for idx, n in enumerate(ppi.get("nodes") or []):
        g = str(n["gene"])
        cy_nodes.append({
            "data": {
                "id": g,
                "name": g,
                "hub_rank": float(idx + 1),
                "string_id": str(n.get("string_id") or ""),
                "degree": float(n.get("degree") or 1),
                "label_font_size": int(_label_font_size(g)),
                "direction": str(n.get("direction") or ""),
                "log2_fc": float(n.get("log2_fc") or 0.0),
                "fc": float(n.get("fc") or 1.0),
                "p_value": float(n.get("p_value") or 1.0),
                "accession": str(n.get("accession") or ""),
                "description": str(n.get("description") or ""),
            }
        })
    for node, source in zip(cy_nodes, ppi.get("nodes") or []):
        if source.get("direction") == "组特异":
            for key in ("log2_fc", "fc", "p_value"):
                node["data"].pop(key, None)
    cy_edges = []
    for idx, e in enumerate(ppi.get("edges") or []):
        cy_edges.append({
            "data": {
                "id": f"e_{idx}",
                "source": str(e["source"]),
                "target": str(e["target"]),
                "interaction": "pp",
                "combined_score": float(e.get("combined_score") or default_score),
                "experimental_score": float(e.get("experimental_score") or 0.0),
                "database_score": float(e.get("database_score") or 0.0),
                "textmining_score": float(e.get("textmining_score") or 0.0),
            }
        })
    return {"data": {"name": title}, "elements": {"nodes": cy_nodes, "edges": cy_edges}}


def make_uniform_incircle_style(
    style_name: str,
    direction: str,
    min_deg: float,
    max_deg: float,
    n_edges: int,
    node_size: float = DEFAULT_NODE_SIZE,
    score_floor: float = 0.70,
    font_size_default: int = 13,
) -> dict[str, Any]:
    """Uniform-sized circles, gene name centered inside every circle, bright high-contrast palette."""
    if direction == "up":
        c_lo, c_mid, c_hi = "#FDE5DF", "#F7A696", "#E66B5B"
        border_col = "#B83A2D"
    elif direction == "down":
        c_lo, c_mid, c_hi = "#E3F0FF", "#9AC4FB", "#5392EE"
        border_col = "#2257A8"
    else:
        c_lo, c_mid, c_hi = "#E8EEF5", "#A7BBD4", "#5B7CA3"
        border_col = "#334155"

    dense = n_edges > 2500
    ew_lo, ew_hi = (0.7, 2.2) if dense else (1.2, 3.2)
    ea_lo, ea_hi = (42, 135) if dense else (105, 215)
    s_lo = max(0.0, min(0.95, float(score_floor)))
    s_hi = 1.00

    mappings: list[dict[str, Any]] = [
        {
            "mappingType": "passthrough",
            "mappingColumn": "name",
            "mappingColumnType": "String",
            "visualProperty": "NODE_LABEL",
        },
        {
            "mappingType": "passthrough",
            "mappingColumn": "label_font_size",
            "mappingColumnType": "Integer",
            "visualProperty": "NODE_LABEL_FONT_SIZE",
        },
        {
            "mappingType": "continuous",
            "mappingColumn": "combined_score",
            "mappingColumnType": "Double",
            "visualProperty": "EDGE_WIDTH",
            "points": [
                {"value": s_lo, "lesser": ew_lo, "equal": ew_lo, "greater": ew_lo},
                {"value": s_hi, "lesser": ew_hi, "equal": ew_hi, "greater": ew_hi},
            ],
        },
        {
            "mappingType": "continuous",
            "mappingColumn": "combined_score",
            "mappingColumnType": "Double",
            "visualProperty": "EDGE_TRANSPARENCY",
            "points": [
                {"value": s_lo, "lesser": ea_lo, "equal": ea_lo, "greater": ea_lo},
                {"value": s_hi, "lesser": ea_hi, "equal": ea_hi, "greater": ea_hi},
            ],
        },
    ]

    if max_deg > min_deg:
        mid_deg = round(min_deg + (max_deg - min_deg) * 0.35, 2)
        mappings.extend([
            {
                "mappingType": "continuous",
                "mappingColumn": "degree",
                "mappingColumnType": "Double",
                "visualProperty": "NODE_FILL_COLOR",
                "points": [
                    {"value": min_deg, "lesser": c_lo, "equal": c_lo, "greater": c_lo},
                    {"value": mid_deg, "lesser": c_mid, "equal": c_mid, "greater": c_mid},
                    {"value": max_deg, "lesser": c_hi, "equal": c_hi, "greater": c_hi},
                ],
            },
            {
                "mappingType": "continuous",
                "mappingColumn": "degree",
                "mappingColumnType": "Double",
                "visualProperty": "NODE_Z_LOCATION",
                "points": [
                    {"value": min_deg, "lesser": 0.0, "equal": 0.0, "greater": 0.0},
                    {"value": max_deg, "lesser": 100.0, "equal": 100.0, "greater": 100.0},
                ],
            },
        ])

    return {
        "title": style_name,
        "defaults": [
            {"visualProperty": "NETWORK_BACKGROUND_PAINT", "value": "#FFFFFF"},
            {"visualProperty": "NODE_SHAPE", "value": "ELLIPSE"},
            {"visualProperty": "NODE_SIZE", "value": float(node_size)},
            {"visualProperty": "NODE_WIDTH", "value": float(node_size)},
            {"visualProperty": "NODE_HEIGHT", "value": float(node_size)},
            {"visualProperty": "NODE_FILL_COLOR", "value": c_mid},
            {"visualProperty": "NODE_BORDER_PAINT", "value": border_col},
            {"visualProperty": "NODE_BORDER_WIDTH", "value": 1.8},
            {"visualProperty": "NODE_BORDER_TRANSPARENCY", "value": 205},
            {"visualProperty": "NODE_TRANSPARENCY", "value": 248},
            {"visualProperty": "NODE_LABEL_COLOR", "value": "#111827"},
            {"visualProperty": "NODE_LABEL_FONT_FACE", "value": f"Arial-BoldMT,plain,{font_size_default}"},
            {"visualProperty": "NODE_LABEL_FONT_SIZE", "value": int(font_size_default)},
            {"visualProperty": "NODE_LABEL_WIDTH", "value": float(node_size - 6)},
            {"visualProperty": "NODE_LABEL_TRANSPARENCY", "value": 255},
            {"visualProperty": "NODE_LABEL_BACKGROUND_TRANSPARENCY", "value": 0},
            {"visualProperty": "NODE_LABEL_POSITION", "value": "C,C,c,0.00,0.00"},
            {"visualProperty": "EDGE_STROKE_UNSELECTED_PAINT", "value": "#94A3B8"},
            {"visualProperty": "EDGE_LINE_TYPE", "value": "SOLID"},
            {"visualProperty": "EDGE_CURVED", "value": False},
        ],
        "mappings": mappings,
    }


def _trim_white_margins(png_path: Path, pad_frac: float = 0.045) -> tuple[int, int]:
    im = Image.open(png_path).convert("RGB")
    bg = Image.new("RGB", im.size, (255, 255, 255))
    diff = ImageChops.difference(im, bg)
    bbox = diff.getbbox()
    if not bbox:
        return im.size
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    pad = max(24, int(round(max(bw, bh) * pad_frac)))
    canvas = Image.new("RGB", (bw + 2 * pad, bh + 2 * pad), (255, 255, 255))
    canvas.paste(im.crop(bbox), (pad, pad))
    canvas.save(png_path, format="PNG", dpi=(300, 300), optimize=True)
    return canvas.size


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    return path


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _ensure_vmoptions(cy_home: Path) -> None:
    vmopt = cy_home / "Cytoscape.vmoptions"
    required = ["-Xms1024M", "-Xmx4096M", "-Xss5M", "-Dsun.java2d.d3d=false", "-Dprism.order=sw"]
    if vmopt.is_file():
        lines = [ln.strip() for ln in vmopt.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        existing_keys = {ln.split("=", 1)[0] for ln in lines}
        changed = False
        for req in required:
            k = req.split("=", 1)[0]
            if k not in existing_keys and req not in lines:
                lines.append(req)
                changed = True
        if changed:
            vmopt.write_text("\n".join(lines) + "\n", encoding="ascii")
    else:
        vmopt.write_text("\n".join(required) + "\n", encoding="ascii")


class CytoscapeSession:
    """Reusable CyREST client that auto-starts bundled Cytoscape once per pipeline run."""

    def __init__(
        self,
        *,
        port: int | None = None,
        startup_timeout: int = 120,
        cancelled: Callable[[], bool] = lambda: False,
        log: Callable[[str], None] = lambda _msg: None,
    ) -> None:
        self._preferred_port = int(port or os.environ.get("CYREST_PORT") or DEFAULT_CYREST_PORT)
        self._port = self._preferred_port
        self._startup_timeout = startup_timeout
        self._cancelled = cancelled
        self._log = log
        self._proc: subprocess.Popen[bytes] | None = None
        self._owned = False
        self._log_file: Path | None = None
        self._ready = False
        self._version = ""
        self._session_cleared = False

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._port}/v1"

    @property
    def version(self) -> str:
        return self._version

    def _probe(self, port: int, timeout: float = 2.0) -> str | None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/version", timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                ver = str(data.get("cytoscapeVersion") or "")
                return ver or None
        except Exception:
            return None

    def req(self, method: str, path: str, body: Any = None, *, timeout: int = 180, raw: bool = False) -> Any:
        url = self.base_url + path
        data = None
        headers: dict[str, str] = {}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            payload = resp.read()
            if raw:
                return payload
            txt = payload.decode("utf-8", errors="replace").strip()
            return json.loads(txt) if txt else {}

    def ensure_ready(self) -> str:
        if self._ready:
            return self._version

        # 1. Reuse already-running CyREST on preferred port (never kill user's instance)
        ver = self._probe(self._preferred_port, timeout=1.5)
        if ver:
            self._port = self._preferred_port
            self._version = ver
            self._owned = False
            self._ready = True
            self._log(f"已连接运行中的 Cytoscape {ver}（CyREST :{self._port}）")
            return ver

        # 2. Launch built-in portable Cytoscape
        cy_home = find_cytoscape_home()
        if not cy_home:
            raise RuntimeError("未找到内置或已安装的 Cytoscape（预期位置：<plugin>/cytoscape）。")
        _ensure_vmoptions(cy_home)

        port = _pick_free_port() if _port_open(self._preferred_port) else self._preferred_port
        self._port = port
        env = os.environ.copy()
        jre_dir = cy_home / "jre"
        if (jre_dir / "bin" / "java.exe").is_file():
            env["JAVA_HOME"] = str(jre_dir)

        self._log(f"正在启动内置 Cytoscape（{cy_home}，CyREST :{port}）…")
        bat = cy_home / "cytoscape.bat"
        fd, log_path_str = tempfile.mkstemp(prefix="spectronaut_cy_", suffix=".log")
        os.close(fd)
        self._log_file = Path(log_path_str)
        log_fp = self._log_file.open("wb")
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            cmd: str | list[str] = ["cmd.exe", "/d", "/c", str(bat), "-R", str(port)]
        else:
            cmd = [str(bat), "-R", str(port)]
        try:
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(cy_home),
                env=env,
                stdin=subprocess.PIPE,
                stdout=log_fp,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        finally:
            log_fp.close()
        self._owned = True

        deadline = time.monotonic() + self._startup_timeout
        while time.monotonic() < deadline:
            if self._cancelled():
                self.close()
                raise InterruptedError("用户取消了 Cytoscape 启动。")
            rc = self._proc.poll()
            if rc is not None:
                tail = ""
                try:
                    tail = self._log_file.read_text(encoding="utf-8", errors="replace")[-800:]
                except OSError:
                    pass
                self.close()
                raise RuntimeError(f"内置 Cytoscape 提前退出（code {rc}）：{tail}")
            ver = self._probe(port, timeout=1.5)
            if ver:
                self._version = ver
                self._ready = True
                self._configure_render_properties()
                self._log(f"内置 Cytoscape {ver} 已就绪（CyREST :{port}）")
                return ver
            time.sleep(0.6)

        self.close()
        raise TimeoutError(f"等待内置 Cytoscape CyREST 启动超时（>{self._startup_timeout}s）。")

    def _configure_render_properties(self) -> None:
        for prop, val in (
            ("render.nodeLabelThreshold", "100000"),
            ("render.coarseDetailThreshold", "100000"),
            ("render.nodeBorderThreshold", "100000"),
            ("viewThreshold", "100000"),
        ):
            try:
                self.req("POST", "/commands/cytoscape/properties%20set", body={"property": prop, "value": val}, timeout=15)
            except Exception:
                pass

    def reset_session(self) -> None:
        self.ensure_ready()
        if not self._owned:
            # Keep user's already-open networks intact if reusing external instance; just configure thresholds
            self._configure_render_properties()
            self._session_cleared = True
            return
        try:
            self.req("DELETE", "/session", timeout=20)
            time.sleep(0.4)
        except Exception:
            pass
        self._configure_render_properties()
        self._session_cleared = True

    def _relax_nonoverlapping_circles(self, suid: int, view_suid: int, node_size: float) -> float:
        rows = self.req("GET", f"/networks/{suid}/tables/defaultnode/rows", timeout=60)
        suid_to_idx: dict[int, int] = {}
        suid_list: list[int] = []
        for r in rows:
            ns = int(r["SUID"])
            suid_to_idx[ns] = len(suid_list)
            suid_list.append(ns)

        n = len(suid_list)
        if n == 0:
            return 100.0
        if n == 1:
            pos = np.zeros((1, 2), dtype=np.float64)
        elif n == 2:
            sep = node_size * 1.95
            pos = np.array([[-sep * 0.5, 0.0], [sep * 0.5, 0.0]], dtype=np.float64)
        else:
            vnodes = self.req("GET", f"/networks/{suid}/views/{view_suid}/nodes", timeout=60)
            pos = np.zeros((n, 2), dtype=np.float64)
            for vn in vnodes:
                idx = suid_to_idx.get(int(vn["SUID"]))
                if idx is None:
                    continue
                for vp in vn.get("view", []):
                    if vp["visualProperty"] == "NODE_X_LOCATION":
                        pos[idx, 0] = float(vp["value"])
                    elif vp["visualProperty"] == "NODE_Y_LOCATION":
                        pos[idx, 1] = float(vp["value"])

            pos -= np.median(pos, axis=0)
            rad = np.linalg.norm(pos, axis=1)
            r95 = float(np.percentile(rad, 95)) or 1.0
            cap = r95 * 1.25
            over = rad > cap
            if np.any(over):
                new_r = cap + (r95 * 0.14) * np.tanh((rad[over] - cap) / max(r95 * 0.35, 1.0))
                pos[over] *= (new_r / rad[over])[:, None]

            min_sep = node_size * (1.28 if n <= 40 else 1.18)
            target_r = min_sep * max(1.05, math.sqrt(n) * (0.95 if n <= 25 else 0.88))
            cur_r = float(np.percentile(np.linalg.norm(pos, axis=1), 95)) or 1.0
            if cur_r < 1e-3:
                angles = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
                pos = np.column_stack([np.cos(angles), np.sin(angles)]) * target_r
            else:
                pos *= target_r / cur_r

            chunk = 200 if n > 250 else n
            for _it in range(140):
                disp = np.zeros_like(pos)
                any_close = False
                for start in range(0, n, chunk):
                    end = min(n, start + chunk)
                    diff = pos[start:end, None, :] - pos[None, :, :]
                    dist = np.linalg.norm(diff, axis=2)
                    dist[np.arange(end - start), np.arange(start, end)] = min_sep + 10.0
                    close = dist < min_sep
                    if np.any(close):
                        any_close = True
                        safe_d = np.where(dist > 1e-4, dist, 1.0)
                        push = np.where(close, 0.38 * (min_sep - dist) / safe_d, 0.0)
                        tiny = close & (dist <= 1e-4)
                        if np.any(tiny):
                            diff = diff.copy()
                            diff[tiny] = np.array([1.0, 0.5])
                        disp[start:end] = np.einsum("ij,ijk->ik", push, diff)
                if not any_close:
                    break
                step = np.linalg.norm(disp, axis=1)
                max_step = min_sep * 0.45
                scale = np.minimum(step, max_step) / np.maximum(step, 1e-9)
                pos += disp * scale[:, None]
            pos -= pos.mean(axis=0)

        payload = [
            {
                "SUID": suid_list[i],
                "view": [
                    {"visualProperty": "NODE_X_LOCATION", "value": float(pos[i, 0])},
                    {"visualProperty": "NODE_Y_LOCATION", "value": float(pos[i, 1])},
                ],
            }
            for i in range(n)
        ]
        self.req("PUT", f"/networks/{suid}/views/{view_suid}/nodes", body=payload, timeout=180)
        return float(max(np.ptp(pos[:, 0]), np.ptp(pos[:, 1]), node_size * 2.0))

    def render_network(
        self,
        ppi: dict[str, Any],
        folder: Path,
        *,
        stem: str,
        direction_mode: str = "both",
        collection_name: str = "SpectronautPASS",
        node_size: float = DEFAULT_NODE_SIZE,
    ) -> dict[str, Any]:
        """Render all connected components of ``ppi`` in Cytoscape and return deliverable paths + stats."""
        nodes = ppi.get("nodes") or []
        edges = ppi.get("edges") or []
        folder.mkdir(parents=True, exist_ok=True)
        nodes_csv = _write_csv(
            folder / f"{stem}_Hub节点表.csv",
            ["gene", "string_id", "degree", "direction", "log2_fc", "fc", "p_value", "accession", "description"],
            nodes,
        )
        edges_csv = _write_csv(
            folder / f"{stem}_互作边表.csv",
            ["source", "target", "combined_score", "experimental_score", "database_score", "textmining_score", "string_id_a", "string_id_b"],
            edges,
        )
        if ppi.get("status") != "complete" or not nodes or not edges:
            return {"nodes_csv": nodes_csv, "edges_csv": edges_csv}

        main_ppi = dict(ppi, dropped_node_count=0, dropped_edge_count=0,
                        total_component_count=filter_main_component(ppi)["total_component_count"])
        m_nodes = main_ppi["nodes"]
        m_edges = main_ppi["edges"]
        if not m_nodes or not m_edges:
            return {"nodes_csv": nodes_csv, "edges_csv": edges_csv}

        self.ensure_ready()
        if not self._session_cleared:
            self.reset_session()

        n_nodes = len(m_nodes)
        n_edges = len(m_edges)
        degs = [float(n.get("degree") or 1.0) for n in m_nodes]
        min_deg, max_deg = min(degs), max(degs)
        score_floor = float(ppi.get("score_threshold") or 0.7)

        # Slightly enlarge uniform circles if the largest labels are moderate, without inflating dense graphs
        actual_node_size = float(node_size)
        if n_nodes <= 30:
            actual_node_size = 78.0
        elif n_nodes <= 120:
            actual_node_size = 72.0

        title = f"{stem}_{direction_mode}"
        net_json = build_cy_json(main_ppi, title)
        res = self.req(
            "POST",
            f"/networks?collection={urllib.parse.quote(collection_name)}&title={urllib.parse.quote(title)}",
            body=net_json,
            timeout=180,
        )
        suid = int(res["networkSUID"])
        views = self.req("GET", f"/networks/{suid}/views", timeout=30)
        view_suid = int(views[0]) if views else int(self.req("POST", f"/networks/{suid}/views", timeout=60)["networkViewSUID"])

        if n_nodes >= 3:
            try:
                self.req("GET", f"/apply/layouts/force-directed/{suid}", timeout=240)
                time.sleep(0.5)
            except Exception as exc:
                self._log(f"Cytoscape force-directed 布局警告：{exc}")

        self._relax_nonoverlapping_circles(suid, view_suid, node_size=actual_node_size)

        style_name = f"SNPASS_{direction_mode}_{int(round(score_floor * 100))}_{suid}"
        try:
            self.req("DELETE", f"/styles/{urllib.parse.quote(style_name)}", timeout=15)
        except Exception:
            pass
        style_def = make_uniform_incircle_style(
            style_name,
            direction_mode,
            min_deg,
            max_deg,
            n_edges,
            node_size=actual_node_size,
            score_floor=score_floor,
        )
        self.req("POST", "/styles", body=style_def, timeout=30)
        self.req(
            "PUT",
            f"/styles/{urllib.parse.quote(style_name)}/dependencies",
            body=[{"visualPropertyDependency": "nodeSizeLocked", "enabled": True}],
            timeout=15,
        )
        self.req("POST", "/commands/view/set%20current", body={"network": f"SUID:{suid}"}, timeout=20)

        self.req(
            "POST",
            "/commands/vizmap/apply",
            body={"styles": style_name, "network": f"SUID:{suid}"},
            timeout=60,
        )
        time.sleep(0.4)
        # Fit using the final styled node bounds. Default nodes are smaller.
        try:
            self.req("GET", f"/apply/fit/{suid}", timeout=20)
        except Exception:
            self.req("POST", "/commands/view/fit%20content", body={"network": f"SUID:{suid}"}, timeout=20)
        time.sleep(0.4)

        if n_nodes <= 12:
            export_h = 1200
        elif n_nodes <= 40:
            export_h = 1800
        elif n_nodes <= 150:
            export_h = 2600
        elif n_nodes <= 400:
            export_h = 3400
        else:
            export_h = 4200

        out: dict[str, Any] = {
            "nodes_csv": nodes_csv,
            "edges_csv": edges_csv,
            "renderer": f"Cytoscape {self._version or '3.10.5'}",
            "rendered_node_count": n_nodes,
            "rendered_edge_count": n_edges,
            "dropped_node_count": main_ppi["dropped_node_count"],
            "total_component_count": main_ppi["total_component_count"],
            "network_suid": suid,
        }

        # Cytoscape may initially export its previous view before the style repaints.
        svg_path = folder / f"{stem}.svg"
        fill_colors = {
            setting["value"].lower().encode("ascii")
            for setting in style_def["defaults"]
            if setting["visualProperty"] == "NODE_FILL_COLOR"
        }
        for mapping in style_def["mappings"]:
            if mapping["visualProperty"] == "NODE_FILL_COLOR":
                fill_colors.update(point["equal"].lower().encode("ascii") for point in mapping["points"])
        for _ in range(4):
            svg_bytes = self.req("GET", f"/networks/{suid}/views/{view_suid}.svg", timeout=240, raw=True)
            markup = svg_bytes.lower()
            if b"#c80000" not in markup and any(color in markup for color in fill_colors):
                svg_path.write_bytes(svg_bytes)
                out["svg"] = svg_path
                break
            time.sleep(0.6)
        else:
            raise RuntimeError("Cytoscape SVG export did not reflect the applied style.")

        png_path = folder / f"{stem}.png"
        for _ in range(3):
            png_bytes = self.req("GET", f"/networks/{suid}/views/{view_suid}.png?h={export_h}", timeout=240, raw=True)
            png_path.write_bytes(png_bytes)
            with Image.open(png_path) as raster:
                rgb = raster.convert("RGB")
                pixels = np.asarray(rgb)[::3, ::3]
                default_red = np.any(np.all(pixels == (200, 0, 0), axis=-1))
                bounds = ImageChops.difference(rgb, Image.new("RGB", rgb.size, "white")).getbbox()
                fits = bounds and 0 < bounds[0] < bounds[2] < rgb.width and 0 < bounds[1] < bounds[3] < rgb.height
            if not default_red and fits:
                break
            time.sleep(0.6)
        else:
            raise RuntimeError("Cytoscape PNG export did not retain the applied style and full bounds.")
        _trim_white_margins(png_path, pad_frac=0.05)
        out["png"] = png_path

        try:
            pdf_bytes = self.req("GET", f"/networks/{suid}/views/{view_suid}.pdf", timeout=240, raw=True)
            if pdf_bytes and pdf_bytes.startswith(b"%PDF"):
                pdf_path = folder / f"{stem}.pdf"
                pdf_path.write_bytes(pdf_bytes)
                out["pdf"] = pdf_path
        except Exception:
            pass

        # Record rendered stats on ppi dict for report captions
        ppi["renderer"] = out["renderer"]
        ppi["rendered_node_count"] = n_nodes
        ppi["rendered_edge_count"] = n_edges
        ppi["dropped_node_count"] = main_ppi["dropped_node_count"]
        ppi["total_component_count"] = main_ppi["total_component_count"]
        return out

    def save_session(self, cys_path: Path) -> Path | None:
        if not self._ready:
            return None
        try:
            cys_path.parent.mkdir(parents=True, exist_ok=True)
            self.req("POST", "/commands/session/save%20as", body={"file": str(cys_path)}, timeout=60)
            if cys_path.is_file():
                return cys_path
        except Exception as exc:
            self._log(f"保存 Cytoscape 会话文件失败：{exc}")
        return None

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if self._owned and proc is not None:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            if self._ready:
                try:
                    self.req("POST", "/commands/command/quit", body={}, timeout=5)
                except Exception:
                    pass
                try:
                    proc.wait(timeout=6)
                except Exception:
                    pass
            if proc.poll() is None:
                try:
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            timeout=10,
                        )
                    else:
                        proc.terminate()
                except Exception:
                    pass
        self._ready = False
        self._owned = False
        self._session_cleared = False
        if self._log_file is not None:
            try:
                self._log_file.unlink(missing_ok=True)
            except OSError:
                pass
            self._log_file = None

    def __enter__(self) -> CytoscapeSession:
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.close()
