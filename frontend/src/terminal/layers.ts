// The analysis defaults the cockpit sends to /api/analysis.
import type { ParamSpec } from "../types";

export const defaults = (specs: ParamSpec[]) => Object.fromEntries(specs.map((s) => [s.name, s.default]));
