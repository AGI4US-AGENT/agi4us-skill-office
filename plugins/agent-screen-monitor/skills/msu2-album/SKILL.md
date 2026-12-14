---
name: msu2-album
description: Design or upload photos and animated GIF/APNG/WebP/frame sequences to the MSU2_MINI built-in offline album, including portrait screens. Prepare previews and explicitly program the device; retain the separate live agent status indicator.
---

# MSU2 offline album

The plugin root is two directories above this skill directory. The executable
helper is [album.py](../../album.py). Do not require the user to find a repository.

## Design for the actual display

Target opaque RGB: landscape 160x80 (2:1), or portrait 80x160 (1:2).
For physical clockwise screen rotation use `--orientation portrait-cw`; for
counterclockwise use `portrait-ccw`. The helper rotates portrait pixels into the
physical 160x80 memory layout instead of cropping a portrait into landscape. Ask only for a missing theme or
required content; preserve supplied references. Use the available image-generation
skill/tool for raster artwork. For pixel/vector/code artwork, use the appropriate
native renderer. Keep subjects large, avoid fine texture and tiny labels; if text
is needed, typeset it after generation at a readable native pixel size. Preview
at native size and integer magnification after conversion, not only at source size.

The firmware's offline animation uses exactly 36 frames at 100 ms each: a 3.6-second
loop. One image produces a static-looking offline album; fewer than 36 supplied
images are held in contiguous groups across the 36 frames. GIF, APNG and animated WebP are decoded as composed frames with source timing.
Their complete timeline is proportionally resampled into 36 device frames.
Directories of PNG/JPEG/BMP/WebP frames use natural filename order. Thirty-six
static inputs are used in order as animation frames. Do not promise adjustable firmware playback
speed. The separate `photo` profile stores one photo for the vendor photo page;
it does not replace the firmware's offline animation.

## Prepare and inspect before programming

Run from any directory using the resolved absolute helper path:

```text
python <plugin-root>/album.py prepare photo.jpg --output <new-bundle-directory> --profile offline
python <plugin-root>/album.py prepare animation.gif --output <new-portrait-bundle> --orientation portrait-cw
python <plugin-root>/album.py prepare <frame-directory> --output <new-sequence-bundle>
python <plugin-root>/album.py plan <bundle>/manifest.json
```

`--fit crop` centers and crops; `--fit contain` preserves the whole image with
black padding. The helper emits 160x80 PNG frames, a contact sheet, RGB565 data
an upright `preview.gif`, and a checked manifest. Inspect the contact sheet and native frames. Surface the
actual images and replaced region for user review before any unapproved write.
Honor existing approval for the concrete album; permission to design alone does
not authorize replacing unknown pictures already on the device.

## Program the reviewed album

```text
python <plugin-root>/upload_jobs.py submit <bundle>/manifest.json --port COM4 --write
python <plugin-root>/upload_jobs.py status <job-id>
```

Resolve the current device port rather than assuming COM4. Default readback checks
four bytes on every page; `--verify full` reads every byte and is much slower.
Describe sample verification accurately. Offline writes cover pages 0..3599;
`--profile photo` covers 3926..4025. Other Flash pages are excluded. Existing
pictures in the selected region are replaced; the tool does not back them up.

The writer requests a maintenance lease and waits for the updated status monitor
to release serial ownership. Do not run two serial controllers. A write error is
an incomplete album, never success; do not blindly retry erases. A result JSON
means the requested write/readback sequence completed. Verify actual offline
playback after the host releases the device; do not claim hardware success from
a dry run, contact sheet, unit test or generated `.bin` alone.


## Actual upload and verification

A user request to upload the specified photos/animation authorizes the concrete
write; do not ask again merely because `--write` is explicit. Finish generating
and validating the selected bundle first. Keep user source files unchanged.
Use the upload queue by default. The agent submits a checked, explicitly approved
album; the next normal PreToolUse/PostToolUse hook starts a native background
worker. Poll status in a following tool call. The worker obtains the maintenance
ACK, programs and verifies the device, closes serial, then releases the monitor.
This path avoids asking a sandboxed shell to open the COM device. Jobs support
only the fixed album write operation, never arbitrary commands. Failed or
interrupted jobs do not automatically retry an erase.

Check the result's success flag and actual flash-result.json; a queued/running
job is not completion. Read the job log on failure. Do not tell the user to run
a manual uploader merely because direct sandbox COM access is denied. The direct
album.py flash command remains a local diagnostic fallback, not the normal flow.


The monitor is live again after a write; this can hide offline playback. To verify
the stored loop, stop/release its hooked hosts or use an explicit finite preview
release. A firmware success result and visually correct offline playback are
distinct checks. Native photo mode is a different device page than offline
animation. A static photo can fill the offline animation frames if desired.
