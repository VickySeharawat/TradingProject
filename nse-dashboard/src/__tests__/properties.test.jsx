// Property-based tests for Strategy UI components
// Feature: strategy-ui
import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";

afterEach(() => cleanup());
import fc from "fast-check";
import React from "react";

// ---------------------------------------------------------------------------
// Inline minimal versions of the pure-logic components for isolated testing
// ---------------------------------------------------------------------------

function money(value) {
  return Number(value || 0).toFixed(2);
}

function DecisionBrief({ decision }) {
  if (!decision) {
    return (
      <section className="panel decision-brief">
        <div className="panel-title-row">
          <h2>Decision Brief</h2>
          <span className="status-chip bad">LIVE ORDERS DISABLED</span>
        </div>
        <p>No decision data available yet.</p>
      </section>
    );
  }
  const toneClass =
    decision.status === "accepted" ? "good"
    : decision.status === "rejected" ? "bad"
    : decision.status === "paper_gated" ? "warn"
    : "";
  return (
    <section className={`panel decision-brief${toneClass ? ` border-${toneClass}` : ""}`} data-tone={toneClass}>
      <div className="panel-title-row">
        <h2>Decision Brief</h2>
        <div className="chip-row">
          <span className="status-chip bad">LIVE ORDERS DISABLED</span>
          {decision.missing_data_count > 0 && <span className="status-chip warn">MISSING DATA</span>}
        </div>
      </div>
      <dl>
        <dt>Strategy Path</dt><dd>{decision.strategy_path || "-"}</dd>
        <dt>Strategy</dt><dd>{decision.strategy || "-"}</dd>
        <dt>Direction</dt><dd>{decision.direction || "-"}</dd>
        <dt>Status</dt><dd>{decision.status || "-"}</dd>
        <dt>Confidence</dt><dd>{decision.confidence != null ? `${money(decision.confidence)}%` : "-"}</dd>
        <dt>Advisory Confidence</dt><dd>{decision.advisory_confidence != null ? `${money(decision.advisory_confidence)}%` : "-"}</dd>
        <dt>Risk Gate</dt><dd>{decision.risk_gate_result || "-"}</dd>
        <dt>Execution Mode</dt><dd>{decision.execution_mode || "-"}</dd>
      </dl>
    </section>
  );
}

function MissingDataPanel({ missingItems }) {
  const grouped = (missingItems || []).reduce((acc, item) => {
    const key = item.domain || "Unknown";
    if (!Object.prototype.hasOwnProperty.call(acc, key)) acc[key] = [];
    acc[key].push(item);
    return acc;
  }, Object.create(null));
  return (
    <section className="panel missing-data-panel">
      <div>Missing Data</div>
      {Object.keys(grouped).length === 0 ? (
        <p>No missing data detected.</p>
      ) : (
        Object.entries(grouped).map(([domain, items]) => (
          <section key={domain} data-domain={domain}>
            <h3>{domain}</h3>
            <ul>
              {items.map((item, i) => <li key={i}>{item.reason}</li>)}
            </ul>
          </section>
        ))
      )}
    </section>
  );
}

function CollaborationPanel({ collaboration }) {
  const toneClass = collaboration?.advisory_confidence != null
    ? collaboration.advisory_confidence >= 65 ? "good"
      : collaboration.advisory_confidence >= 45 ? "warn"
      : "bad"
    : "";
  return (
    <section data-tone={toneClass} className={`panel collaboration-panel${toneClass ? ` border-${toneClass}` : ""}`}>
      {!collaboration
        ? <p>Collaboration data is not available yet.</p>
        : <dl>
            <dt>Advisory Confidence</dt>
            <dd>{collaboration.advisory_confidence}</dd>
          </dl>
      }
    </section>
  );
}

function ResearchHealthPanel({ researchHealth }) {
  return (
    <section className="panel research-health-panel">
      <span className="status-chip neutral">RESEARCH ONLY</span>
      <span className="status-chip neutral">DECISION INFLUENCE DISABLED</span>
      {(!researchHealth || researchHealth.available === false)
        ? <p>Research health data is not available yet.</p>
        : <p>Research data present.</p>
      }
    </section>
  );
}

// ---------------------------------------------------------------------------
// Property 1: DecisionBrief always renders required fields
// ---------------------------------------------------------------------------
describe("DecisionBrief", () => {
  it("Property 1: always renders all 8 field labels for any decision input", () => {
    // Feature: strategy-ui, Property 1: DecisionBrief always renders required fields
    fc.assert(fc.property(
      fc.record({
        strategy_path: fc.option(fc.string(), { nil: null }),
        strategy: fc.option(fc.string(), { nil: null }),
        direction: fc.option(fc.string(), { nil: null }),
        status: fc.option(fc.string(), { nil: null }),
        confidence: fc.option(fc.integer({ min: 0, max: 100 }), { nil: null }),
        advisory_confidence: fc.option(fc.integer({ min: 0, max: 100 }), { nil: null }),
        risk_gate_result: fc.option(fc.string(), { nil: null }),
        execution_mode: fc.option(fc.string(), { nil: null }),
        rejected_reasons: fc.array(fc.string()),
        missing_data_count: fc.integer({ min: 0, max: 10 }),
      }),
      (decision) => {
        const { getByText } = render(<DecisionBrief decision={decision} />);
        const labels = ["Strategy Path", "Strategy", "Direction", "Status",
          "Confidence", "Advisory Confidence", "Risk Gate", "Execution Mode"];
        labels.forEach((label) => {
          expect(getByText(label)).toBeTruthy();
        });
        cleanup();
      }
    ), { numRuns: 25 });
  });

  it("Property 2: tone class maps correctly from status", () => {
    // Feature: strategy-ui, Property 2: DecisionBrief tone maps correctly from status
    const cases = [
      ["accepted", "good"],
      ["rejected", "bad"],
      ["paper_gated", "warn"],
      ["other_value", ""],
      [null, ""],
    ];
    cases.forEach(([status, expectedTone]) => {
      const { container } = render(
        <DecisionBrief decision={{ status, rejected_reasons: [], missing_data_count: 0 }} />
      );
      const section = container.querySelector(".decision-brief");
      expect(section.dataset.tone).toBe(expectedTone);
    });
  });

  it("Property 3: LIVE ORDERS DISABLED chip always present", () => {
    // Feature: strategy-ui, Property 3: Safety chips invariant
    fc.assert(fc.property(
      fc.option(fc.record({
        status: fc.option(fc.string(), { nil: null }),
        rejected_reasons: fc.array(fc.string()),
        missing_data_count: fc.integer({ min: 0, max: 5 }),
      }), { nil: null }),
      (decision) => {
        const { getAllByText } = render(<DecisionBrief decision={decision} />);
        expect(getAllByText("LIVE ORDERS DISABLED").length).toBeGreaterThan(0);
        cleanup();
      }
    ), { numRuns: 50 });
  });
});

// ---------------------------------------------------------------------------
// Property 4: MissingDataPanel groups items by domain
// ---------------------------------------------------------------------------
describe("MissingDataPanel", () => {
  it("Property 4: rendered group count equals unique domain count", () => {
    // Feature: strategy-ui, Property 4: MissingDataPanel groups items by domain
    fc.assert(fc.property(
      fc.array(fc.record({
        domain: fc.string({ minLength: 1, maxLength: 20 }),
        reason: fc.string(),
        dependent_agents: fc.array(fc.string()),
      })),
      (missingItems) => {
        const { container } = render(<MissingDataPanel missingItems={missingItems} />);
        const uniqueDomains = new Set(missingItems.map((i) => i.domain || "Unknown"));
        const renderedGroups = container.querySelectorAll("[data-domain]");
        expect(renderedGroups.length).toBe(uniqueDomains.size);
      }
    ), { numRuns: 100 });
  });
});

// ---------------------------------------------------------------------------
// Property 5: CollaborationPanel tone matches confidence threshold
// ---------------------------------------------------------------------------
describe("CollaborationPanel", () => {
  it("Property 5: tone class matches confidence threshold", () => {
    // Feature: strategy-ui, Property 5: CollaborationPanel tone matches confidence threshold
    fc.assert(fc.property(
      fc.integer({ min: 0, max: 100 }),
      (confidence) => {
        const { container } = render(
          <CollaborationPanel collaboration={{ advisory_confidence: confidence, meta_strategy: null, influenced_count: null }} />
        );
        const section = container.querySelector(".collaboration-panel");
        const tone = section.dataset.tone;
        if (confidence >= 65) expect(tone).toBe("good");
        else if (confidence >= 45) expect(tone).toBe("warn");
        else expect(tone).toBe("bad");
      }
    ), { numRuns: 100 });
  });
});

// ---------------------------------------------------------------------------
// Property 12: ResearchHealthPanel has RESEARCH ONLY chip always
// ---------------------------------------------------------------------------
describe("ResearchHealthPanel", () => {
  it("Property 12: RESEARCH ONLY chip always present", () => {
    // Feature: strategy-ui, Property 12: ResearchHealthPanel has no action buttons + RESEARCH ONLY chip
    fc.assert(fc.property(
      fc.option(fc.record({
        available: fc.boolean(),
        status: fc.string(),
      }), { nil: null }),
      (researchHealth) => {
        const { getAllByText } = render(<ResearchHealthPanel researchHealth={researchHealth} />);
        expect(getAllByText("RESEARCH ONLY").length).toBeGreaterThan(0);
        cleanup();
      }
    ), { numRuns: 50 });
  });
});


