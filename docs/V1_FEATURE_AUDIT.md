# WH V1 Feature Audit

Audit date: 2026-10-29  
Repository: `C:\Users\RAJANI\Downloads\N`

This report records the current implementation and verification evidence. It is an audit, not a replacement for the canonical architecture, API, database, or data contracts.

## Status meanings

- **Verified** — implemented and supported by current automated or inspected runtime evidence for the stated behavior.
- **Implemented but unverified** — implementation exists, but the required real-provider, real-browser, or other relevant evidence is absent.
- **Partial** — a foundation or limited subset exists, while documented functionality is not end-to-end available.
- **Missing** — no functioning implementation was found for the required feature.
- **Blocked** — verification or use cannot proceed until a specific external or user action is available.

## Summary

WH has a working local authentication and curriculum path, a functioning student-owned lesson-generation backend, and a substantial local video pipeline. The frontend includes a video-generation page and protected media playback/download integration. A real non-persisting Groq-first call to `generate_lesson_content()` now returned canonical-validated content for “How a stack works” at level 1; Gemini was not called. The diagnostic did not persist a lesson or media. The returned lesson could not be reviewed for educational quality because PowerShell's console encoding failed while printing Unicode content. A prior isolated run produced and validated an MP4 from a manually authored plan; it bypassed Gemini and did not include browser playback or human audio/education review.

Progress and learning-history APIs and frontend views were implemented before this audit. The aggregate dashboard and deterministic recommendations are now implemented with isolated backend and frontend tests; this milestone did not perform real browser verification. Other documented V1 gaps remain, so WH V1 is not complete.

## Feature inventory

| V1 feature | Status | Evidence and exact gap |
|---|---|---|
| Local registration, login, logout, `wh_session`, and profile rehydration | **Verified** | `backend/main.py`, `backend/api/auth.py`, `backend/api/students.py`, `backend/services/auth_service.py`, and `backend/api/dependencies.py` implement the signed session-cookie boundary. `GET /students/me` supplies the safe current profile. `tests/backend/test_auth.py` exercises registration, login, cookie use, logout, inactive accounts, invalid input, and persistence failures in temporary databases. The full backend suite passed in this audit. |
| Student ownership and private lesson/video access | **Verified** | Authenticated identity comes from the session; `backend/api/lessons.py`, `backend/api/learning_paths.py`, `backend/api/videos.py`, `backend/services/curriculum_service.py`, and `backend/services/video_service.py` check ownership. The video file and subtitle routes revalidate the completed job, plan, asset ownership, and canonical path. Tests include cross-student lesson access and media ownership cases. |
| Data Structures course and 64-item global curriculum structure | **Verified** | `backend/services/curriculum_service.py` declares the 64 curriculum topics and idempotently creates missing global course/path/item/lesson rows. `GET /courses`, `GET /courses/{course_id}`, and `GET /learning-paths/{learning_path_id}` are registered. `tests/backend/test_phase3_curriculum.py` covers initialization, retrieval, ownership, and legacy schema behavior. |
| Curated content for global lessons | **Partial** | `data/global_lesson_content.json` currently contains one `(lesson_id, level)` entry: `LES_000001`, level 1. The 64 structural lessons have three allowed levels, so only 1 of 192 possible combinations is covered. `resolve_global_lesson_content()` correctly fails for absent coverage; it does not infer a level. Most global lesson pages therefore cannot show lesson content or start video generation. |
| Gemini lesson generation, strict validation, persistence, concepts/mappings, and generation history | **Implemented; live-provider behavior unverified** | `backend/ai/gemini_client.py`, `backend/ai/lesson_generator.py`, `backend/schemas/lesson.py`, and `backend/services/lesson_service.py` implement the provider boundary, typed output, validation, transaction/persistence, generated files, and history event. `POST /lessons/generate` is registered. Offline tests mock the provider and verify application behavior; they are not live-provider evidence. Historical live assessment calls to the configured Gemini model failed with HTTP 504, so Gemini lesson-generation availability remains unverified. |
| Three-slot Gemini failover | **Implemented; mocked tests passed in the 2026-10-29 three-key update; live failover unverified** | `backend/config/settings.py` supports required `GEMINI_API_KEY` plus optional `GEMINI_API_KEY_2` and `GEMINI_API_KEY_3`; `backend/ai/gemini_client.py` uses separate explicitly keyed clients, bounded retry rules, deduplication, and sanitized errors. The focused Gemini-client suite passed 24 tests and the provider-fallback suite passed 9 tests in this update. No live request was made for this behavior. Multiple keys do not guarantee more quota or availability. |
| Groq-first lesson generation with eligible Gemini fallback | **Implemented; direct live generation and canonical validation verified; content quality and route persistence not reverified here** | `backend/config/settings.py` supports five optional ordered Groq key slots and the existing three Gemini slots. `backend/ai/lesson_generator.py` validates Groq output first and invokes the existing Gemini lesson path only for eligible Groq provider/transport failures or invalid Groq output. The HTTPX client classifies sanitized provider/transport failures and applies bounded retries/key selection. Both providers use the unchanged lesson schema and request-alignment checks. One real direct call to `generate_lesson_content()` succeeded through Groq, and the function returned only after schema, topic/level semantic, and JSON-compatibility validation; Gemini was not called. This diagnostic intentionally bypassed persistence. The generated content was not fully reviewed because console encoding failed while printing it. No lesson API, response, authentication, database, or frontend contract changed; Gemini remains in use by the video planner. |
| Frontend entry point for generating a new personalized lesson | **Implemented but provider/browser unverified** | `frontend/src/pages/CreateLessonPage.jsx` is routed at `/app/lessons/new`, linked from the dashboard/navigation, and calls the existing session-aware `lessonApi.generateLesson()` contract without a client student ID. Success opens the persisted lesson; the existing lesson page exposes separate assessment/video actions. Frontend tests cover request shape, success navigation, explicit failure retry, ambiguous-outcome handling, and duplicate clicks. No live Gemini request or real browser journey was performed for this milestone. |
| Lesson viewing | **Partial** | `GET /lessons/{lesson_id}` and `frontend/src/pages/LessonPage.jsx` are present. Student-generated lessons can return stored `lesson_json`; global structural lesson rows have null content fields, and most have no curated content entry. The page explicitly displays “Curated lesson content is not available in this view yet” when content is absent. |
| Gemini video planning and canonical plan/scene validation | **Implemented but unverified** | `backend/ai/video_planner.py`, `backend/video/scene_validator.py`, and the worker call path are present. Planner and validator tests use controlled provider payloads. No real Gemini plan was generated in this audit. The actual media evidence below uses a manually authored plan. |
| Video job creation, lifecycle, worker, rendering, TTS, subtitles, synchronization, assembly, and final validation | **Verified for a manually authored local plan; provider flow unverified** | `POST /lessons/{lesson_id}/video` schedules `run_video_generation_job(generation_job_id)` after job commit. The registered worker implements the documented lifecycle through final validation. A preserved isolated report at `test-output/wh-v1-pipeline-e2e-20261024-9ea54b62/verification_report.json` records `JOB_000001` as `COMPLETED`, one synchronized scene, four contiguous beat intervals derived from actual audio, SRT cue bounds, H.264 1280×720 30 FPS `yuv420p`, AAC 48 kHz stereo, and zero Gemini calls. The MP4 is `test-output/wh-v1-pipeline-e2e-20261024-9ea54b62/generated/students/STU_000001/lessons/LES_000001/final_video.mp4`. A fresh FFprobe and full FFmpeg decode were run during this audit; the file exists (411,521 bytes), FFprobe reports the above streams and 13.801771 s container duration, and full decode exited 0. This does not prove live Gemini planning or browser playback. The report states narration was not audibly reviewed and educational accuracy was not human-reviewed. |
| API-triggered video job and status polling | **Implemented but unverified in a real browser** | `backend/api/videos.py` registers the job and in-process FastAPI `BackgroundTasks` worker, exposes `GET /generation-jobs/{generation_job_id}`, and protects status by student ownership. The UI uses sequential bounded polling (120 polls × 2.5 seconds), stops at `COMPLETED`/`FAILED`, displays server progress, and supports reconnecting to an active job. BackgroundTasks are process-local, not a durable queue; the docs already describe this limitation. |
| Completed MP4 serving, browser player, and subtitle download | **Implemented but unverified in a real browser** | `GET /lessons/{lesson_id}/video/media` and `/subtitles` in `backend/api/videos.py` serve only a verified completed plan-owned asset and synchronized SRT. `frontend/src/pages/VideoPage.jsx` renders the protected same-origin MP4 route and a subtitle download link only after `COMPLETED`; `frontend/src/api/client.js` uses `credentials: "include"`. Unit tests verify route construction and conditional player display. No actual browser playback or subtitle download was exercised. |
| Assessments, results, and mastery evidence | **Automated verification passed; live provider blocked; browser unverified** | `backend/services/assessment_service.py` uses the deterministic `backend/assessment/evaluator.py`; successful completed submissions commit answers, results, history, concept Knowledge updates, and `KNOWLEDGE_UPDATED` history in one SQLite write transaction. Distinct repeat attempts are preserved; duplicate submission is rejected and cannot apply evidence twice. Global lesson assessments continue to require an explicit level. Focused and full backend results below pass. A live assessment request reached Gemini but returned HTTP 504, so no real assessment, result, or mastery was generated in that run. |
| Knowledge graph, mastery updates, and retrieval | **Automated verification passed; browser unverified** | `backend/knowledge/concept_graph.py`, `backend/knowledge/mastery_engine.py`, `backend/services/knowledge_service.py`, `backend/schemas/knowledge.py`, and `backend/api/knowledge.py` provide prerequisite traversal, deterministic mastery updates, and authenticated graph/list retrieval; `backend/main.py` registers the router. The graph includes global lessons and only the authenticated student's own private lessons and knowledge. Missing Knowledge rows are graph-only `NO_EVIDENCE`, distinct from persisted `UNKNOWN`. Assessment completion applies canonical evaluator evidence atomically. `frontend/src/pages/KnowledgePage.jsx` and `/app/knowledge` provide graph/mastery UI. Focused suites and full backend/frontend verification passed below; no real browser journey was performed. |
| Recommendations | **Implemented and automated-test verified; browser unverified** | `backend/knowledge/recommendation_engine.py` derives deterministic candidates from persisted Knowledge, attempts, prerequisite relationships, lesson mappings, and owned/shared path context. `backend/services/recommendation_service.py` persists pending candidates and history events atomically and checks ownership on completion. `GET /students/{student_id}/recommendations` and `POST /recommendations/{recommendation_id}/complete` are registered. The React page is `/app/recommendations`; API and UI tests cover explanations, idempotent pending reuse, ownership, completion, navigation, empty/loading/error states. A GET may materialize records as documented; no Gemini call occurs. No real browser journey was run. |
| Lesson progress tracking | **Verified by isolated API tests; browser unverified** | `backend/api/progress.py` registers authenticated `GET /students/{student_id}/progress`, `GET /students/{student_id}/lessons/{lesson_id}/progress`, and `PUT` for the latter. `backend/services/progress_service.py` derives completion from persisted COMPLETED assessment attempts; optional video completion requires a final-validated COMPLETED job, and playback-ended events are accepted only for such a job. Aggregate lesson totals include global lessons and only the current student's lessons. Client status/percentage cannot create completion. `tests/backend/test_progress_history.py` covers no activity, assessment evidence, in-progress attempts, video gating/idempotency, authentication, and cross-student access. No browser journey was run. |
| Learning history retrieval | **Verified by isolated API tests; browser unverified** | `backend/api/history.py` registers `GET /students/{student_id}/history`; `backend/services/history_service.py` reads only persisted events for the authenticated student and returns bounded pages (`limit` 1–100, default 20) ordered newest first with a stable history-ID tie-break. It does not synthesize events. `tests/backend/test_progress_history.py` verifies empty results, event outcome data, ordering, pagination, invalid pagination, authentication, and student isolation. No browser journey was run. |
| Dashboard summary | **Implemented and automated-test verified; browser unverified** | `GET /students/{student_id}/dashboard` is registered in `backend/api/dashboard.py`; `backend/services/dashboard_service.py` reuses Progress/History and aggregates available active shared curriculum and owned paths, attempts, Knowledge, and recommendation rows. `frontend/src/pages/DashboardPage.jsx` at `/app/dashboard` shows progress, path/course summaries, recent persisted activity, Knowledge counts, recommendations, and the saved-lesson library with loading/error/empty/retry states. Required path-item rows and completed assessment attempts define per-path/course totals; overall progress retains the existing Progress Service denominator. No enrollment table or schema change was introduced. Isolated API tests pass; browser remains unverified. |
| Frontend authentication, curriculum, lesson generation, video, assessment, knowledge, progress, history, dashboard, and recommendations UI | **Automated verification passed; browser/provider unverified** | The app includes `/app/lessons/new` alongside `/app/dashboard`, `/app/recommendations`, `/app/progress`, `/app/history`, and existing learning routes. The lesson form and dashboard/recommendation pages use the shared session-aware API client and expose loading, empty, error/retry, and completion feedback. Tests verify request wiring, persisted lesson navigation, explanations, destinations, API error states, and recommendation completion. No real browser journey or live Gemini request was run for this milestone. |
| API/data/module/documentation consistency | **Partial** | Progress/history contracts and implementation were reconciled in this milestone. Unrelated discrepancies remain: an early video API inventory lists unregistered `GET /lessons/{lesson_id}/video-plan`, and some video documentation still describes implemented status/media/subtitle routes as deferred. These are outside this milestone. The settings and Gemini credential configuration now consistently document project-root `.env` loading. |

## Verification performed in this audit

### Backend startup and dependency repair (2026-10-29)

- The intended interpreter is `.venv-video` Python 3.12.10. Added `uvicorn>=0.30,<1` and `manim>=0.19,<0.20` to root requirements. Uvicorn 0.54.0 was installed into `.venv-video`; Manim 0.19.2 and the other declared requirements were already satisfied. `pip check` reported no broken requirements, and `pip install --dry-run -r requirements.txt` found all declared requirements satisfied.
- Importing `backend.main:app` with dotenv loading disabled succeeded and did not create the configured database. A controlled server launch used `PYTHON_DOTENV_DISABLED=1`, temporary `WH_DATABASE_PATH`/`WH_GENERATED_ROOT`, and `.\.venv-video\Scripts\python.exe -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`. Uvicorn reported application startup complete; `GET /openapi.json` returned HTTP 200 with title `WH`.
- The lifespan initialized only the isolated temporary SQLite database. The server was stopped and the temporary database/output folder removed; the normal database and generated-media root were not used. No Gemini request was made.
- Focused `test_auth.py` — **8 passed**; `test_phase3_curriculum.py` — **5 passed**. Full backend suite — **284 passed, 1 skipped, 0 failed** (`Ran 284 tests in 147.766s`; exit code 0). The skipped case is the existing opt-in real-render test. Tests disabled dotenv and used the Windows selector event-loop policy. A sandbox-only auth attempt could not open its temporary SQLite fixture; rerunning outside the sandbox completed successfully.
- Frontend tests/build were not run because no frontend source, API contract, or frontend dependency changed.

### Backend

Command:

```powershell
.\.venv-video\Scripts\python.exe -B -c "import asyncio, dotenv, unittest; dotenv.load_dotenv=lambda *args, **kwargs: False; asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy()); suite=unittest.defaultTestLoader.discover('tests/backend'); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"
```

Historical backend results: **251 passed, 1 skipped**, then **262 passed, 1 skipped** during the earlier assessment/results milestone. Both are superseded by the final knowledge/mastery verification recorded below. The skipped case is the opt-in real Manim/FFmpeg preview smoke test. These runs used the Windows selector-loop workaround and disabled dotenv loading; provider behavior was mocked/faked, and no API call was made.

### Earlier assessment/results milestone verification (2026-10-26; superseded)

- `.\.venv-video\Scripts\python.exe -B -c "import asyncio, dotenv, unittest; dotenv.load_dotenv=lambda *args, **kwargs: False; asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy()); suite=unittest.defaultTestLoader.discover('tests/backend', pattern='test_assessments.py'); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"` — **11 passed, 0 failed**. The tests use an isolated temporary SQLite database. Question-provider responses are mocked.
- Full backend suite using the command above — **262 passed, 1 skipped, 0 failed** (`Ran 262 tests`, `OK (skipped=1)`). The later knowledge/mastery run below is the current full-suite result.

### Frontend

- Previous assessment milestone: `npm test -- --reporter=verbose` — 7 files, 17 tests (historical).
- Current milestone: `npm test -- --reporter=verbose` — **9 test files, 22 tests passed**.
- Current milestone: `npm run build` — **passed**, Vite transformed 72 modules.
- No frontend type-check script is defined in `frontend/package.json`, so no separate type check was available.

These frontend tests mock API responses. They do not prove a browser session, live backend connectivity, actual MP4 playback, or live subtitle download.

### Knowledge graph and mastery milestone (2026-10-26)

- `test_knowledge.py` mastery/schema tests — **4 passed**.
- Smallest isolated knowledge API check, `KnowledgeGraphApiTests.test_graph_read_requires_session_and_does_not_create_relationships` — **1 passed**. It verified authenticated graph retrieval, logout/401 behavior, and that graph reads do not create lesson/concept relationships.
- `test_knowledge.py` complete focused suite — **7 passed** (authenticated graph, global and own lessons, cross-student isolation, relationship constraints, prerequisite traversal, no-write GET, and mastery persistence/schema).
- `test_assessments.py` focused suite — **12 passed** (global-level assessment, transactional mastery, repeat attempts, duplicate submission, rollback, and invalid submissions).
- Final full backend suite, rerun after the final source/test changes — **270 passed, 1 skipped, 0 failed** (`Ran 270 tests in 152.498s`; exit code 0). The skipped test is the existing opt-in rendering test.
- Existing Knowledge schema is sufficient; no migration was added. Disposable SQLite schema checks confirmed its unique student/concept key and score/status constraints.
- Backend async tests require the Windows selector-event-loop workaround in this environment. A faulthandler trace showed the sandbox stall occurs in Python's Windows selector loop while creating the socketpair self-pipe, before `asyncSetUp`; the selector workaround completed the suites. `.env` loading was disabled for the runs.
- Frontend `npm test -- --reporter=verbose` — **9 files, 22 tests passed**; `npm run build` — **passed**, Vite transformed 72 modules. No type-check script is declared. These are frontend automated checks, not browser evidence.
- No Gemini request or real browser journey was performed during the earlier automated test runs. The later integrated check below made one live assessment request; it failed at the provider and did not complete the user journey.

### Multiple Gemini key failover implementation (2026-10-26)

- `.\.venv-video\Scripts\python.exe -B -c "import dotenv, unittest; dotenv.load_dotenv=lambda *args, **kwargs: False; suite=unittest.defaultTestLoader.discover('tests/backend', pattern='test_gemini_client.py'); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"` — **14 passed, 0 failed**.
- `.\.venv-video\Scripts\python.exe -B -c "import dotenv, unittest; dotenv.load_dotenv=lambda *args, **kwargs: False; suite=unittest.defaultTestLoader.discover('tests/backend', pattern='test_gemini_schema_compat.py'); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"` — **1 passed, 0 failed**.
- `.\.venv-video\Scripts\python.exe -B -c "import asyncio, dotenv, unittest; dotenv.load_dotenv=lambda *args, **kwargs: False; asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy()); suite=unittest.defaultTestLoader.discover('tests/backend', pattern='test_phase4_lesson_generation.py'); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"` — **20 passed, 0 failed**.
- `.\.venv-video\Scripts\python.exe -B -c "import asyncio, dotenv, unittest; dotenv.load_dotenv=lambda *args, **kwargs: False; asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy()); suite=unittest.defaultTestLoader.discover('tests/backend', pattern='test_assessments.py'); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"` — **12 passed, 0 failed**.
- Full suite command documented under **Backend** above — **284 passed, 1 skipped, 0 failed** (`Ran 284 tests in 144.186s`; exit code 0). This run used `.venv-video`, disabled dotenv loading before discovery, and set `WindowsSelectorEventLoopPolicy`. The skipped case is the existing opt-in real rendering test.
- All provider behavior in these tests was mocked. No Gemini request, API key inspection, or `.env` read/display was performed. A first full-suite attempt in the sandbox was interrupted without a summary; the completed outside-sandbox run above is the verification result.

### Progress and learning history milestone (2026-10-29)

- Focused progress/history API suite: `.\.venv-video\Scripts\python.exe -B -m unittest discover -s tests/backend -p test_progress_history.py -v` — **7 passed, 0 failed** (`Ran 7 tests in 23.746s`; exit code 0). Tests use isolated temporary SQLite databases and authenticated test sessions.
- Full backend suite, with dotenv loading disabled and the Windows selector event-loop workaround — **291 passed, 1 skipped, 0 failed** (`Ran 291 tests in 117.847s`; exit code 0). This supersedes the earlier full-suite totals above. The skipped test is the opt-in real Manim/FFmpeg preview test.
- `npm test` — **11 files and 29 tests passed** (exit code 0). `npm run build` — **passed**, Vite transformed 82 modules (exit code 0). Frontend tests mock API results; the build is not browser evidence.
- No dedicated frontend type-check script was run. No Gemini calls, real TTS/rendering, or browser journey were performed for this milestone. No migration was introduced; backend test records used isolated databases.

### Existing real-media evidence

The isolated `wh-v1-pipeline-e2e-20261024-9ea54b62` report records a real completed manual-plan media pipeline with no Gemini API call. During this audit the reported MP4 was freshly checked: it exists at 411,521 bytes; FFprobe reports H.264 video at 1280×720, 30/1 FPS, `yuv420p`, AAC audio at 48 kHz stereo, and 13.801771 seconds; full FFmpeg decode returned exit code 0. The report's own flags are `narration_audibly_reviewed = false` and `educational_accuracy_human_reviewed = false`. Its generated video was not played in a browser during this audit.

## Browser and real-provider verification

No real browser journey was completed. The available Codex browser surface reported `Local browser use is disabled in Work settings`; frontend dependencies also contain no Playwright or Puppeteer browser automation package. I did not enter credentials or touch the normal database. This means browser login, navigation, job polling, MP4 playback, and subtitle download remain unverified.

The integrated check below made one fresh Gemini assessment request. It returned HTTP 504 `DEADLINE_EXCEEDED`, so real Gemini assessment generation did not succeed. No Gemini lesson-generation or video-planning request was made; neither is verified.

### Reproducible manual browser journey

After the owner manually enters a disposable account in the local browser (do not use the normal database), run the backend in one PowerShell window from the project root:

```powershell
$env:WH_DATABASE_PATH = "$PWD\test-output\wh-manual-browser\wh.db"
$env:WH_GENERATED_ROOT = "$PWD\test-output\wh-manual-browser\generated"
.\.venv-video\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

The backend reads its existing root `.env` configuration internally; do not display the file or key. In a second PowerShell window:

```powershell
Set-Location frontend
npm run dev
```

Open `http://127.0.0.1:5173`, register a throwaway student in the isolated database, browse **Data Structures → Introduction to Data Structures (LES_000001)**, choose assessment level 1, and prepare the five-question assessment. If Gemini responds successfully, complete the questions, inspect Results, then open Knowledge and confirm the new concept evidence. The curated lesson-content source covers only this lesson/level. Provider failures must be reported as failures, not replaced with mocks.

The browser login/registration portion must be performed by the owner while local browser use is disabled. The frontend development server can be started, but this agent cannot automate or inspect a browser session in the current Work settings.

### Integrated application check (2026-10-26)

- Started the frontend with `npm run dev -- --port 5173`; the Vite page returned HTTP 200. No browser rendered or interacted with it.
- The backend command `.\.venv-video\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000` could not start because `.venv-video` lacked Uvicorn at the time; the dependency was added and startup verified in the 2026-10-29 section above.
- To continue non-browser checks, invoked the real FastAPI app in-process using `httpx.ASGITransport`, without mocking routes or services, and an isolated database/output root at `test-output/wh-browser-integration-85469fbec4084cd7b2a8db4b1aa8e0b8/`. The throwaway account registered successfully (`201`, `STU_000001`), login returned `200` and set `wh_session`, and `GET /students/me`, the student's lesson-list API, courses, learning path, and `GET /lessons/LES_000001` returned `200`.
- The global lesson had no persisted level or lesson JSON, so the assessment request explicitly supplied level 1 as required. The actual assessment endpoint invoked the configured Gemini client using model `gemini-3.8-flash`; the provider returned HTTP 504 `DEADLINE_EXCEEDED` (the SDK logged a retry, which also returned 504). WH returned HTTP 502 `AI_GENERATION_FAILED`. This is a live provider attempt, not a mocked result, and no further attempt was made.
- A read-only count check of the isolated database after failure found zero assessments, questions, attempts, Knowledge rows, history rows, and lesson-concept mappings. The failed assessment operation left no partial assessment state. Results and knowledge retrieval were therefore not reached in this integrated run; their automated tests remain the evidence for those paths.
- The backend and Vite processes started for this check were stopped. No application code or dependency was changed in this integration check. The `.env` file was not manually opened or displayed; application settings handled configuration internally, and no key or credential appeared in output.

## Gaps and dependencies

1. **Browser/live demo** — requires local browser use to be enabled or an approved browser automation environment. Uvicorn startup has since been verified; next, exercise login → dashboard → course → lesson → assessment → results → knowledge using a disposable account and isolated data. The actual assessment endpoint reached Gemini but received HTTP 504; a later successful provider request is required to complete that journey. Keep the normal `wh.db`, ID counters, and `generated/` isolated.
2. **Global curriculum teaching content** — author and validate curated content for the intended lesson/level combinations in `data/global_lesson_content.json`; current coverage is one entry. Do not infer levels or claim all curriculum lessons are video-ready.
3. **Frontend lesson creation** — the supported `/lessons/generate` workflow is now exposed at `/app/lessons/new` and linked from navigation and the dashboard. Automated form/API coverage passes; live Gemini generation and browser behavior remain unverified.
4. **Knowledge/mastery** — implemented and automated-test verified in this milestone. A real browser assessment-to-knowledge journey remains unverified. Never treat lesson/video viewing as mastery evidence.
5. **Browser verification** — exercise dashboard, recommendation completion, lesson navigation, and the existing learning journey in a real browser with isolated data. Automated frontend/API tests are not browser evidence.
6. **Global lesson content coverage** — expand curated global lesson coverage only with explicit levels and validated content. The student-owned lesson-generation UI is now implemented, but provider and browser behavior remain unverified.
7. **Documentation/API inventory reconciliation** — resolve the documented but unregistered `GET /lessons/{lesson_id}/video-plan` discrepancy and remaining route/document mismatches.
8. **Video human review** — verify browser playback, SRT download, narration audibility, subtitle visibility/readability, and educational accuracy.

## Recommended implementation order

1. Run an isolated real-browser journey for the dashboard and recommendations, then continue through lesson → assessment → results → knowledge/progress/history.
2. Expand curated global lesson content coverage with explicit levels and canonical validation.
3. Reconcile remaining API/module documentation with registered routers, including the deferred video-plan-route discrepancy.
4. Perform a human-assisted isolated video browser review with media playback and subtitle download.
5. Repeat the real Gemini generation journey only when provider availability permits; keep provider failover, quota, and output quality unverified until evidence is obtained.

## Live-demonstration risks

- The configured Gemini model is `gemini-3.8-flash`; the live assessment request returned HTTP 504 `DEADLINE_EXCEEDED`. Lesson/video generation with Gemini was not tested, and a successful provider response remains a live-demo prerequisite.
- Only one global lesson/level is covered by curated content, and that global structural lesson's database row remains content-empty by design.
- FastAPI `BackgroundTasks` are in-process, not durable; interruption may leave an active job without automatic rescheduling.
- Browser playback, cookie behavior in a real browser, actual SRT download, and human media quality remain unverified.
- Assessment/results/mastery/progress/history/dashboard/recommendation behavior has isolated automated backend and frontend test coverage, but live Gemini lesson/assessment generation and a real-browser run remain unverified.

### Student-owned lesson-generation UI milestone (2026-10-29)

The existing student-owned generation endpoint is now reachable through the authenticated React application at `/app/lessons/new`, linked from the application navigation and dashboard. The form uses the existing `lessonApi.generateLesson()` request fields, sends no student ID, disables duplicate submission while pending, and opens the persisted lesson returned by the API. It permits manual retry only for explicit provider/content-validation failures. Network, persistence, and other ambiguous server errors block immediate resubmission and direct the student to the dashboard's actual Saved Lessons list. No API or database contract changed.

- Focused frontend regression command: `npm test -- --reporter=verbose src/pages/CreateLessonPage.test.jsx src/api/lessonApi.test.js src/pages/DashboardPage.test.jsx` — **3 files, 11 tests passed**, exit code 0. Coverage includes exact request shape, route/navigation to the persisted lesson, explicit provider-error retry, ambiguous failure handling, duplicate-click protection, expired-session recovery, and the dashboard entry point.
- Focused Phase 4 lesson-generation backend suite: `.venv-video` Python, dotenv disabled before discovery, Windows selector loop policy — **20 passed, 0 failed/errors**, exit code 0. Gemini behavior is mocked; this verifies existing backend behavior, not live provider availability.
- Focused Gemini client/schema suites: **15 passed, 0 failed/errors**. Focused video worker/API suites: **49 passed, 0 failed/errors**. These establish regressions in existing pipeline/provider boundaries; they do not execute real Gemini or render media.
- Full backend suite: `.venv-video` Python with dotenv loading disabled, `PYTHONDONTWRITEBYTECODE=1`, and `WindowsSelectorEventLoopPolicy` — **297 tests, 296 passed, 1 skipped, 0 failed/errors**, exit code 0. The skipped case is the existing opt-in real-render test.
- Full frontend suite: `npm test -- --reporter=verbose` — **15 test files, 44 tests passed**, exit code 0. Existing React Router v7 future-flag warnings were emitted; no test failed.
- Production build: `npm run build` — **passed**, Vite transformed 97 modules, exit code 0. `frontend/dist` was refreshed by the build. No standalone type-check script is declared in `frontend/package.json`; frontend source syntax was processed by Vitest/Vite.
- No real browser journey or live Gemini lesson generation was performed. The feature is implemented and automated-test verified, while provider/browser behavior remains unverified.
- The full automated backend suite passes, but that does not establish live-provider behavior or completeness of features whose modules are empty.

### Groq-first lesson-provider migration (2026-10-30)

`backend/ai/lesson_generator.py` now tries Groq first and retains Gemini as an eligible lesson fallback. Five optional Groq key slots are loaded from the existing settings mechanism; unique nonblank values are attempted in deterministic slot order. The Groq `httpx` client applies bounded transient handling, preserves only sanitized typed error metadata, and uses the same JSON-object request mode. Authentication failures are not repeated with the same key; account/rate-limit/model/invalid-request errors do not rotate keys. Retry-After is bounded, and schema/semantic validation remains separate from transport classification. Invalid Groq output may use the Gemini fallback; both results are checked against the existing `GeminiLessonContent` schema and topic/level alignment rules. No SDK/dependency, model/schema, API, database, authentication, or frontend contract was added. `.env.example` contains empty credential placeholders only. Gemini's existing video-planning role is unchanged.

Groq's current official documentation lists `openai/gpt-oss-120b` as a production model and advertises JSON Object Mode for it. The client uses the documented OpenAI-compatible chat-completions path and bounded request behavior. This documentation check does not establish account access, quota, or live service availability.

- `.venv-video` focused Groq HTTP client/configuration tests: `python.exe -B -m unittest discover -s tests/backend -p test_groq_client.py -v` — **19 passed**, exit 0. Provider responses were mocked.
- Focused provider routing tests: `python.exe -B -m unittest discover -s tests/backend -p test_lesson_provider_fallback.py -v` — **9 passed**, exit 0. Both providers were mocked.
- Focused Gemini client regression: dotenv disabled and Windows selector policy — `test_gemini_client.py`, **24 passed**, exit 0. Requests were mocked.
- Phase 4 route/persistence suite: dotenv disabled and selector policy, **22 discovered**, but stalled at `test_all_four_lesson_arrays_accept_empty_and_json_compatible_values` before `asyncSetUp()` completed; run interrupted with no test summary.
- Full backend suite: dotenv disabled, `.venv-video`, selector policy, `PYTHONDONTWRITEBYTECODE=1` — **335 discovered**. Two synchronous assessment-evaluator tests passed; it stalled at `test_assessment_generation_hides_answers_and_reuses_existing_assessment` while Python initialized the Windows asyncio self-pipe (`socket._fallback_socketpair()` blocked in `socket.accept()`) before async setup. A 25-second faulthandler traceback confirmed the location; run was stopped without a final suite summary. This is not a pass.
- Frontend: `npm test -- --reporter=dot` — **15 files, 44 tests passed**. `npm run build` — **passed**, Vite transformed 97 modules.
- One live non-persisting lesson-generation call used the configured Groq-first service path with model `openai/gpt-oss-120b`; only Groq slot 1 was populated in effective settings (slot values were never displayed). Groq returned successfully in **3.25 seconds**; the canonical generator returned a lesson, so schema, topic/level semantic, and JSON-compatibility validation succeeded. Gemini was not called. The temporary harness then hit a Windows console UnicodeEncodeError while printing the generated lesson; therefore content completeness/usefulness was not manually assessed. The harness was created under the OS temporary directory and removed in a `finally` block. Direct `generate_lesson_content()` does not persist lessons/history/assets or invoke video generation; no database or generated files were created by this diagnostic.

## Completion decision

**WH V1 is not complete.** Core local authentication, course/path browsing, backend lesson generation logic, and the manual-plan video pipeline have substantial implementation and test coverage. A real browser journey with a fresh Gemini request and actual playback has not been verified, and several documented V1 feature areas are missing or partial.

## Repository and preservation notes

- The current repository has no `.git` directory, so a Git-based working-tree diff or clean/dirty baseline is unavailable.
- The root `.gitignore` covers `.env`, Python environments/caches, and bytecode, but does not currently ignore `frontend/node_modules/` or `frontend/dist/`. These generated frontend directories are present; the production build refreshed `dist` during this assessment milestone.
- Assessment/knowledge source, tests, and documentation were changed for the earlier milestones; the frontend production build refreshed `dist`. This audit started the Vite dev server and ran the real FastAPI app in-process; the server processes were stopped afterward. Integration data and ID counters were confined to `test-output/wh-browser-integration-85469fbec4084cd7b2a8db4b1aa8e0b8/`. The normal database, normal generated-media root, `.env` contents, credentials, and normal ID counters were not used or modified.

### Aggregate dashboard and recommendation verification (2026-10-29)

The current implementation was inspected in the backend repositories, recommendation engine/service, dashboard service, API routers, response schemas, frontend pages/hooks/API clients, and the ten interconnected contract documents. The worktree has no `.git` directory. The dashboard and recommendation routes are registered once in `backend/main.py`; no duplicate dashboard/recommendation route was found. No model, database schema, migration, or configuration change was needed. The response envelopes and route fields agree with the API/data/module documentation. A duplicate dashboard/no-enrollment paragraph in `DATABASE_SCHEMA.md` and duplicate sentence in the dashboard API contract were removed; no behavior changed.

- Focused backend dashboard/recommendation suite: 6 passed, 0 failed, 0 errors (`Ran 6 tests in 24.578s`, exit code 0). It used the `.venv-video` Python 3.12.10 interpreter, isolated temporary SQLite databases, dotenv disabled before discovery, and `WindowsSelectorEventLoopPolicy`.
- Full backend suite: 297 passed, 1 skipped, 0 failed, 0 errors (`Ran 297 tests in 195.257s`, exit code 0). The skipped test is the existing opt-in real-render preview test. The suite used `.venv-video`, disabled dotenv loading before test discovery, set `PYTHONDONTWRITEBYTECODE=1`, and used `WindowsSelectorEventLoopPolicy`.
- Full frontend suite: 13 test files and 37 tests passed, exit code 0 (`npm test -- --reporter=verbose`). React Router emitted its existing v7 future-flag warnings; no test failed.
- Production frontend build: passed (`npm run build`), Vite transformed 95 modules. `frontend/dist` was refreshed by the build. No type-check script is declared in `frontend/package.json`.

These are automated tests and build evidence, not browser evidence. A real browser journey was not run: this environment has no available browser interaction tool, and `frontend/package.json` does not declare Playwright or Puppeteer. Authentication in a browser, dashboard rendering against a live backend, recommendation navigation/completion, and browser console/network behavior remain unverified. No Gemini calls were made. The normal database, generated assets, credentials, `.env`, and normal ID counters were not inspected or modified during these checks; test IDs/counters were scoped to temporary test databases.

### Curriculum-to-student lesson personalization (2026-11-03)

The curriculum lesson page now keeps shared curriculum rows structural and asks the authenticated student to select level 1, 2, or 3 when theory is absent. `POST /curriculum-lessons/{curriculum_lesson_id}/personalize` reuses a valid derivative for the same student/source/level or creates a private generated lesson with canonical concept mappings and one `LESSON_CREATED` event. `Lesson.source_curriculum_lesson_id` is a nullable self-FK; a partial unique index enforces one derivative per student/source/level. Existing global and ad-hoc lessons retain NULL provenance. `learning_path_id` is not repurposed.

Assessment/video entry points use the derivative lesson ID. Persisted assessment completion projects through a validated owner/source link to the source curriculum item for progress, dashboard, and recommendation ordering; multiple level variants count once, and opening a lesson does not create progress. The current generator has no RAG/search integration: it uses exact curated content when available and otherwise the existing configured lesson generator.

- Migration tests plus legacy lesson migration regression: **8 passed**. An isolated copy of `wh.db` was migrated twice: 20 table row counts were preserved (the source copy contained 0 total rows), the source column and partial unique index were present, and `foreign_key_check` was clean. The copy was removed. No migration was run on the normal database.
- Focused personalization service suite: **9 passed**. It covers validation/reuse/variants, source immutability, curated content, assessment/video service entry, transaction rollback, duplicate concurrency, and progress/dashboard projection.
- Personalization API test module: **9 discovered, incomplete**. A bounded single-test run stalled before async setup in Python 3.12 `WindowsSelectorEventLoop` self-pipe creation (`socket._fallback_socketpair()` blocked in `socket.accept()`); faulthandler captured the stack and the process was interrupted. This is an execution-environment blocker, not evidence about route execution. The complete backend suite was not run after this blocker; its current result is unknown.
- Frontend suite: `npm test -- --reporter=verbose` — **16 files, 48 tests passed**, exit 0. It first exposed that personalization errors removed the form; the page was fixed to keep the source lesson and retry control visible. A level-switch test fixture was corrected to return the alternate derivative on its navigation GET.
- Frontend build: `npm run build` — passed; Vite transformed 97 modules.

No live Groq/Gemini request, lesson persistence in the normal database, video/media generation, or browser journey was performed. Personalization is implemented and synchronous service/migration/frontend verified; async API integration and full backend regression remain unverified until run in an ordinary Windows PowerShell environment where asyncio socket-pair initialization completes.
