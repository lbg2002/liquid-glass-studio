# Liquid Shell 2.1 candidate
This branch keeps the existing card actors, lens/backdrop shaders, media controls, native notification actions, app rules, D-Bus APIs and Drop Hub. The new idle presentation is a view-only fallback, not an activity.
 
Defaults: fish idle, hover expansion, spring-style 300 ms animation, weather auto source and 15-minute refresh. The weather provider uses Open-Meteo with a configured location and existing wttr.in IP lookup for empty city; auto mode falls back to wttr.in. Open-Meteo conditions are model-derived, not official severe-weather warnings. Existing wttr.in warnings remain available in wttr mode. Set weather source to wttr.in if that feature is required. No precise desktop location permission is requested.
 
## Required validation before release
- All existing tests, strict schemas, JS and Python syntax checks, packaging.
- GNOME Shell 50 Wayland: no activity, first eligible toast, successive/grouped notifications, notification DND and muted/pinned rules, auto collapse, rapidly entering/leaving, wheel volume, middle/right click, media scrubbing, quick reply and tools, Escape, clicking another app, lock/unlock, overview, sleep/wake, disable/re-enable.
- Check the original glass lens/refraction and shadow visually, including low-power CSS and dual-monitor positions.
- Weather: offline startup, restoration, retries, repeated intervals, city changes while requesting, explicit and auto sources, invalid city, retained cached results and disabled feature.
- Measure idle resource use, reduced motion, pause when unmapped/locked; verify no duplicate timeouts or stale callbacks.
 
Status: desktop integration and weather network benchmarks are not run in the connector environment. Do not mark the candidate as stable before these checks.

## CI notes
The first CI run passed strict schema, JS/Python syntax, island logic, banner guard, power policy, settings bridge and CLI tests. The Drop Hub GTK test crashed in the headless environment; rerun the same test under Xvfb and an isolated session bus, without removing or weakening assertions.

The Xvfb rerun also crashed in the existing Drop Hub `_accept()` call to `union_deserialize_gtypes()` (GTK 4.14/PyGObject). Replace the consuming boxed-type operation with explicit MIME/native GType matching and retain the raw/portal/image priority. Keep the original assertions and add portal/image acceptance tests. The GTK 4.14 fix still needs GNOME 50 Wayland live drag/drop validation.

## RC2 feedback
Original colored SVG whale (no external asset or trademark copy), 10 Hz position updates, 46-second default continuous clipped path, reduced-motion/power-policy static fallback. Weather icon uses condition-dependent color without face. Signature with color and weight controls. Overlay visibility initialized before mapping, single deferred reveal with cancellation token, bounded opacity, preserved ongoing toast transitions and hover grace. Existing glass effects untouched. Desktop flicker and power still require live GNOME 50 confirmation.

## 2.2 candidate
NMC JSON schema based on public website interface descriptions; live access from development environment blocked. Tests use synthetic fixtures. Check real NMC Shanghai Minhang endpoint, ambiguous districts, location and source, hourly supplement, missing solar fields, weather hover, new notification while hovering, glass, compact width and GPU on GNOME 50. No stable release until verified.

Native weather tool glass uses the existing LiquidBackdropGlassEffect only while the weather tool is visible, with the original CSS fallback when unsupported or power-limited. Custom symbolic sunrise/sunset assets; no continuously animated weather color. Test actual desktop geometry/contrast and shader lifecycle before release.

## 2.2 RC2
User live screenshot confirmed NMC current temperatures and solar data, but condition text was '-'. Map NMC img codes when info absent, use neutral icon when both missing, and never trigger warning for placeholders. Both settings interfaces support on-demand province/station list, explicit station codes and async timeouts; real district picker and condition data still need desktop testing. Reference: https://git.nite07.com/nite/skills/src/branch/main/china-weather-query/references/nmc-api.md

## 2.2 RC3
User screenshot confirms district and seven-day data. Hourly tab was disabled without data and explicit NMC skipped supplemental sources. Add same-station HTML table parser with strict units, fallback in NMC mode, AQI endpoint fallback, no forecast suffix on main condition, short station label, empty tab state. Live HTML and independent AQI endpoint have not been exercised in CI; synthetic tests and public page structure only. Verify on GNOME 50 before main/release.

## Agent API 1.2 / 2.4
Implemented native bounded card rows, one-shot questions and token-scoped wait. Regression: choice, reply, deny, dismissal, expiry, immutable requests, stale action generation, invalid schema, private reply, early reply, wrong token, waiter disconnect/resume, retained result expiration. Real isolated session-bus integration uses simulated view callbacks, not live Shell UI. GNOME 50/Wayland visual and keyboard focus, narrow widths, DND, lock, close/reopen, power and manual approval UX still require live acceptance. Do not promote to stable until verified.
