# Commercial release gates

Baseline reviewed November 28, 2026: main commit `85ead4b8041da18b08ece775dd846a12ca76a1e0`, [successful CI](https://github.com/jerjersnowbear-jpg/SnowGen/actions/runs/46178417356).

| Gate | Evidence / status |
|---|---|
| Backend regression suite | Baseline CI passed; rerun for every candidate. |
| Real browser workflow | Chromium smoke gate passed on main commit `67fb80beab26df233c061c186ce744d5d1d35b45` ([CI evidence](https://github.com/jerjersnowbear-jpg/SnowGen/actions/runs/46185698206)). Tests local project creation, editing, Creative DNA, actual FFmpeg rendering, approval, export/download and reload persistence. |
| Live generative provider | Not verified. Requires independently authorized local models or credentials. Simulated adapter tests do not satisfy this gate. |
| Installation | Three-OS clean virtual environment, pip consistency, HTTP startup and restart persistence passed ([CI evidence](https://github.com/jerjersnowbear-jpg/SnowGen/actions/runs/46192471381)); rerun for candidate. Native launch scripts, FFmpeg installation and upgrade migration remain unverified. |
| Security | Local host/origin regression tests passed on baseline; independent security review and dependency audit remain outstanding. |
| Recovery | Portable project tests exist. Interrupted-job recovery regression tests passed ([CI](https://github.com/jerjersnowbear-jpg/SnowGen/actions/runs/46213080374)): preserve uncertain paid charges, leave queued/completed jobs intact, verify idempotence and reject overlapping worker restart. Offline full-directory snapshot and restore CLI plus checksum, SQLite integrity, round-trip and rejection tests added; candidate CI pending. Actual restored application startup and process-kill drill remain outstanding. |
| Accessibility | Keyboard, screen reader and responsive layout audit outstanding. |
| Licensing and commercial usability | Dependency/model/media license inventory, distribution terms and independent user acceptance outstanding. |
| Release decision | Not commercially certified. All gates require evidence tied to the release candidate. |

No paid provider execution or public deployment is authorized by this checklist.
