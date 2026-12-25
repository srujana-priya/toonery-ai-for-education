# WH Reference-Driven Video Quality Analysis

**Status:** Investigation and implementation plan only. This document is not a
canonical data, API, or rendering contract. `DATA_CONTRACTS.md` and the other
existing canonical documents remain authoritative.

**Reviewed:** 2026-10-22  
**Scope:** `threads_explained_60s.mp4`, the supplied `god1.zip` and
`universal_video.zip`, the latest three reviewed WH renderer samples, and the
existing WH video planner/render/timing pipeline.

## 1. Evidence and method

The supplied reference is 59.932682 seconds, H.264, 1280×720, 30 fps,
`yuv420p`, 1,971,205 bytes, with a video stream and **no audio stream**. FFprobe
completed successfully and a full FFmpeg decode exited 0. Its SHA-256 matches
`god1/output/threads_explained_60s.mp4` byte for byte, establishing that this
archive contains the source project for the supplied reference output.

The full reference was sampled at 0.5-second intervals (120 frames), with
additional full-size frames at representative opening, middle, transition,
and closing times. A 2 fps scan can miss sub-half-second motion details, so
exact easing and action choreography were taken from the archived source where
available, not inferred from those stills. The frame samples and contact sheets are preserved under
`test-output/reference-analysis-6588af4253854f59b74ea77af595fb66/`. The source
archives were inventoried and read as data; no archive script or bytecode was
executed and no dependencies were installed. No Gemini/API calls or tests were
run during this analysis.

The latest three existing WH examples are from
`test-output/wh-visual-quality-reviewed-ac563577b0594a6abc5e2c399f538162/`:

| Sample | Duration | Probe result | Observed composition |
|---|---:|---|---|
| `stack_push_pop.mp4` | 7.533 s | H.264, 854×480, 15 fps, `yuv420p`, full decode exit 0 | Vertical labeled boxes; A/B/C bottom-to-top; visible TOP marker moves on push/pop. |
| `linked_list_insert.mp4` | 6.000 s | H.264, 854×480, 15 fps, `yuv420p`, full decode exit 0 | DATA/NEXT cells, forward connectors, HEAD and NULL; inserted A→B→C state. |
| `code_variable_state.mp4` | 7.533 s | H.264, 854×480, 15 fps, `yuv420p`, full decode exit 0 | Literal line-numbered code panel and a separate variable-value card. |

Their frames and `verification_report.json` are preserved alongside the MP4s.
These are manually authored, silent renderer examples; they do not test
Gemini-plan quality, TTS, subtitle readability, synchronization, or final
assembly. They were not rendered at the reference's output size or frame rate,
so this is a design review, not a controlled quality comparison.

## 2. Reference characteristics

The reference uses one consistent editorial frame: black background, narrow
cyan top rule, centered numbered serif chapter heading, restrained cyan/amber/
green/red diagram accents, compact rounded boxes, and a bottom narration-text
line. It has a title opening, seven numbered topic cards, and a short closing
statement. Each card remains on screen for several seconds; a small number of
objects or arrows are revealed or emphasized to introduce the concept. The
sequence uses brief fade-out/fade-in transitions between cards rather than
continuous camera movement. The diagrams are semantic, not merely decorative:
process/thread resource sharing, concurrency versus parallelism, lifecycle
states, threading models, a race condition and mutex, circular wait, and a
thread pool.

Approximate card spans from the sampled frames are: process/thread, 0–10 s;
concurrency/parallelism, 10.5–16 s; lifecycle, 16.5–24.5 s; threading models,
25–31 s; race condition, 32–40.5 s; deadlock, 41.5–48.5 s; thread pool,
49.5–56.5 s; closing, 57.5–59.9 s. These are visual observations from the
sampled video, not measured narration intervals.

The reference is useful for its restrained palette, persistent chapter
identity, visual hierarchy, semantic color roles, and simple diagram
vocabulary. It is **not** a quality oracle to copy literally: the sampled
reference has bottom captions extending beyond the frame, a progress overlay
colliding with caption text, and overlapping labels in the race-condition
diagram. It has no audio stream, so it cannot establish spoken-word alignment,
audio pacing, subtitle timing, or narration quality.

## 3. Supplied archive findings

### `god1.zip`

- 327 archive entries, including source, rendered media, Manim cache/media,
  and Python `__pycache__` files. No `LICENSE`/`COPYING` file or dependency
  manifest was found in the archive.
- `god1/threads_json_video.py` contains reusable **ideas**: `fit_text`,
  `_box`, a chapter header, semantic color mapping, and explicit trusted Manim
  reveals (`FadeIn`, `GrowArrow`, `Indicate`, `Transform`, and movement).
- Its central `ThreadsFromJson._render_scene` and
  `_animate_diagram` dispatch on scene-ID substrings for seven thread concepts
  and call separate hardcoded geometry builders. `_generic_scene` falls back
  to at most six label cards and does not preserve relationships or animate
  the proposed action sequence. Thus the reference's richness comes from
  topic-authored scene composition, not a universal renderer.
- `god1/tm/scene_planner.py` is a large provider schema/prompt implementation
  with object/action/timing concepts and thread-specific examples. It is a
  source of design patterns to evaluate, not a WH contract or drop-in module.
- Other files include text-to-speech/subtitle experiments and rendered
  binaries. They are not evidence that their pipelines meet WH's ownership,
  validation, or recovery contracts.

### `universal_video.zip`

- 11 archive entries, including `README.md`, `planner.py`, `renderer.py`, and
  `requirements.txt`; no license file was found. The requirements file names
  `google-genai`, Manim, and pyttsx3, but this archive's dependencies should
  not be installed into WH.
- Its planner schema supports only text, circle, rectangle, and line elements.
  Its renderer maps those four shapes to Manim objects, reveals all elements
  of a scene together, then holds the scene. The normalization step filters
  malformed/unknown elements rather than enforcing WH's strict reject-before-
  render behavior.
- It synthesizes one narration for the full plan and does not implement WH's
  measured per-beat audio intervals, plan-scoped visual state, scene-operation
  lifecycle, or persisted media ownership.
- The primitive mapping and coordinate helper are useful comparison points;
  its schema, planner behavior, and execution path are incompatible with WH.

Neither archive documents a license. Treat both as user-supplied visual/source
references, not as permission to copy code. Prefer independently implementing
approved visual ideas using WH's existing contracts. Confirm source-code reuse
rights before copying any archive implementation.

## 4. WH implementation findings

### What already exists

- `backend/ai/video_planner.py::_planner_prompt` asks for a topic-neutral,
  declarative plan and includes only types from the runtime
  `RENDERABLE_PRIMITIVES` capability set. `backend/video/scene_validator.py`
  validates strict structures, ordering, references, beat ranges, one timed
  action per beat, and exact STACK state transitions. Provider output cannot
  supply renderer code.
- The universal beat shape is narration plus ordered visuals and emphasis.
  Python flattens those groups while retaining their ranges. Each beat has one
  timed visual action. This is not stack-specific. The validator establishes
  structural consistency, not factual or semantic correspondence between what
  is said and what is shown.
- `backend/video/audio_stage.py` synthesizes each beat separately, measures
  the resulting WAVs, concatenates them into the existing single AUDIO asset
  per scene, and persists contiguous server-generated intervals in the
  existing plan JSON. This is the timing authority for final scene rendering.
- `backend/video/scene_renderer.py::_frame_aligned_action_durations` maps
  measured beat intervals onto frame boundaries. It animates the timed action
  for the selected pacing fraction, then holds its resulting state until the
  next measured beat boundary. `target_duration` is used for previews/legacy
  paths, not as a replacement for measured audio duration.
- `backend/video/render_profiles.py` defines nine closed visual-style choices
  and three pacing presets. Profiles primarily coordinate palette, card shape,
  selected typography, and a restrained background motif; they are not nine
  independent animation/composition engines. New proposals default to
  `REFERENCE_EDITORIAL`; legacy plans default to `CLEAN_EDITORIAL`.
- The runtime-renderable set currently has 11 of the 20 schema types:
  `TEXT`, `CODE`, `ARRAY`, `LINKED_LIST`, `STACK`, `NODE`, `VARIABLE`,
  `MEMORY_BLOCK`, `POINTER`, `ARROW`, and `HIGHLIGHT`. Contract-valid but
  currently unsupported types are `QUEUE`, `TREE`, `GRAPH`, `TABLE`,
  `NUMBER_LINE`, `FLOWCHART`, `COMPARISON`, `TRANSFORMATION`, and `LOOP`.
  Unsupported plan proposals are rejected; the remaining nine types must not
  be described as rendered capabilities.
- STACK has vertical cells, bottom-to-top ordering, a visible TOP indicator,
  and validated `STACK_ACTION` PUSH/POP transitions. LINKED_LIST has DATA/NEXT cells,
  connectors, HEAD/NULL markers, and ordered GROW behavior. CODE is literal
  display-only text. These mappings are trusted application code.
- `scene_renderer.py` currently uses Manim `low_quality` for both provisional
  previews and audio-duration scene clips. The three sample MP4s confirm the
  resulting intermediate media is 854×480 at 15 fps. The final assembler in
  `backend/video/ffmpeg_assembler.py` separately emits H.264 1280×720, 30 fps,
  `yuv420p`, with AAC 48 kHz stereo. Consequently, current final assembly
  upscales low-resolution/low-frame-rate scene clips; the final container's
  30 fps does not prove the source animation was rendered at 30 fps.
- Subtitles are generated proportionally over measured scene audio duration
  (`backend/video/subtitle_generator.py`); they are not word-aligned. The
  final assembler burns them into the MP4 and retains SRT assets. The three
  reviewed samples are silent scene clips and do not exercise this path.

### Quality gaps confirmed by the evidence

1. The three sample scenes demonstrate good topic-relevant diagrams, but do
   not cover the nine accepted-but-unrenderable types or prove planning quality
   across subjects.
2. The planner/validator binds narration to a declared state action by beat
   structure, but cannot determine whether the narrated explanation is true,
   whether the visual actually depicts the narration, or whether a transition
   is pedagogically appropriate. Those claims need human review of actual
   renders.
3. Existing sample frames validate renderer output at 854×480/15 fps only.
   No controlled 15-vs-30 fps or 854×480-vs-1280×720 comparison was found in
   this evidence set. Full-pipeline timing, burned subtitle readability, and
   the final upscaled image quality are not demonstrated by these samples.
4. The reference's persistent bottom caption and visual identity are useful,
   but its observed clipping/overlap defects show why a reference-matching
   profile still needs WH's own clipping and readability gates.

## 5. Recommended implementation sequence

This sequence is proposed; it does not authorize implementation.

1. **Freeze the evidence baseline.** Keep the current three samples, reference
   frame scan, probe metadata, and reports. Record code/runtime versions and
   exact input-plan hashes for future comparisons. Do not regenerate or replace
   these evidence files.
2. **Build one 10–15 second, manually authored scene.** Use only supported
   primitives and valid beat operations; use a small STACK or LINKED_LIST
   sequence as the initial renderer-control case, not as a stack-only
   architecture. Render a deterministic copy at 15 fps and 30 fps while
   holding input plan, dimensions, timing, profile, and software constant.
   Compare frame cadence, action completion, cumulative boundaries, render
   wall time, file size, and decoded frames at identical timestamps. For a
   proposed source-render promotion gate, require both reviewers in a blinded
   side-by-side review to identify a meaningful smoothness improvement at
   30 fps, and require median render wall time at the same resolution to be no
   more than 2× the 15 fps baseline; these are proposed calibration criteria,
   not frozen contracts, and the laptop owner must approve the render budget.
   The existing final 30 fps delivery requirement is unchanged. Keep 60
   fps optional: the final contract is 30 fps, so test 60 only if 30 fps has a
   demonstrated motion defect that could benefit from a higher-rate source.
3. **Compare resolution separately.** At the selected frame rate, render the
   same scene at 854×480 and 1280×720. Measure wall time and output size; inspect
   labels, code, diagram connectors, and captions at native size and at the
   intended playback size. Keep the final 1280×720/30 fps contract unchanged.
   Any new preview/final render presets should distinguish fast previews from
   production source clips. FPS/resolution currently come from the Manim
   quality preset in `scene_renderer.py` and separate constants in
   `ffmpeg_assembler.py`; a future implementation should centralize trusted
   media-output settings in one small media-profile/config module while
   keeping palette/style profiles separate.
4. **Iterate on visual language one variable at a time.** Preserve the
   reference's chapter rail, clear hierarchy, restrained semantic palette,
   purposeful reveals, and continuity. Review title, diagram, subtitle-safe
   area, overlap, and transition frames. Use the existing proposed 5% safe
   inset from `VIDEO_QUALITY_SPECIFICATION.md`; do not copy the reference's
   clipped captions or overlapping race-condition labels.
5. **Check three subject families.** First use a Data Structures example,
   then a code/variable-state example, then one non-computer-science topic
   that can be truthfully expressed with currently supported primitives. Use
   manually authored plans initially to separate renderer quality from
   Gemini quality. A topic that requires an unsupported type must fail clearly
   until that renderer mapping is implemented and tested; never substitute
   decorative cards or silently drop its content.
6. **Run a controlled full local media path only after scene review.** Use an
   isolated database/output root and no Gemini call for the first media pass.
   Inspect narration against measured beat boundaries, SRT bounds and visual
   readability, synchronization, burned subtitles, final codec/profile, full
   decode, and representative frames. Keep the final MP4 and machine-readable
   evidence. A later optional real-Gemini test should be reported separately
   from the deterministic renderer/media evidence.

## 6. Proposed acceptance checklist

These are review gates for the overhaul, not new frozen contracts or claims
that current output passes them.

### Technical/render evidence

- [ ] Same deterministic scene plan is used for each comparison; plan hash,
  profile, Manim version, OS, and render settings are recorded.
- [ ] FFprobe reports the requested FPS and resolution; full decode succeeds.
- [ ] Clip duration agrees with the scene's measured audio duration within the
  existing one-frame-plus-1 ms scene-render/synchronization tolerance. Beat
  boundaries stay ordered and contiguous and are derived from measured WAV
  segments, not planner estimates.
- [ ] For the FPS comparison, sample the same beat-start, action-midpoint,
  action-end, and beat-end timestamps. The visible state agrees with the
  operation's expected before/after state, and no action is skipped or replayed
  at a boundary.
- [ ] For the resolution comparison, all required text and diagram elements
  remain within the proposed 5% safe inset. No glyph or connector is clipped;
  text does not overlap another label or subtitle.
- [ ] Preview and final-source render settings are explicit and separately
  measured. Do not infer smooth 30 fps motion from a final file whose source
  was only rendered at 15 fps.
- [ ] Record wall-clock render time and bytes per media second at each setting.
  Do not promote a more expensive setting without measured quality benefit
  and an owner-approved laptop render-time budget. Proposed initial source
  promotion gate: two reviewers independently prefer the 30 fps clip as
  meaningfully smoother, and median render time is at most 2× the matched
  15 fps baseline at the same resolution; the owner may calibrate this before
  it becomes a release gate.

### Educational/visual review

- [ ] For every beat, a reviewer can identify the narrated component/action in
  the rendered frame sequence without guessing; its state is visible across
  the measured narration interval.
- [ ] Before/after states match the validated ordered operations. No labels,
  values, arrows, pointers, or highlights contradict the operation sequence.
- [ ] The three subject examples use appropriate, meaningful diagrams and do
  not depend on topic-name dispatch or a stack-specific beat contract.
- [ ] Chapter/title treatment, diagram scale, contrast, typography, and
  transitions are consistent without obscuring the learning content.
- [ ] Captions remain inside the frame and readable at native and intended
  playback size. The SRT exists as its own asset; proportional cue timing is
  not described as word-level alignment.
- [ ] Human review records factual fidelity, learning-level fit, visual
  usefulness, scene progression, continuity, readability, and any revisions.
  Structural validation, FFprobe, and a successful render do not prove these
  qualities.

## 7. Documentation and implementation touchpoints

No existing canonical contract change is required merely to improve trusted
composition or implement an already documented primitive. The likely code and
test touchpoints for an approved iteration are:

- `backend/video/scene_renderer.py` and `backend/video/visual_primitives.py`:
  trusted composition, animation mapping, clipping, and explicitly supported
  primitive behavior.
- `backend/video/render_profiles.py` and, if benchmarks justify it, a small
  centralized media-output profile/config module: visual palette vs FPS,
  resolution, and fast-preview/production render settings.
- `backend/ai/video_planner.py` and `backend/video/scene_validator.py` only if
  measured review shows a prompt/contract gap. Keep semantic correspondence
  subject-neutral; do not hardcode topic-specific plan generation.
- `backend/video/audio_stage.py`, `subtitle_generator.py`,
  `scene_render_stage.py`, `synchronizer.py`, and `ffmpeg_assembler.py` only
  if the real media evidence exposes a timing/readability defect. Preserve
  measured audio as timing authority and one combined AUDIO asset per scene.
- `tests/backend/test_video_planner.py`, `test_scene_validator.py`,
  `test_scene_renderer.py`, `test_video_audio_stage.py`,
  `test_video_scene_render_stage.py`, and the existing subtitle,
  synchronization, assembly, and worker suites for deterministic behavior;
  isolated real media artifacts and human review are separate evidence.
- Update `VIDEO_QUALITY_SPECIFICATION.md` only for calibrated quality gates
  or new cross-stage requirements. Update `DATA_CONTRACTS.md` only if an
  approved JSON shape or operation meaning must change; then synchronize
  `MODULES.md`, `AI_CODE_GENERATION_RULES.md`, and other affected canonical
  documents. Do not copy shared schemas into this analysis document as
  competing authority.

## 8. Boundaries and remaining decisions

- The latest WH examples are three short, silent scene-render samples, not
  three full lesson videos. Audio, subtitles, narration alignment, and final
  assembly need separate evidence.
- The archive licenses are absent. Source-code reuse rights remain unknown.
- No controlled frame-rate/resolution benchmark was run. A production source
  profile and acceptable laptop render-time budget remain undecided; keep the
  existing final-output contract at 1280×720/30 fps.
- The current 11-type renderable subset is not the full 20-type contract
  inventory. Select any expansion from actual lesson requirements, implement
  and test each mapping, then have the planner expose only the newly renderable
  set.
- Automatic semantic matching of natural-language narration to arbitrary
  visuals is not established. Human review of representative actual renders
  remains mandatory; never present structural validation as educational
  quality evidence.

## 9. Repository impact of this analysis

No implementation, tests, canonical contracts, configuration, database,
`.env`, or existing WH sample/output assets were changed. This analysis added
the noncanonical investigation document and extracted 120 reference inspection
frames plus six contact sheets under
`test-output/reference-analysis-6588af4253854f59b74ea77af595fb66/full-scan/`.
No tests, Gemini calls, or media renders were run as part of this analysis.
The earlier reference frames and prior WH sample outputs were inspected
without modifying them. The repository still has no `.git` directory, so a Git
diff/status comparison is unavailable.
