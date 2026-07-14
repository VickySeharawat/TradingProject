import { describe, expect, it, vi, afterEach } from "vitest";
import {
  archiveStrategyBuilder,
  backtestStrategyBuilder,
  cloneStrategyBuilder,
  compareStrategyBuilder,
  engageLiveKillSwitch,
  initializeStrategyTestnet,
  loadStrategyBuilderSchema,
  loadStrategyTemplates,
  loadStrategyPaperStatus,
  loadStrategyTestnetStatus,
  migrateStrategyBuilderV2,
  openStrategyBuilderPreviewStream,
  previewStrategyBuilder,
  replayStrategyBuilder,
  runLiveGuardHeartbeat,
  saveStrategyBuilder,
  saveStrategyProfile,
  startStrategyPaperRunner,
  startStrategyTestnet,
  stopStrategyPaperRunner,
  walkForwardStrategyBuilder,
} from "../features/strategy-builder/api";

describe("strategy-builder api", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("posts strategy builder actions to stable service endpoints", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ ok: true }),
    });

    await saveStrategyProfile("http://127.0.0.1:8766", { profiles: {} });
    await saveStrategyBuilder("http://127.0.0.1:8766", { id: "s1" }, false);
    await previewStrategyBuilder("http://127.0.0.1:8766");
    await replayStrategyBuilder("http://127.0.0.1:8766", { id: "s1" }, "ETHUSD", 4);
    await compareStrategyBuilder("http://127.0.0.1:8766", { id: "s1" }, "ETHUSD", "mid", 3);
    await backtestStrategyBuilder("http://127.0.0.1:8766", { id: "s1" }, "ETHUSD", "worst", 3);
    await walkForwardStrategyBuilder("http://127.0.0.1:8766", { id: "s1" }, "ETHUSD", 8, "mid", 3);
    await cloneStrategyBuilder("http://127.0.0.1:8766", "s1", "s2", "Copy");
    await archiveStrategyBuilder("http://127.0.0.1:8766", "s2");
    await migrateStrategyBuilderV2("http://127.0.0.1:8766", { id: "s1" }, false);
    await loadStrategyTemplates("http://127.0.0.1:8766");
    await loadStrategyPaperStatus("http://127.0.0.1:8766");
    await startStrategyPaperRunner("http://127.0.0.1:8766");
    await stopStrategyPaperRunner("http://127.0.0.1:8766");
    await loadStrategyTestnetStatus("http://127.0.0.1:8766");
    await startStrategyTestnet("http://127.0.0.1:8766", false);
    await initializeStrategyTestnet("http://127.0.0.1:8766", false);
    await runLiveGuardHeartbeat("http://127.0.0.1:8766");
    await engageLiveKillSwitch("http://127.0.0.1:8766");

    expect(fetchSpy.mock.calls.map(([url]) => url)).toEqual([
      "http://127.0.0.1:8766/strategy-profile",
      "http://127.0.0.1:8766/strategy-builder",
      "http://127.0.0.1:8766/strategy-builder/preview",
      "http://127.0.0.1:8766/strategy-builder/replay",
      "http://127.0.0.1:8766/strategy-builder/compare",
      "http://127.0.0.1:8766/strategy-builder/backtest",
      "http://127.0.0.1:8766/strategy-builder/walk-forward",
      "http://127.0.0.1:8766/strategy-builder/clone",
      "http://127.0.0.1:8766/strategy-builder/archive",
      "http://127.0.0.1:8766/strategy-builder/migrate-v2",
      "http://127.0.0.1:8766/strategy-builder/templates",
      "http://127.0.0.1:8766/strategy-builder/paper",
      "http://127.0.0.1:8766/strategy-builder/paper/start",
      "http://127.0.0.1:8766/strategy-builder/paper/stop",
      "http://127.0.0.1:8766/strategy-builder/testnet",
      "http://127.0.0.1:8766/strategy-builder/testnet/start",
      "http://127.0.0.1:8766/strategy-builder/testnet/init",
      "http://127.0.0.1:8766/live-guard/heartbeat",
      "http://127.0.0.1:8766/live-guard/kill-switch",
    ]);
    expect(JSON.parse(fetchSpy.mock.calls[1][1].body)).toEqual({ strategy: { id: "s1" }, activate: false });
    expect(JSON.parse(fetchSpy.mock.calls[3][1].body)).toEqual({ strategy: { id: "s1" }, source: "stored_candles", symbol: "ETHUSD", index: 4 });
    expect(JSON.parse(fetchSpy.mock.calls[4][1].body)).toEqual({
      strategy: { id: "s1" },
      source: "stored_candles",
      symbol: "ETHUSD",
      fill_mode: "mid",
      funding_bps: 3,
      grid: { minimum_score: [50, 60, 70], fill_mode: ["mid", "worst"] },
    });
    expect(JSON.parse(fetchSpy.mock.calls[5][1].body)).toEqual({ strategy: { id: "s1" }, source: "stored_candles", symbol: "ETHUSD", fill_mode: "worst", funding_bps: 3 });
    expect(JSON.parse(fetchSpy.mock.calls[6][1].body)).toEqual({ strategy: { id: "s1" }, source: "stored_candles", symbol: "ETHUSD", window_size: 8, fill_mode: "mid", funding_bps: 3 });
  });

  it("loads strategy builder schema metadata from the service", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ schema_version: "strategy_builder.v2" }),
    });

    const schema = await loadStrategyBuilderSchema("http://127.0.0.1:8766");

    expect(schema.schema_version).toBe("strategy_builder.v2");
    expect(fetchSpy.mock.calls[0][0]).toBe("http://127.0.0.1:8766/strategy-builder/schema");
  });

  it("opens the strategy preview SSE stream with a symbol query", () => {
    const created = [];
    const OriginalEventSource = globalThis.EventSource;
    globalThis.EventSource = class {
      constructor(url) {
        this.url = url;
        created.push(url);
      }
    };

    openStrategyBuilderPreviewStream("http://127.0.0.1:8766", "ETHUSD");

    expect(created).toEqual(["http://127.0.0.1:8766/strategy-builder/events?symbol=ETHUSD"]);
    globalThis.EventSource = OriginalEventSource;
  });
});
