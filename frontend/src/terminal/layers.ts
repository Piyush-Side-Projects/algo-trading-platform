// Chart overlay layers and the analysis defaults the cockpit sends to /api/analysis.
import type { Layers } from "../components/StructureChart";
import type { ParamSpec, Pattern } from "../types";

const PATTERNS: Pattern[] = ["bullish_marubozu", "bearish_marubozu", "doji", "hammer", "inverted_hammer", "bullish_engulfing", "bearish_engulfing"];

// Every layer off: the overlay toggles switch on only what they ask for.
export const NO_LAYERS: Layers = {
  externalSwings: false, externalEvents: false, internalSwings: false, internalEvents: false, realignments: false,
  patterns: Object.fromEntries(PATTERNS.map((p) => [p, false])) as Record<Pattern, boolean>,
  volume: false, minLevel: "intermediate", pullbacks: false, confirmation: false,
  activePools: false, takenPools: false, sweeps: false, roundNumbers: false,
  orderBlocks: false, obCandidates: false, usedOrderBlocks: false,
  fvgs: false, usedFvgs: false, weakFvgs: false, confluence: false,
  volumeProfile: false, volumeTags: false,
  sessions: false, openingRange: false, prevDay: false, sweepSetups: false,
  absorption: false, flowReactions: false, commitment: false,
  sdZones: false, usedSdZones: false, sdSetups: false, cfGrades: false, cfAll: false,
  premiumDiscount: false, pastRanges: false, inducement: false, breaks: false, breakers: false, amd: false, ote: false, plan: false, keyLevels: false,
};

export const defaults = (specs: ParamSpec[]) => Object.fromEntries(specs.map((s) => [s.name, s.default]));
