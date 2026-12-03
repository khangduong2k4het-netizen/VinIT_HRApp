/**
 * Types generated from the backend's OpenAPI document (plan 6.2).
 *
 * `api.gen.ts` is generated: never edit it by hand. After changing a backend request or response model:
 *   cd backend && python scripts/export_openapi.py
 *   cd frontend && npm run gen:types
 * and commit `openapi.json` and `api.gen.ts` with the change. CI fails when either is out of date.
 *
 * Prefer these over the hand-written types in `types/index.ts`, which are being replaced gradually.
 */
import type { components, paths } from './api.gen';

export type { components, paths };

/** A response or request model by its backend name, e.g. `Schema<'PositionWorkspace'>`. */
export type Schema<Name extends keyof components['schemas']> = components['schemas'][Name];
