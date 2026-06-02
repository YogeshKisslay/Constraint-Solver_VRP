#!/usr/bin/env python3
"""
Run all VRP solvers and open a combined dashboard showing all HTML reports.

Solvers: OR-Tools, VROOM, PyVRP, Timefold
Output:  output/dashboard.html  (tabbed UI with each solver's report in an iframe)
"""

import os
import sys
import subprocess
import time
import webbrowser

# ──────────────────────────────────────────────
# Solver definitions
# ──────────────────────────────────────────────
SOLVERS = [
    {
        "key":    "ortools",
        "name":   "OR-Tools",
        "script": "main.py",
        "html":   "solution_report.html",
        "color":  "#4f46e5",
        "light":  "#eef2ff",
        "note":   "Google OR-Tools — capacity, time windows, working hours, driver breaks",
    },
    {
        "key":    "vroom",
        "name":   "VROOM",
        "script": "main_vroom.py",
        "html":   "solution_vroom_report.html",
        "color":  "#0891b2",
        "light":  "#ecfeff",
        "note":   "VROOM API (port 3000) — batched solving, driver breaks",
    },
    {
        "key":    "pyvrp",
        "name":   "PyVRP",
        "script": "main_pyvrp.py",
        "html":   "solution_pyvrp_report.html",
        "color":  "#059669",
        "light":  "#ecfdf5",
        "note":   "PyVRP in-process — capacity, time windows, working hours",
    },
    {
        "key":    "timefold",
        "name":   "Timefold",
        "script": "main_timefold.py",
        "html":   "solution_timefold_report.html",
        "color":  "#d97706",
        "light":  "#fffbeb",
        "note":   "Timefold in-process — requires Java + Python 3.10+",
        "python": ".venv_timefold/bin/python",  # dedicated venv with timefold + Python 3.12
    },
]

TIMEOUT = 600  # seconds per solver


# ──────────────────────────────────────────────
# Run solvers
# ──────────────────────────────────────────────
def run_solver(solver: dict) -> dict:
    """Run a single solver script; return result dict with status and timing."""
    script = solver["script"]
    print(f"\n{'─'*60}")
    print(f"  Running {solver['name']}  ({script})")
    print(f"{'─'*60}")

    if not os.path.isfile(script):
        print(f"  [SKIP] Script not found: {script}")
        return {"status": "skipped", "elapsed": 0, "error": f"Script not found: {script}"}

    python = solver.get("python") or sys.executable
    # Resolve relative venv path relative to project root
    if not os.path.isabs(python):
        python = os.path.join(os.path.dirname(os.path.abspath(__file__)), python)

    t0 = time.time()
    try:
        result = subprocess.run(
            [python, script],
            capture_output=False,   # stream to terminal so user sees progress
            timeout=TIMEOUT,
        )
        elapsed = time.time() - t0
        if result.returncode == 0:
            print(f"  [OK] {solver['name']} finished in {elapsed:.1f}s")
            return {"status": "ok", "elapsed": elapsed, "error": None}
        else:
            print(f"  [FAIL] {solver['name']} exited with code {result.returncode}")
            return {"status": "failed", "elapsed": elapsed, "error": f"Exit code {result.returncode}"}
    except subprocess.TimeoutExpired:
        elapsed = time.time() - t0
        print(f"  [TIMEOUT] {solver['name']} exceeded {TIMEOUT}s limit")
        return {"status": "timeout", "elapsed": elapsed, "error": f"Exceeded {TIMEOUT}s timeout"}
    except Exception as e:
        elapsed = time.time() - t0
        print(f"  [ERROR] {solver['name']}: {e}")
        return {"status": "failed", "elapsed": elapsed, "error": str(e)}


# ──────────────────────────────────────────────
# Dashboard HTML generation
# ──────────────────────────────────────────────
STATUS_META = {
    "ok":      ("Completed", "#16a34a", "#dcfce7", "✓"),
    "failed":  ("Failed",    "#dc2626", "#fee2e2", "✗"),
    "skipped": ("Skipped",   "#9ca3af", "#f3f4f6", "–"),
    "timeout": ("Timeout",   "#ea580c", "#fff7ed", "⏱"),
}


def _status_badge(status: str) -> str:
    label, fg, bg, icon = STATUS_META.get(status, ("Unknown", "#6b7280", "#f9fafb", "?"))
    return (
        f'<span style="background:{bg};color:{fg};padding:3px 10px;border-radius:20px;'
        f'font-size:0.82em;font-weight:700;letter-spacing:0.03em;">'
        f'{icon} {label}</span>'
    )


def generate_dashboard(results: dict) -> str:
    """Build the dashboard HTML and return the file path."""
    os.makedirs("output", exist_ok=True)
    dashboard_path = "output/dashboard.html"

    # ── Tab / iframe content blocks ──────────────────────────────────────
    tab_buttons = []
    tab_panels = []

    for i, solver in enumerate(SOLVERS):
        key    = solver["key"]
        name   = solver["name"]
        color  = solver["color"]
        light  = solver["light"]
        html   = solver["html"]
        result = results[key]
        status = result["status"]
        active_cls = "active" if i == 0 else ""
        html_exists = os.path.isfile(os.path.join("output", html))

        # Tab button
        tab_buttons.append(
            f'<button class="tab-btn {active_cls}" data-target="{key}" '
            f'style="--accent:{color};--light:{light}" '
            f'onclick="switchTab(\'{key}\')">'
            f'<span class="tab-name">{name}</span>'
            f'<span class="tab-status">{_status_badge(status)}</span>'
            f'</button>'
        )

        # Tab panel
        if status == "ok" and html_exists:
            panel_html = (
                f'<iframe src="{html}" class="solver-frame" '
                f'title="{name} Report" loading="lazy"></iframe>'
            )
        elif status == "ok" and not html_exists:
            panel_html = _error_panel(color, name, "Solver ran but HTML output not found.")
        elif status == "skipped":
            panel_html = _error_panel(color, name, result["error"], icon="–")
        elif status == "timeout":
            panel_html = _error_panel(color, name, result["error"], icon="⏱")
        else:
            panel_html = _error_panel(color, name, result.get("error") or "Solver failed.")

        display = "flex" if i == 0 else "none"
        tab_panels.append(
            f'<div id="panel-{key}" class="tab-panel" style="display:{display}">'
            f'{panel_html}'
            f'</div>'
        )

    # ── Summary cards ─────────────────────────────────────────────────────
    summary_cards = []
    for solver in SOLVERS:
        key    = solver["key"]
        result = results[key]
        status = result["status"]
        elapsed = result["elapsed"]
        color  = solver["color"]
        label, fg, bg, icon = STATUS_META.get(status, ("?", "#6b7280", "#f9fafb", "?"))

        timing = f"{elapsed:.1f}s" if elapsed > 0 else "—"
        summary_cards.append(f"""
        <div class="summary-card" style="border-top:4px solid {color};background:#fff;">
            <div class="sc-icon" style="color:{color}">{icon}</div>
            <div class="sc-name">{solver['name']}</div>
            <div class="sc-status" style="color:{fg}">{label}</div>
            <div class="sc-time">{timing}</div>
            <div class="sc-note">{solver['note']}</div>
        </div>""")

    # ── Full HTML ─────────────────────────────────────────────────────────
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>VRP Solver Dashboard</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: 'Segoe UI', system-ui, sans-serif;
    background: linear-gradient(135deg, #1e1b4b 0%, #312e81 50%, #4c1d95 100%);
    min-height: 100vh;
    display: flex;
    flex-direction: column;
  }}

  /* ── Header ── */
  .header {{
    background: rgba(255,255,255,0.08);
    backdrop-filter: blur(10px);
    border-bottom: 1px solid rgba(255,255,255,0.12);
    padding: 20px 32px;
    color: white;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-shrink: 0;
  }}
  .header h1 {{ font-size: 1.6em; font-weight: 700; letter-spacing: -0.02em; }}
  .header p  {{ font-size: 0.85em; opacity: 0.7; margin-top: 2px; }}
  .header-right {{ text-align: right; font-size: 0.8em; opacity: 0.6; color: white; }}

  /* ── Summary cards ── */
  .summary-bar {{
    display: flex;
    gap: 12px;
    padding: 16px 24px;
    overflow-x: auto;
    flex-shrink: 0;
  }}
  .summary-card {{
    flex: 1;
    min-width: 160px;
    border-radius: 10px;
    padding: 14px 16px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.15);
  }}
  .sc-icon  {{ font-size: 1.4em; font-weight: 700; margin-bottom: 4px; }}
  .sc-name  {{ font-size: 1em; font-weight: 700; color: #111; margin-bottom: 2px; }}
  .sc-status{{ font-size: 0.78em; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; }}
  .sc-time  {{ font-size: 1.1em; font-weight: 600; color: #374151; margin: 4px 0 2px; }}
  .sc-note  {{ font-size: 0.72em; color: #6b7280; line-height: 1.35; }}

  /* ── Tabs ── */
  .tabs-wrapper {{
    background: rgba(255,255,255,0.06);
    padding: 0 24px;
    flex-shrink: 0;
    overflow-x: auto;
    white-space: nowrap;
    border-bottom: 1px solid rgba(255,255,255,0.1);
  }}
  .tab-btn {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 12px 20px;
    background: transparent;
    border: none;
    border-bottom: 3px solid transparent;
    color: rgba(255,255,255,0.55);
    cursor: pointer;
    font-size: 0.9em;
    font-weight: 600;
    transition: all 0.2s;
    white-space: nowrap;
  }}
  .tab-btn:hover  {{ color: rgba(255,255,255,0.85); background: rgba(255,255,255,0.05); }}
  .tab-btn.active {{
    color: white;
    border-bottom-color: var(--accent);
    background: rgba(255,255,255,0.08);
  }}
  .tab-name   {{ font-size: 1em; }}
  .tab-status {{ font-size: 0.78em; }}

  /* ── Panel / iframe ── */
  .panels {{
    flex: 1;
    position: relative;
    padding: 16px 24px;
    min-height: 0;
  }}
  .tab-panel {{
    height: calc(100vh - 260px);
    min-height: 400px;
    flex-direction: column;
  }}
  .solver-frame {{
    width: 100%;
    height: 100%;
    border: none;
    border-radius: 10px;
    box-shadow: 0 4px 24px rgba(0,0,0,0.3);
    background: white;
  }}

  /* ── Error panel ── */
  .error-panel {{
    width: 100%;
    height: 100%;
    border-radius: 10px;
    background: rgba(255,255,255,0.07);
    border: 2px dashed rgba(255,255,255,0.2);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    color: rgba(255,255,255,0.7);
    gap: 10px;
    text-align: center;
    padding: 40px;
  }}
  .error-panel .ep-icon  {{ font-size: 3em; }}
  .error-panel .ep-title {{ font-size: 1.2em; font-weight: 700; color: white; }}
  .error-panel .ep-msg   {{ font-size: 0.9em; opacity: 0.75; max-width: 420px; line-height: 1.5; }}
</style>
</head>
<body>

<div class="header">
  <div>
    <h1>VRP Solver Dashboard</h1>
    <p>Bengaluru Last-Mile Logistics — 1,000 orders · 50 vehicles</p>
  </div>
  <div class="header-right">Run at<br>{now}</div>
</div>

<div class="summary-bar">
  {''.join(summary_cards)}
</div>

<div class="tabs-wrapper">
  {''.join(tab_buttons)}
</div>

<div class="panels">
  {''.join(tab_panels)}
</div>

<script>
  function switchTab(key) {{
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab-panel').forEach(p => p.style.display = 'none');
    document.querySelector('[data-target="' + key + '"]').classList.add('active');
    document.getElementById('panel-' + key).style.display = 'flex';
  }}
</script>
</body>
</html>"""

    with open(dashboard_path, "w", encoding="utf-8") as f:
        f.write(html)

    return dashboard_path


def _error_panel(color: str, name: str, message: str, icon: str = "✗") -> str:
    return (
        f'<div class="error-panel">'
        f'<div class="ep-icon" style="color:{color}">{icon}</div>'
        f'<div class="ep-title">{name} — not available</div>'
        f'<div class="ep-msg">{message}</div>'
        f'</div>'
    )


# ──────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────
def main():
    # Always run from the project root (same dir as this script)
    project_root = os.path.dirname(os.path.abspath(__file__))
    os.chdir(project_root)

    print("=" * 60)
    print("  VRP SOLVER SUITE — Running all solvers")
    print("=" * 60)

    results = {}
    t_wall = time.time()

    for solver in SOLVERS:
        results[solver["key"]] = run_solver(solver)

    total = time.time() - t_wall
    ok    = sum(1 for r in results.values() if r["status"] == "ok")

    print(f"\n{'═'*60}")
    print(f"  All done in {total:.1f}s  |  {ok}/{len(SOLVERS)} solvers succeeded")
    print(f"{'═'*60}")

    print("\nGenerating dashboard...")
    dashboard = generate_dashboard(results)
    abs_path  = os.path.abspath(dashboard)
    print(f"  Dashboard: {abs_path}")

    print("\nOpening dashboard in browser...")
    webbrowser.open(f"file://{abs_path}")
    print("Done.")


if __name__ == "__main__":
    main()
