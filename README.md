# SnowGen Studio 0.6.0

Local-first video production workspace. This is a working single-user MVP, not a hosted multi-tenant SaaS or a full Everygen replacement.

## Start on Windows

Install Python 3.11+ and FFmpeg (make sure `python`, `ffmpeg`, and `ffprobe` are on PATH). Optionally install eSpeak NG for offline synthetic speech. Extract this ZIP, then double-click `start-windows.bat` or run the commands below in the project directory.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. On Linux/macOS, use `python3 -m venv .venv` and `.venv/bin/python` in place of the Windows executable path. Install FFmpeg and optionally eSpeak with your operating system package manager. `start.sh` provides the same setup. No API key is required for motion boards, image pans, captions, or assembly. First installation requires internet access for Python dependencies.

## First production

1. Create a blank, character-story, or ad project and select 9:16, 16:9, or 1:1. Default cloud cap is $0.
2. Edit scene titles, visual directions, narration and duration. Upload a reference image if desired. Save or generate; generation saves current edits.
3. Select Local motion to render a still-image pan/zoom or a designed title board. Enable local voice only if eSpeak is installed. Narration may be truncated if it exceeds the scene duration; review before approving.
4. Preview each rendered clip and approve it. Editing a scene invalidates its clip and approval. Reorder as needed.
5. Assemble final video. Download H.264/AAC MP4 and separate SRT captions. Provider original audio is intentionally replaced with local narration or silence for normalization.
6. Store character bibles and images in Character lab. Assign characters to a scene to insert their continuity descriptions and optionally attach one character reference. No automatic identity consistency guarantee.

## Optional engines

Set environment variables before starting the server. Do not commit keys or expose this server to the internet.

### Runway (text-to-video, Gen-4.5)

```powershell
$env:RUNWAY_API_KEY = 'your-key'
$env:RUNWAY_CENTS_PER_SECOND = 'YOUR_VERIFIED_RATE_AS_NUMBER'
```

The rate must be a positive number of US cents per second from your provider account. The placeholder must be replaced; no hardcoded current price is assumed. The app limits requests to 2–10 seconds, landscape/portrait, and text prompts. It rejects attached image references rather than silently ignoring them. The adapter uses Runway's documented task API; no paid live verification was performed. Provider capabilities may change. Failed paid jobs remain reserved against the cap conservatively; reconcile externally before increasing the cap. This is an estimated application-level cap, not a provider billing guarantee. No automatic paid retries. Only queued jobs can be canceled locally. Inspect your provider dashboard after interruptions.

### ComfyUI (local AI image generation)

Install ComfyUI and an image model/workflow separately. Export the workflow in API JSON format, with a text input node and a saved-image output. Configure:

```powershell
$env:COMFY_URL = 'http://127.0.0.1:8188'
$env:COMFY_WORKFLOW = 'C:\path\to\workflow_api.json'
$env:COMFY_PROMPT_NODE = '6'
```

The selected node must have an `inputs.text` field. SnowGen submits the workflow, polls history, downloads the first image result and assigns it as the scene reference. Then choose Local motion to animate it. Model files and GPU runtime are not bundled. Use only a trusted local instance and appropriately licensed models. No live ComfyUI execution was verified.

## Data and security

Projects and jobs persist in `data/studio.db`; media lives in `data/media/`. Back up the entire data directory while the app is stopped. `SNOWGEN_DATA` overrides its location. Keep it local: this MVP has no accounts, tenant isolation, hosted storage, distributed queue, or production-grade auth. Do not bind to 0.0.0.0 or expose the service via a tunnel. Use one server process. Jobs running at restart are marked failed, and paid estimates remain committed. Old media and rejected outputs are retained; disk cleanup is manual. Cloud prompts are sent to the selected provider. Local motion is not generative AI. No free unlimited photorealistic video is claimed.

## Tests

Install pytest (`python -m pip install pytest`), then run `python -m pytest -q`. CI installs FFmpeg/eSpeak and runs the same tests on GitHub Actions.

## New in 0.2.0

- **Director:** choose a story, ad or explainer structure, duration and 3–12 scenes. The offline planner uses fixed production beats with your brief, not a language model. Optional Ollama creates custom structured shot lists. Replace or append scenes, then review the content. Each shot lasts 2–20 seconds.
- **Identity:** edit character bibles, insert selected cast descriptions into scene prompts, and optionally copy one character reference image. Reapply cast after editing a bible; existing scene prompts remain unchanged until reapplied. The text-only Runway adapter rejects attached images. ComfyUI video can pass a reference to a configured image node.
- **Factory:** batch queue missing outputs, unapproved scenes or all inactive scenes. All eligible jobs are inserted in one SQLite transaction; any cap or validation failure rolls back the whole batch. Duplicate a project to create a new episode blueprint. Its cast, scene descriptions, references and soundtrack are retained; budget, generated clips, approvals and job history reset.
- **Inspector:** rule-based checks for missing/unapproved clips, empty visual direction, repeated prompts, deleted cast and estimated narration timing. This is not computer vision or factual verification.
- **Take history:** review and restore previous completed clip jobs and their original settings; restored takes require renewed approval.
- **Soundtrack:** upload an owned/licensed audio track (40 MB maximum; normalized to WAV, up to ten minutes). Adjust background and dialogue volume, loop background music, fade in/out, and mix into the final export. Dialogue adjustment applies when a soundtrack is configured. Preview audio in the factory.
- **Manifest:** export project and inspector metadata as JSON, not a full backup or media archive.

### Optional Ollama director

Install Ollama separately and download a suitable local language model. Set the exact installed model name; do not use an arbitrary cloud model if you expect no provider charges.

```powershell
$env:OLLAMA_URL = 'http://127.0.0.1:11434'
$env:OLLAMA_MODEL = 'YOUR_INSTALLED_MODEL_NAME'
```

The adapter sends a JSON-schema-constrained request to `/api/chat`. Invalid output or wrong scene count is rejected. No live model testing was performed. Generated content needs human review.

### Optional ComfyUI local video

Install ComfyUI, compatible local video model weights and an API-format workflow (for example a Wan-compatible workflow). Export the workflow from your installed ComfyUI version. Configure node IDs from that specific graph, not the examples below.

```powershell
$env:COMFY_URL = 'http://127.0.0.1:8188'
$env:COMFY_VIDEO_WORKFLOW = 'C:\path\to\video_api.json'
$env:COMFY_VIDEO_PROMPT_NODE = '6'
$env:COMFY_VIDEO_OUTPUT_NODE = '9'
# Optional: a Load Image node for image-to-video workflows
$env:COMFY_VIDEO_IMAGE_NODE = '10'
```

The prompt node must expose `inputs.text`; the optional image node must expose `inputs.image`. The output node must return a downloadable MP4, WebM, MOV or MKV descriptor in its history output (`videos`, `gifs` or `images`). The adapter uploads the reference image if configured, submits the graph, polls history, downloads and normalizes the clip. Scene duration/aspect are applied by trimming, padding and scaling the generated output; model-native size, duration, seed and other parameters are set in the workflow itself. No GPU, model files or working graph are included, and live ComfyUI model execution has not been tested. Adapter request/response behavior was tested using simulated responses. Use only trusted local graphs without paid API/partner nodes; SnowGen cannot enforce third-party charges incurred within a workflow. Do not point either local integration at an untrusted or public server.

## New in 0.4.0: Timeline editor

1. Choose Timeline editor. Generate a shot in Studio or import an existing 2–20-second video (60 MB maximum). Importing normalizes to the project format, 24 fps, H.264/AAC, preserves available audio, and rounds the source runtime down to whole seconds. It resets approval. Approve the imported take in Studio.
2. Drag clips to rearrange the sequence or use the arrow controls. The video, dialogue and soundtrack tracks are sequence indicators, not independent multilayer editors or waveforms.
3. Set in/out points, gain, framing and center zoom, then Save clip edits. Use Preview trim for the selected range of the original video. The edits are non-destructive and tied to the current take. A new take does not inherit old trim settings. Framing and zoom operate on the normalized take, including any existing letterboxing.
4. Choose hard cut, cross dissolve or dip through black for each incoming clip. Overlap is rounded to 24 fps and capped at half of either adjoining shot. Both video and audio crossfade for overlapping transitions.
5. Choose caption preset: SRT only, clean white, bold yellow or minimal white. Burn-in requires an FFmpeg distribution built with libass. Captions use the scene narration, not speech recognition; scene-level cues are adjusted for trim and overlap, not word-level synced. Use short narration to avoid excessive lines. Review captions before publishing.
6. Scan an individual take to check dimensions, codec, audio-stream presence, and sample-frame darkness/low motion. The scan samples at 2 fps for up to 20 seconds. Static art or intentional darkness can produce warnings; the scan does not verify character identity, aesthetics, lip sync, silence or copyright.
7. Use Render production when all clips have been approved. Download MP4 and SRT. Existing project soundtrack settings are honored. The editor re-encodes footage sequentially, so long productions can take considerable time and disk space. The original takes are retained.

### Verification

Eight pytest cases passed on Linux with FFmpeg and ffprobe, including an actual imported-video trim/cross-dissolve/burned-caption render, a dip-through-black and hard-cut render with soundtrack, original v0.2 workflows, and simulated AI adapters. JavaScript syntax checks passed. Chromium navigation to the local server was blocked by the execution environment; UI interactions have not been browser-tested. Live GPU and paid provider generation remain unverified. This is a single-user local application. Do not expose it publicly without authentication, upload security review, rate limits and production deployment hardening.

## Upgrade from 0.1.0 or 0.2.0

Stop the old server and back up its entire `data` directory. Extract 0.4.0 to a separate folder, copy the old data folder there, and start using the included scripts. The existing JSON-backed database schema is retained. Do not run both versions on the same data directory. The release ZIP contains source only and does not include your old projects or model files.

## Roadmap

Independent multilayer compositing, clip splitting, waveform editing and live transition preview; more cloud adapters and actual billing reconciliation; automated computer-vision quality and identity checks; production-grade authentication; platform publishing; Android companion. None is claimed as delivered in this release.

## API documentation consulted (APA 7)

Comfy Org. (n.d.). *WebSockets API example*. GitHub. https://github.com/Comfy-Org/ComfyUI/blob/master/script_examples/websockets_api_example.py

Runway. (n.d.). *API reference*. https://docs.dev.runwayml.com/api/

Runway. (n.d.). *API getting started guide*. https://docs.dev.runwayml.com/guides/using-the-api/

Ollama. (n.d.). *Generate a chat message*. https://docs.ollama.com/api/chat

Comfy Org. (n.d.). *ComfyUI server routes (HTTP and WebSocket API)*. https://docs.comfy.org/development/comfyui-server/comms_routes

## v0.4: router and portable production

Use Router & portability to preview a deterministic per-scene engine plan. Cinema can use configured Runway only with paid opt-in; local generative AI uses a configured ComfyUI video graph. Draft fallback is explicitly enabled and labeled. A plan fingerprint rejects stale previews; queue insertion is atomic, and estimated spend is reserved under the existing project cap. This is policy routing, not a learned quality ranking. No live provider costs or GPU performance are benchmarked.

Download a project package (up to 300 MB referenced media) and import it as a new project. The archive contains the active storyboard, cast, current scene clips, images, trims and soundtrack. It excludes previous takes, billing history, credentials and final exports. Imported IDs are regenerated, budgets reset to zero and all clips require reapproval. Full workspace backup remains a copy of the data directory with the server stopped. Only import packages from sources you trust.

Diagnostics report installed command-line tools, free disk space, CPU thread count and NVIDIA GPU information if nvidia-smi is present. No GPU detection for AMD or Intel, no performance benchmark, no external service probe.


## Mission Control (v0.5.0)
Open **Mission Control** in the sidebar. Inspect your existing storyboard and select draft motion or a configured ComfyUI video workflow. The inspection checks clip existence, video streams, aspect ratio and duration. Advance queues only missing or technically defective unapproved clips, with a configurable 1–3 attempt limit per scene revision. Active jobs and approved clips are protected. No paid provider is selected automatically. Once every scene is technically valid and manually approved, Advance queues the existing export pipeline. Reinspect after each batch. Stale previews are rejected; queue changes are transactional. Creative quality, identity, motion aesthetics and factual correctness still require human review. This is a supervised production loop, not a background agent.

The provenance download records SHA-256 hashes of current clips and the export and links matching generation jobs when known. Imported footage has unknown origin. This unsigned manifest is not a copyright or authenticity certification. Infrastructure, including externally hosted ComfyUI, may still incur costs.

Run the regression suite with `python -m pytest -q`. Mission Control tests cover stale-plan rejection, bounded repairs, approval gates, MP4 export, and file hashes.

## Creative DNA and local security (v0.6.0)
Save project-level world, visual style, continuity and restriction rules. Preview the impact and explicitly apply them to eligible scenes. Existing approved clips and active jobs are protected; applying rules invalidates affected unapproved clips and trims. Rules and their applied prompt suffix travel with portable project packages. This is prompt-based continuity, not visual identity verification. The local server rejects non-loopback Host headers and cross-site requests, disables caching for project/media routes, and requires explicit API confirmation for single-scene Runway requests. Do not expose this single-user server on a public network. Open http://127.0.0.1:8000 or localhost instead. No multiuser authentication is provided.

## Offline workspace recovery

Stop all SnowGen processes before backup or restore. From the repository directory run `python workspace_recovery.py backup data /path/to/new-snapshot` and `python workspace_recovery.py restore /path/to/new-snapshot /path/to/new-workspace`. Use your actual SNOWGEN_DATA path if customized. Both destinations must be new directories with existing parents. Start SnowGen with SNOWGEN_DATA pointing to the restored workspace after inspecting it. The tool checks SQLite integrity and SHA-256 file checksums; it copies all workspace files, including old takes and job history. Snapshots are not encrypted or authenticated; keep them private and use trusted storage. It does not lock a running server, guarantee crash-atomic publication, or recover an active database journal. If interrupted, discard the incomplete destination and retry from the original. Environment variables and external model files are not backed up.

## Creative Suite (cross-media package preview)
Open Creative Suite from the sidebar, choose an existing 1–24-scene project, and export a ZIP containing a native editable PPTX, PNG cover, full storyboard/script, social copy draft, user-provided reference metadata, quality warnings and SHA-256 manifest. Optional eSpeak NG narration and a previously approved MP4 (80 MB limit) are supported. This is an offline export, not generative image or video AI, automatic source verification, full APA 7 formatting, a voice-cloning system or a multi-provider gateway. Existing Studio engine routing is unchanged. Draft content remains unverified and should be reviewed before publication. No provider requests or cloud charges are initiated by this export. Install updated requirements before starting.

### Clipper Studio (local)

Open **Clipper Studio** in the sidebar. Select an MP4 you have rights to use, mark a 1–90 second interval, select 9:16, 16:9 or 1:1 with fit or center crop, then render and download. Limits: 200 MB, two hours, one active clipping render per process. FFmpeg and FFprobe required. No API credits, cloud transfer or automatic publishing. Source and output are temporary; download before closing the page. This is manual clipping, not AI highlight ranking or transcription. Use only on the local single-user server. Regression tests exercise actual FFmpeg extraction and invalid inputs.
