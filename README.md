# TuTienManager — Real-Time Multi-Session Desktop Telemetry & Automation Workbench

> A modular **PySide6 / Qt6 WebEngine** desktop workbench engineered for multi-session orchestration, real-time binary WebSocket protocol decoding, 2D spatial pathfinding, composable rule-based filtering, and live market analytics.

---

## Key Engineering Highlights

- **Custom Binary WebSocket Protocol Decoder (`src/packet_decoder.py`, `src/decoder/`):**
  - Non-intrusive JavaScript WebSocket hook (`src/ws_hook.py`) streaming bidirectional binary frames into Python in real time.
  - High-throughput decoder handling custom multi-frame bundles (`0xDE`), ZigZag varints, IEEE-754 float32 payloads, entity states (`0x46` / `0x47`), combat telemetry (`0x4B` / `0x4C` / `0x4D` / `0x61`), market orderbooks & histories (`0x73`, `0x80`, `0x81`, `0x9B`), and spatial zone events (`0x7B`, `0x7F`, `0x96`, `0x97`).
- **Modular Plugin Architecture (`src/modules/`, `src/app_context.py`):**
  - Strict separation of concerns via `BaseModule` lifecycle hooks and `AppContext` dependency injection.
  - Dedicated modules for real-time market analytics (`market_scanner.py`), 2D tactical radar & HUD overlay (`tien_khu_compass.py`), world event scheduling (`boss_radar.py`), computer-vision mini-game solvers (`fishing_mg_solver.py`), combat telemetry (`dps_meter.py`), and multi-account automation (`auto_helper.py` + `src/modules/auto/`).
- **2D Spatial Pathfinding & Collision-Free Navigation (`src/nav_grid.py`, `src/compute_worker.py`):**
  - Binary tile-grid (`KPM2` / `KPB1` / `KPB2`) parser with A* pathfinding, Bresenham Line-of-Sight (LOS) smoothing, corner-clearance snapping, and non-blocking `QThread` compute coalescing.
- **Composable Rule Engine (`src/gear_filter_engine.py`):**
  - PoE-Trade-style multi-group rule evaluator (`AND` / `OR` / `COUNT` constraints, tier thresholds, price caps) with rich-text tooltip rendering and zero-lag pixel scrolling.
- **Reliability, Persistence & Verification:**
  - Atomic JSON persistence with automatic corrupt-file backup & rotation (`src/storage.py`).
  - Rate-limited structured diagnostic logging (`src/diag_logger.py`).
  - **Strict static typing:** `Pyright` (`0 errors, 0 warnings`).
  - **Automated test suite:** 30 behavioral unit tests (`tests/test_behaviors.py`) covering binary decoding, A* pathfinding, rule evaluation, atomic storage, CV solvers, and state machines.

---

## System Architecture

```mermaid
flowchart LR
    WE["QtWebEngine Multi-Session Slots\n(ws_hook.js)"] -->|"Binary WS Frames"| DEC["PacketDecoder\n(0xDE Unpack · ZigZag · Mixins)"]
    DEC -->|"Typed Events"| CTX["MainWindow & AppContext\n(Event Router & State)"]
    CTX --> MOD1["AutoHelper & NavGrid\n(A* · LOS · State Machines)"]
    CTX --> MOD2["MarketScanner\n(Orderbook · Rule Engine · Alerts)"]
    CTX --> MOD3["TienKhuCompass\n(QPainter 2D Radar · HUD Overlay)"]
    CTX --> MOD4["BossRadar & FishingCV\n(Scheduler · ROI Solvers)"]
    MOD1 -->|"Async Offload"| CW["ComputeWorker (QThread)"]
    CTX --> ST["Atomic Storage & DiagLogger"]
```

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Desktop UI & Rendering** | Python 3.12, PySide6 (Qt 6.8 LTS), QtWebEngine, `QPainter` custom 2D overlays |
| **Networking & Protocol** | WebSocket JS Bridge, Binary Framing, ZigZag Varint, Struct Unpacking |
| **Algorithms & CV** | A* Pathfinding, Bresenham LOS, 7-Phase State Machine, ROI Color/Geometry Solvers |
| **Quality & Tooling** | Pyright (strict type checking), 30 Behavioral Unit Tests, Atomic Storage |

---

## Project Structure

```text
├── src/
│   ├── main.py                  # Application shell, event bus & multi-group layout
│   ├── app_context.py           # Dependency injection & shared module API
│   ├── packet_decoder.py        # Binary WebSocket protocol dispatcher
│   ├── decoder/                 # Modular protocol mixins (binary, combat, economy, events, social)
│   ├── nav_grid.py              # 2D tile-grid A* pathfinding & LOS clearance
│   ├── compute_worker.py        # Background QThread worker with task coalescing
│   ├── gear_filter_engine.py    # Composable multi-group rule engine
│   ├── storage.py               # Atomic JSON read/write with corruption recovery
│   └── modules/                 # Pluggable feature modules (auto, market, radar, cv, inspector)
├── tests/
│   └── test_behaviors.py        # 30 automated behavioral unit tests
├── docs/
│   └── CHANGELOG.md             # Detailed engineering changelog
└── requirements.txt
```

---

## Running Locally

```powershell
# 1. Create virtual environment & install dependencies
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 2. Run automated behavioral tests
.\.venv\Scripts\python tests\test_behaviors.py

# 3. Launch application
.\.venv\Scripts\python src\main.py
```
