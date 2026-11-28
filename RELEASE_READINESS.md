# Commercial release gates

Baseline reviewed November 28, 2026: main commit `85ead4b8041da18b08ece775dd846a12ca76a1e0`, [successful CI](https://github.com/jerjersnowbear-jpg/SnowGen/actions/runs/46178417356).

| Gate | Evidence / status |
|---|---|
| Backend regression suite | Baseline CI passed; rerun for every candidate. |
| Real browser workflow | Chromium smoke gate introduced; pending exact-head CI evidence. Tests local project creation, editing, Creative DNA, actual FFmpeg rendering, approval, export/download and reload persistence. |
| Live generative provider | Not verified. Requires independently authorized local models or credentials. Simulated adapter tests do not satisfy this gate. |
| Installation | Linux CI dependency setup only; clean Windows/macOS installation and upgrade remain unverified. |
| Security | Local host/origin regression tests passed on baseline; independent security review and dependency audit remain outstanding. |
| Recovery | Portable project tests exist; full data-directory restore and interrupted-job recovery drills remain outstanding. |
| Accessibility | Keyboard, screen reader and responsive layout audit outstanding. |
| Licensing and commercial usability | Dependency/model/media license inventory, distribution terms and independent user acceptance outstanding. |
| Release decision | Not commercially certified. All gates require evidence tied to the release candidate. |

No paid provider execution or public deployment is authorized by this checklist.
