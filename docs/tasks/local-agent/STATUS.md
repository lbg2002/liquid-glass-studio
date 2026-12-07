# Status
2.7 candidate: direct Gio + integration first tranche implemented; CI pending at commit creation. Native Rust, automatic DSH profile registration and live client tests pending. No remote bridge.

Follow-up: on-demand stdio handshake probe in UI and CLI; compatibility guard for custom home paths; direct versus CLI fixture benchmark added. Host-specific live tests and power measurements remain pending.

2.8 first tranche: managed runtime setup, explicit stdio ZCode schema, blocked disabled feature, worker-local parser reuse, active/retained capacity split, MCP-first Skill. Candidate CI pending. Rust and real desktop host/power tests remain open.

2.8 follow-up: bounded audit write coalescing, runtime installer success/failure simulation and real stdio process idle resource benchmark. Final CI pending; no assertion of actual desktop energy savings or Rust implementation.

2.8 final CI passed (47798492093): direct P95 0.764 ms; MCP idle RSS 64.84 MiB, CPU 0% over 5.01s. 2.9 candidate adds presentation-only aggregation, checklist, unknown progress, quiet renewal deduplication and scoped exit cleanup. Native lighter MCP remains open because Python RSS exceeds target. Hooks and actual DSH integration remain open; real GNOME and power acceptance blocked.

2.9 follow-up adds checklist JSON schema and isolated D-Bus quiet-renewal regression, pending CI.

2.9 final CI 47799751371 passed: P95 .897 ms, RSS 64.62 MiB. 2.9.1 adds experimental stdio-only MCP Lite with shared SDK policy, bounded framing and real official-client comparisons. Not default; no Rust or live host acceptance yet.

2.9.1 follow-up: passive Codex/ZCode lifecycle hook adapter, explicit hooks scope, plan command and bounded private correlation state. DSH host hooks/automatic registration remain blocked on actual profile validation. No host configuration overwritten; fixture tests and CI pending.

Follow-up: isolated actual hook D-Bus test, lazy integration import for MCP startup, PSS reporting in resource comparison. Await final CI; keep official MCP default.

2.9.1 final CI 47800975721 passed, standard PSS 50.52 MiB / lite 19.39 MiB; P95 .876 ms. 2.9.2 candidate: explicit Lite mode and bounded local probe, reversible Codex/ZCode hook registration. Host-specific and desktop acceptance pending; native Rust and DSH automatic profile remain open.

2.9.2 follow-up: validate installed Skill and actual registered config before probe; SDK-free smoke test for all three generated local integrations against isolated D-Bus. Does not verify host loading or DSH active profile. CI pending.

2.9.2 final CI passed (47811298690). 2.9.3 adds optional event-driven long task renewal and owner-only stable release check/stage, explicit offline checkout switch and rollback. No stable release currently; local test fixture only. Real GNOME update acceptance pending.

Follow-up: actual temporary Git repository staging/apply/rollback regression, dirty worktree refusal, schema compilation failure rollback, exact reviewed tag and no ignored-file overwrite. No actual published release or live GNOME update test.

2.9.3 final CI 47812460751 passed. 3.0 release candidate adds graphical explicit switch/rollback helper, separate maintenance lock, pinned rollback refs, release packaging and CI-gated publication on main. Owner requests release for live acceptance. Native Rust, fully automatic DSH, live GNOME and long power benchmarks remain open; not represented as passed.

3.0.1 diagnostic candidate: system Python CLI shebang, sanitized error classification, Shell activity exception stack, disposal guards and explicit ScrollView child attachment; reported actual GNOME 50 notify failure not yet reproduced. CI and owner desktop retest required before publication.

3.0.1: owner's live notify/progress/weather/view passed after full GNOME logout/login and API 1.2; choice failed on original desktop. New strict options schema, three Chinese choice roundtrip on isolated D-Bus fixture (simulated click only), separate native action containers, opt-in migration for Hooks, dated NMC station table parser and diagnostics. Actual desktop choice and actual live forecast fetch after update require owner retest.

Owner verified choice card displays and can be selected on GNOME desktop (2026-12-07). 3.0.2 visual-only polish: compact native header and choice layout, separate close control, adaptive bounds. Retest live geometry and selection; isolated CI does not establish visual fidelity.
