# No-Scroll Workstation Architecture

## Product rule

At supported native viewports, the application document and active workspace do not scroll. Users move between bounded tasks through tabs, pagination, record selection, and focused editors.

## Supported reference viewports

- Desktop baseline: 1366 × 768
- Larger desktop: 1440 × 900
- Mobile baseline: 430 × 900

The interface also remains usable at narrower widths through mobile-specific navigation and one-panel-at-a-time layouts.

## Navigation model

Only two navigation levels may be visible at once:

1. Primary application tabs
2. Local tabs for the selected application area

Primary areas:

```text
Overview | Strategies | Test Lab | Paper Trading | Decisions | Positions
```

Strategy Builder local tabs:

```text
Basics | Filters | Entry | Risk | Exit | Review
```

Other areas use task-specific local tabs. Long lists are paginated rather than allowed to grow vertically.

## Layout contract

The workstation owns the viewport:

- Fixed global header
- Primary navigation
- Context/action bar
- Optional local tab bar
- Flexible bounded content region
- Optional fixed action footer

The active screen must not create document overflow, nested vertical scroll regions, horizontally scrolling tab strips, or clipped interactive controls.

## Builder design

The Strategy Studio is purpose-built rather than a wrapper around the previous monolithic editor.

- Basics: compact market and session definition
- Filters: paginated readable rules with a contextual editor
- Entry: setup and trigger rules plus execution timing
- Risk: position limits, stop configuration, and safety limits
- Exit: target, protection, and forced-exit tabs
- Review: summary, readiness, preview, and ordered next actions

## Accessibility

Tabs use semantic `tablist`, `tab`, and `tabpanel` relationships. Focus remains visible. Mobile uses a bounded primary navigation and full-width focused panels. Controls must remain operable with keyboard and touch input.

## Automated release gate

Playwright checks desktop and mobile layouts across every primary route, local tab, and Builder step. It fails when:

- `scrollHeight` exceeds `clientHeight`
- `scrollWidth` exceeds `clientWidth`
- a structural workspace has unexpected scrolling
- an interactive control is clipped outside the viewport

Browser tests are located in:

```text
dashboard/e2e/workstation-no-scroll.spec.js
nse-dashboard/e2e/nse-dashboard.spec.js
```
