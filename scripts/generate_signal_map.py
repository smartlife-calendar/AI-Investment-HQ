#!/usr/bin/env python3
"""Generate StockIQ Signal Map scatter plot from accumulation data."""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import json, base64, requests, os, io
from adjustText import adjust_text

GH_TOKEN = os.environ.get("GH_TOKEN", "")

def generate_signal_map(accum_data=None, output_path=None, push_github=True):
    """
    Generate scatter plot: Score vs 1-Month Change, colored by Phase.
    
    Args:
        accum_data: dict with 'stocks' and 'bearish' lists. If None, reads from GitHub.
        output_path: local file path to save. If None, saves to data/signal_map.png.
        push_github: if True, also push to gh-pages.
    
    Returns: PNG bytes
    """
    # Load data
    if accum_data is None:
        GH_H = {"Authorization": f"token {GH_TOKEN}"}
        r = requests.get("https://api.github.com/repos/smartlife-calendar/AI-Investment-HQ/contents/data/accumulation.json?ref=gh-pages",
                         headers=GH_H, timeout=10)
        accum_data = json.loads(base64.b64decode(r.json()["content"]).decode())
    
    bulls = accum_data.get("stocks", [])
    bears = accum_data.get("bearish", [])
    gen_date = accum_data.get("generated_at", "?")[:10]
    
    # Setup
    fig, ax = plt.subplots(figsize=(14, 9))
    fig.patch.set_facecolor('#0f172a')
    ax.set_facecolor('#1e293b')
    
    np.random.seed(42)
    jitter = lambda v, a=0.25: v + np.random.uniform(-a, a)
    
    PHASE_COLORS = {3: '#22c55e', 2: '#eab308', 1: '#94a3b8', 0: '#64748b'}
    PHASE_LABELS = {3: 'P3', 2: 'P2', 1: 'P1', 0: ''}
    
    # Store positions for labels
    texts = []
    
    # Plot bulls
    for d in bulls:
        x = jitter(d["score"])
        y = d.get("change_1m", 0) or 0
        days = max(1, d.get("consec_days", 1) or 1)
        size = max(60, min(days * 12, 400))
        ph = d.get("phase", 1) or 1
        color = PHASE_COLORS.get(ph, '#94a3b8')
        ax.scatter(x, y, s=size, c=color, alpha=0.85, edgecolors='white', linewidth=0.8, zorder=3)
        d["_x"] = x
        d["_y"] = y
    
    # Labels for notable stocks
    for d in sorted(bulls, key=lambda d: d["score"]*10 + (d.get("phase",0) or 0), reverse=True):
        ph = d.get("phase", 0) or 0
        if d["score"] >= 8 or ph >= 3 or (d["score"] >= 7 and abs(d["_y"]) > 10):
            ph_tag = f" {PHASE_LABELS.get(ph,'')}" if ph >= 2 else ""
            color = PHASE_COLORS.get(ph, '#334155')
            t = ax.text(d["_x"], d["_y"], f'{d["symbol"]}{ph_tag}',
                       fontsize=8, fontweight='bold', color='white', ha='center', va='bottom',
                       bbox=dict(boxstyle='round,pad=0.2', facecolor=color, alpha=0.85, edgecolor='none'),
                       zorder=5)
            texts.append(t)
    
    # Plot bears
    for d in bears:
        x = jitter(d["score"])
        y = d.get("change_1m", 0) or 0
        days = max(1, d.get("consec_days", 1) or 1)
        size = max(60, min(days * 12, 400))
        ax.scatter(x, y, s=size, c='#ef4444', alpha=0.85, edgecolors='white', linewidth=0.8, marker='v', zorder=3)
        d["_x"] = x
        d["_y"] = y
        
        if d["score"] >= 6 or abs(y) > 8:
            t = ax.text(x, y, d["symbol"], fontsize=8, fontweight='bold', color='white',
                       ha='center', va='top',
                       bbox=dict(boxstyle='round,pad=0.2', facecolor='#991b1b', alpha=0.85, edgecolor='none'),
                       zorder=5)
            texts.append(t)
    
    # Auto-adjust labels to avoid overlap
    adjust_text(texts, ax=ax, arrowprops=dict(arrowstyle='-', color='#475569', lw=0.5),
               force_text=(0.5, 0.8), force_points=(0.3, 0.3), expand_text=(1.2, 1.4))
    
    # Styling
    ax.set_xlabel('Signal Score', fontsize=13, color='white', labelpad=10)
    ax.set_ylabel('1-Month Change %', fontsize=13, color='white', labelpad=10)
    fig.suptitle(f'StockIQ Signal Map  |  {gen_date}  |  Bull {len(bulls)}  Bear {len(bears)}', fontsize=16, fontweight='bold', color='white', y=0.98)
    ax.set_title(f'Bubble = Consecutive Days  |  Color = Phase  |  ▲ = Distribution',
                fontsize=10, color='#94a3b8', pad=12)
    
    ax.set_xticks(range(4, 11))
    ax.axhline(y=0, color='#475569', linewidth=1, zorder=1)
    ax.axvline(x=7, color='#475569', linewidth=1, linestyle='--', alpha=0.3)
    ax.grid(True, alpha=0.15, color='white', zorder=0)
    ax.tick_params(colors='#94a3b8', labelsize=11)
    for spine in ax.spines.values():
        spine.set_color('#334155')
    
    # Zones
    ylim = ax.get_ylim()
    ax.fill_between([7, 10.5], 0, ylim[1], alpha=0.04, color='#22c55e', zorder=0)
    ax.fill_between([4.5, 7], ylim[0], 0, alpha=0.04, color='#ef4444', zorder=0)
    ax.text(8.8, ylim[1]*0.88, 'BUY ZONE', ha='center', fontsize=12, color='#22c55e', alpha=0.4, fontweight='bold')
    ax.text(5.5, ylim[0]*0.8, 'DANGER', ha='center', fontsize=12, color='#ef4444', alpha=0.4, fontweight='bold')
    
    # Legend
    from matplotlib.lines import Line2D
    legend_elements = [
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#22c55e', markersize=12, label='P3 Breakout'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#eab308', markersize=12, label='P2 Momentum'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#94a3b8', markersize=12, label='P1 Watch'),
        Line2D([0], [0], marker='v', color='w', markerfacecolor='#ef4444', markersize=12, label='Distribution'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#475569', markersize=5, label='= New'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#475569', markersize=14, label='= 20+ Days'),
    ]
    ax.legend(handles=legend_elements, loc='upper left', fontsize=9,
             facecolor='#1e293b', edgecolor='#475569', labelcolor='white', framealpha=0.95)
    
    plt.tight_layout(rect=[0, 0, 1, 0.96])
    
    # Save
    buf = io.BytesIO()
    plt.savefig(buf, format='png', dpi=150, bbox_inches='tight', facecolor='#0f172a')
    buf.seek(0)
    png_bytes = buf.read()
    plt.close()
    
    if output_path:
        os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
        with open(output_path, 'wb') as f:
            f.write(png_bytes)
        print(f"  ✅ Saved signal map: {output_path}")
    
    # Push to GitHub
    if push_github and GH_TOKEN:
        try:
            GH_H = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
            API = "https://api.github.com/repos/smartlife-calendar/AI-Investment-HQ"
            path = "data/signal_map.png"
            
            # Get existing SHA
            sha = None
            try:
                r = requests.get(f"{API}/contents/{path}?ref=gh-pages", headers=GH_H, timeout=10)
                if r.status_code == 200:
                    sha = r.json().get("sha")
            except:
                pass
            
            payload = {
                "message": f"Update signal map {gen_date}",
                "content": base64.b64encode(png_bytes).decode("ascii"),
                "branch": "gh-pages",
            }
            if sha:
                payload["sha"] = sha
            
            r = requests.put(f"{API}/contents/{path}", headers=GH_H, json=payload, timeout=30)
            r.raise_for_status()
            print(f"  ✅ Signal map pushed to GitHub: data/signal_map.png")
        except Exception as e:
            print(f"  ⚠️ Failed to push signal map: {e}")
    
    return png_bytes


if __name__ == "__main__":
    generate_signal_map(output_path="/data/workspace/data/signal_map.png")
