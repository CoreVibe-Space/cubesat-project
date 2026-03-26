"""
plot_telemetry.py
Post-simulation visualization of HIL telemetry logs.

Usage:
    python plot_telemetry.py hil_log_detumble_20260314_120000.jsonl

Generates:
  - Euler angles over time
  - Angular rates over time
  - RW torque magnitude + MTQ dipole magnitude
  - Ground track (lat/lon)

Requires: pip install matplotlib numpy
"""

import json
import sys
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
from pathlib import Path


def load_log(path: str) -> dict:
    records = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))

    if not records:
        print("Log file is empty.")
        sys.exit(1)

    t = np.array([r["t"] for r in records])
    euler = np.array([r["euler_deg"] for r in records])
    rates = np.array([r["rates_deg_s"] for r in records])
    rw_torque = np.array([r["rw_torque_Nm"] for r in records])
    mtq_dipole = np.array([r["mtq_dipole_Am2"] for r in records])
    B_body = np.array([r["B_body_nT"] for r in records])
    lat = np.array([r["lat"] for r in records])
    lon = np.array([r["lon"] for r in records])

    return dict(
        t=t, euler=euler, rates=rates, rw=rw_torque, mtq=mtq_dipole, B=B_body, lat=lat, lon=lon
    )


def plot(data: dict, title: str):
    fig = plt.figure(figsize=(14, 10), facecolor="#0d1117")
    fig.suptitle(f"HIL Simulation — {title}", color="white", fontsize=13, y=0.98)

    gs = gridspec.GridSpec(3, 2, figure=fig, hspace=0.45, wspace=0.35)

    COLORS = ["#58a6ff", "#3fb950", "#f78166"]  # roll=blue, pitch=green, yaw=red
    AXIS = ["Roll", "Pitch", "Yaw"]
    BG = "#161b22"
    GRID = "#30363d"

    def styled_ax(ax, xlabel="", ylabel=""):
        ax.set_facecolor(BG)
        ax.tick_params(colors="gray", labelsize=8)
        ax.xaxis.label.set_color("gray")
        ax.yaxis.label.set_color("gray")
        for spine in ax.spines.values():
            spine.set_edgecolor(GRID)
        ax.grid(True, color=GRID, linewidth=0.5)
        if xlabel:
            ax.set_xlabel(xlabel, fontsize=8)
        if ylabel:
            ax.set_ylabel(ylabel, fontsize=8)

    t = data["t"]

    # --- Euler angles ---
    ax1 = fig.add_subplot(gs[0, 0])
    for i, (c, lbl) in enumerate(zip(COLORS, AXIS)):
        ax1.plot(t, data["euler"][:, i], color=c, linewidth=1.2, label=lbl)
    ax1.axhline(0, color=GRID, linewidth=0.5)
    ax1.set_title("Euler angles", color="white", fontsize=9)
    ax1.legend(fontsize=7, framealpha=0.2, labelcolor="white")
    styled_ax(ax1, xlabel="t [s]", ylabel="[deg]")

    # --- Angular rates ---
    ax2 = fig.add_subplot(gs[0, 1])
    RLBL = ["p (roll)", "q (pitch)", "r (yaw)"]
    for i, (c, lbl) in enumerate(zip(COLORS, RLBL)):
        ax2.plot(t, data["rates"][:, i], color=c, linewidth=1.2, label=lbl)
    ax2.axhline(0, color=GRID, linewidth=0.5)
    ax2.set_title("Angular rates", color="white", fontsize=9)
    ax2.legend(fontsize=7, framealpha=0.2, labelcolor="white")
    styled_ax(ax2, xlabel="t [s]", ylabel="[deg/s]")

    # --- RW torque magnitude ---
    ax3 = fig.add_subplot(gs[1, 0])
    tau_norm = np.linalg.norm(data["rw"], axis=1) * 1e3  # N·m → mN·m
    ax3.plot(t, tau_norm, color="#d2a8ff", linewidth=1.2)
    ax3.set_title("RW torque magnitude", color="white", fontsize=9)
    styled_ax(ax3, xlabel="t [s]", ylabel="|τ_rw| [mN·m]")

    # --- MTQ dipole per axis ---
    ax4 = fig.add_subplot(gs[1, 1])
    for i, (c, lbl) in enumerate(zip(COLORS, ["mx", "my", "mz"])):
        ax4.plot(t, data["mtq"][:, i] * 1e3, color=c, linewidth=1.2, label=lbl)  # A·m² → mA·m²
    ax4.set_title("MTQ dipole moment", color="white", fontsize=9)
    ax4.legend(fontsize=7, framealpha=0.2, labelcolor="white")
    styled_ax(ax4, xlabel="t [s]", ylabel="[mA·m²]")

    # --- Magnetic field magnitude ---
    ax5 = fig.add_subplot(gs[2, 0])
    B_norm = np.linalg.norm(data["B"], axis=1)
    ax5.plot(t, B_norm, color="#79c0ff", linewidth=1.2)
    ax5.set_title("|B| body frame", color="white", fontsize=9)
    styled_ax(ax5, xlabel="t [s]", ylabel="|B| [nT]")

    # --- Ground track ---
    ax6 = fig.add_subplot(gs[2, 1])
    scatter = ax6.scatter(data["lon"], data["lat"], c=t, cmap="viridis", s=2, alpha=0.8)
    cb = plt.colorbar(scatter, ax=ax6, pad=0.02)
    cb.ax.tick_params(colors="gray", labelsize=7)
    cb.set_label("t [s]", color="gray", fontsize=7)
    ax6.set_title("Ground track", color="white", fontsize=9)
    ax6.set_xlim(-180, 180)
    ax6.set_ylim(-90, 90)
    styled_ax(ax6, xlabel="Longitude [deg]", ylabel="Latitude [deg]")

    plt.savefig(
        Path(title).stem + "_plots.png", dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor()
    )
    print(f"Plot saved: {Path(title).stem}_plots.png")
    plt.show()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python plot_telemetry.py <log_file.jsonl>")
        sys.exit(1)
    fname = sys.argv[1]
    data = load_log(fname)
    print(f"Loaded {len(data['t'])} records. Duration: {data['t'][-1]:.1f} s")
    plot(data, title=fname)
