# Video and Image Upscale for RunPod Serverless
[한국어 README 보기](README_kr.md)

This repository provides a RunPod Serverless worker for:
- image upscale
- video upscale
- video upscale plus frame interpolation

It is adapted for Engui Studio and supports both the legacy inline secure mode and the newer secure transport contract used by `ZImage_runpod-zimage`.

## Features

- ComfyUI-based workflows
- image input and video input support
- base64, URL, or path inputs
- AES-256-GCM secure request envelope via `_secure`
- AES-256-GCM encrypted result payloads
- masked request logging
- prompt-id scoped cleanup hook
- RAM-backed ComfyUI runtime support

## Main files

- `handler.py` - RunPod worker entrypoint
- `entrypoint.sh` - container startup
- `scripts/start_comfy_ram.sh` - starts ComfyUI with RAM-backed runtime dirs
- `scripts/finish_cleanup.sh` - prompt history delete + runtime cleanup
- `workflow/image_upscale.json`
- `workflow/video_upscale_api.json`
- `workflow/video_upscale_interpolation_api.json`

## Input contract

The worker accepts either image or video input.

### Image input
Use one of:
- `image_path`
- `image_url`
- `image_base64`

### Video input
Use one of:
- `video_path`
- `video_url`
- `video_base64`

### Common fields
- `task_type`
  - for video: `upscale` or `upscale_and_interpolation`
  - image input always maps to image upscale
- `output`
  - `base64` returns inline result payload
  - `file_path` returns `image_path` or `video_path`

## Secure request contract

Two request modes are supported during migration.

### New secure transport contract

- structured `_secure` envelope with binding metadata
- encrypted `media_inputs` for image/video source files
- `transport_request.output_dir` under `/runpod-volume/secure-jobs/{jobId}/{attemptId}/outputs/`
- result returned as `transport_result`

This is the preferred mode for current Engui secure jobs.

### Legacy inline secure contract

When legacy secure mode is enabled, Engui sends sensitive fields inside `_secure`.

### `_secure` shape

```json
{
  "v": 1,
  "alg": "AES-256-GCM",
  "kid": "upscale-k1",
  "ts": 1712660000,
  "nonce": "...base64...",
  "ciphertext": "...base64..."
}
```

### Request AAD

```text
engui:upscale-interpolation:v1
```

### Recommended encrypted fields

- `image_base64`
- `video_base64`
- optionally `image_url`
- optionally `video_url`

### Required env vars for request decrypt

- `UPSCALE_FIELD_ENC_KEY_B64`
- or fallback `FIELD_ENC_KEY_B64`

The key must decode to exactly 32 bytes.

## Result contract

### Preferred transport result

When `transport_request.output_dir` is provided, the worker writes encrypted result bytes to that location and returns:

```json
{
  "transport_result": {
    "status": "completed",
    "result_media": {
      "kind": "image",
      "mime": "image/png",
      "storage_path": "/runpod-volume/secure-jobs/{jobId}/{attemptId}/outputs/result.bin",
      "envelope": {
        "v": 1,
        "wrapped_key": "v1:...",
        "nonce": "...",
        "binding": {
          "job_id": "...",
          "model_id": "upscale",
          "attempt_id": "...",
          "direction": "endpoint_to_engui",
          "role": "result",
          "kind": "image"
        }
      }
    }
  }
}
```

### Legacy inline result

When `output=base64` and an encryption key is configured, the worker returns encrypted media blocks instead of plaintext media.

### Encrypted image result

```json
{
  "image_encrypted": {
    "v": 1,
    "alg": "AES-256-GCM",
    "kid": "upscale-k1",
    "nonce": "...base64...",
    "ciphertext": "...base64...",
    "mime": "image/png"
  }
}
```

AAD:

```text
engui:upscale-interpolation:image-result:v1
```

### Encrypted video result

```json
{
  "video_encrypted": {
    "v": 1,
    "alg": "AES-256-GCM",
    "kid": "upscale-k1",
    "nonce": "...base64...",
    "ciphertext": "...base64...",
    "mime": "video/mp4"
  }
}
```

AAD:

```text
engui:upscale-interpolation:video-result:v1
```

### Plaintext fallback

If no encryption key is configured and `output=base64`, the worker falls back to plaintext:
- `image`
- `video`

If `output=file_path`, the worker returns:
- `image_path`
- `video_path`

## Runtime layout

Recommended runtime env:

- `RUNTIME_ROOT=/dev/shm/comfy-runtime`
- `INPUT_DIR=/dev/shm/comfy-runtime/input`
- `OUTPUT_DIR=/dev/shm/comfy-runtime/output`
- `TEMP_DIR=/dev/shm/comfy-runtime/temp`
- `USER_DIR=/dev/shm/comfy-runtime/user`

`entrypoint.sh` starts ComfyUI through `scripts/start_comfy_ram.sh` by default.

## Cleanup behavior

After each job, the worker attempts to:
- delete current prompt history only
- clear runtime input/output/temp dirs
- request ComfyUI memory free / model unload
- log cleanup verification details

Cleanup script path can be overridden with:
- `FINISH_CLEANUP_SCRIPT`

## Example requests

### Image upscale via plaintext base64

```json
{
  "input": {
    "image_base64": "...",
    "output": "base64"
  }
}
```

### Video upscale via secure payload

```json
{
  "input": {
    "task_type": "upscale",
    "output": "base64",
    "_secure": {
      "v": 1,
      "alg": "AES-256-GCM",
      "kid": "upscale-k1",
      "ts": 1712660000,
      "nonce": "...",
      "ciphertext": "..."
    }
  }
}
```

### Video upscale plus interpolation via file path

```json
{
  "input": {
    "task_type": "upscale_and_interpolation",
    "video_path": "/runpod-volume/input.mp4",
    "output": "file_path"
  }
}
```

## Remaining notes

This repository is now aligned with the first secure Engui contract pass.
The next layer of hardening is operational validation in a real deployed RunPod endpoint with the shared key configured on both sides.


## Optional advanced controls v1 (Engui MCP 2.11)

Use engui_prepare_upscale, NOT engui_prepare_generation. Discover available=true for upscale (image) or video-upscale (video) via engui_list_models. The model's upscale.controls contains the versioned fields, types, ranges, defaults, per-media restrictions and constraints. UI calls are unchanged.
1. Select an owned source returned by engui_search_gallery({mediaType:"image"}) or {mediaType:"video"}, or a completed Job output {kind:"job_output",jobId:"REAL_ID",outputId:"output-1"}. Never invent IDs, URLs or paths. Local images use engui_create_upload; video upload is UI-only. One result per plan.
2. Legacy: engui_prepare_upscale({source:SOURCE,frameInterpolation:false,requestKey:"NEW_UUID"}). OMIT options for unchanged endpoint defaults: 2x shorter edge, seed42, LAB, original export. frameInterpolation:true is video-only and adds 2x RIFE interpolation.
3. Advanced: pass optional options with groups below. Omitted fields use the advertised defaults. Unknown/irrelevant/invalid fields are errors, never ignored. Do not send default fields for inapplicable groups. No prompt, Character, Vibe, LoRA, model-switching or variantCount controls.
- mode: upscale | interpolate | upscale_and_interpolate. interpolate is VIDEO-only and bypasses/removes SeedVR entirely; it rejects resize, seedVR and performance groups. frameInterpolation:true cannot accompany mode:upscale. Otherwise explicit mode takes precedence; frameInterpolation:false is the compatibility default.
- resize: scale1..4 OR shortSide64..4096 (even), never both. maxSide64..8192 (even, default8192) caps proportionally, no crop/stretch. At most16MiPixels and8192 per edge for advanced calls. Output dimensions are estimates because model alignment can slightly adjust them. For exact layout, inspect actual result dimensions afterwards.
- seedVR: seed0..2147483647 (default42), colorCorrection lab|wavelet|wavelet_adaptive|hsv|adain|none, inputNoise/latentNoise0..1 (default0). Noise injection is NOT a generic denoise/detail-strength slider and may change identity/fine detail; start at zero. Video-only: batchSize1..129 in pattern4n+1 (default33), uniformBatchSize(defaulttrue), temporalOverlap0..16 (default3; must be less than batchSize), prependFrames0..32(default0). When selecting batchSize1 also set temporalOverlap0.
- interpolation: only with interpolation modes; multiplier2..4 integer(default2), fastMode(defaulttrue), ensemble(defaulttrue), scaleFactor0.25|0.5|1|2|4(default1). Result FPS = measured input FPS * multiplier, capped240; playback speed is preserved. No arbitrary target-FPS resampling or slow-motion mode.
- output: images imageFormat png|jpeg|webp(defaultpng); imageQuality1..100(default95) only with jpeg/webp. JPEG flattens alpha on white, PNG/WebP preserve supported alpha. Video videoFormat h264-mp4|h265-mp4|vp9-webm, crf0..51(default19), preserveAudio(defaulttrue). MP4 audio uses AAC; VP9/WebM uses Opus. No promise of bit-identical audio.
- performance (expert): encodeTiled/decodeTiled(defaulttrue), encodeTileSize/decodeTileSize128..2048 multiples64, overlap0..512 multiples16 and less than tile size. Default encode1024/overlap128, image decode1024/128, video decode768/128. Explicit tile sizes require corresponding tiling enabled. blocksToSwap0..36(default0), swapIoComponents(defaultfalse); both need ditOffload:cpu. ditOffload/vaeOffload/tensorOffload accept cpu|cuda:0|none. Default CPU except video VAE offload cuda:0. Model cache, attention kernels, model paths and arbitrary workflow injection are NOT caller controls. Hardware settings do not guarantee every resolution fits every GPU.
4. Preparation is free: inspect snapshot.source (SHA-256, size, dimensions and video FPS), snapshot.controls.effective, snapshot.controls.output (estimated size/FPS/format), snapshot.variants[0].settings and warnings. The wire payload is authenticated with the job binding. Source/policy/endpoint/control changes invalidate the plan before dispatch. Images: static PNG/JPEG/WebP<=25MiB/40MP. Videos: MP4/WebM/MOV/MKV<=256MiB/40MP per frame.
5. With paid-run authorization call engui_start_generation({planId,planDigest,requestKey:"NEW_UUID"}), then engui_get_batch or engui_cancel_batch. Reuse identical keys/payloads after transport failures; never recreate a job to recover status. Variant seed=null is intentional: the SeedVR seed is inside controls.effective.seedVR.seed. provider_queued is not running; submission_unknown must not be blindly retried.
6. Results are preserved once in Gallery Upscale, not Draft. engui_download_artifact returns original bytes; engui_get_image previews images only. Trash is respected; existing results are not restored/duplicated automatically. Video curation uses UI.
Examples (replace SOURCE and UUID):
- Conservative image: {source:SOURCE,options:{resize:{scale:2},seedVR:{seed:42,colorCorrection:"lab",inputNoise:0,latentNoise:0}},requestKey:"NEW_UUID"}
- Small image test: {source:SOURCE,options:{resize:{shortSide:256},seedVR:{seed:7},output:{imageFormat:"webp",imageQuality:90}},requestKey:"NEW_UUID"}
- Video interpolation only: {source:SOURCE,options:{mode:"interpolate",interpolation:{multiplier:2},output:{preserveAudio:true}},requestKey:"NEW_UUID"}
- Combined video: {source:SOURCE,options:{mode:"upscale_and_interpolate",resize:{shortSide:1080,maxSide:1920},seedVR:{batchSize:9,temporalOverlap:2},interpolation:{multiplier:2}},requestKey:"NEW_UUID"}
Validation scope: this release's GPU verification is small images ONLY by owner request. Video graphs/options are contract-tested without video inference; do not describe advanced video as GPU-proven.


### Endpoint wire contract
Only requests carrying upscale_options enter the new route. Decrypted payload:
```json
{"task_type":"upscale","upscale_options":{"version":1,"mode":"upscale","resize":{"shortSide":256},"seedVR":{"seed":7},"output":{"imageFormat":"webp","imageQuality":90}}}
```
Modes map to task_type upscale / interpolation / upscale_and_interpolation respectively.
Version/type/range/unknown-field validation and effective dimensions are independently
recomputed at the worker. New controls are included in Engui's structured encrypted payload;
owned media transport/output bindings are unchanged. Advanced transport results also include
upscale_controls with effective settings and expected output metadata. Output MIME follows
the actual image/video format. Calls without the block follow the original workflow unchanged.
Dockerfile performs a full build with the same model weight files and pinned source revisions
selected before the deployed image76dfc466a build. See runtime-revisions.json. RunPod rejected
the attempted private-image overlay build; Dockerfile.base preserves the former recipe.
Python package resolution may differ from the old image; legacy small-image behavior is checked
before promotion. No model startup downloads.
