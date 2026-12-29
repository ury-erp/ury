import { describe, expect, it } from 'vitest';

const sources = import.meta.glob('./**/*.{ts,tsx}', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;

const FORBIDDEN_MODULE = /(^axios$|^frappe-js-sdk|(^|\/)lib\/(order-api|invoice-api|payment[\w-]*|print)(\.tsx?)?$)/;
const REGISTER_API = /(^|\/)lib\/register-api(\.ts)?$/;
const IMPORT = /\b(import|export)\s+(type\s+)?([\w*{}\s,$]+?)\s+from\s+['"]([^'"]+)['"]|\bimport\s*\(?\s*['"]([^'"]+)['"]/g;

/** Modes are layouts only: server writes go through the engine hooks. */
function violations(file: string, source: string): string[] {
  const code = source.replace(/\/\*[\s\S]*?\*\/|(^|\s)\/\/.*$/gm, '$1');
  const found: string[] = [];
  if (/\bfetch\s*\(|\bXMLHttpRequest\b|\bcall\s*\.\s*(get|post|put|delete)\b/.test(code)) {
    found.push('direct request');
  }
  for (const [, , typeOnly, clause = '', from, bare] of code.matchAll(IMPORT)) {
    const module = from ?? bare;
    if (typeOnly) continue;
    const named = /^\{([\s\S]*)\}$/.exec(clause.trim())?.[1]
      .split(',')
      .map((part) => part.trim())
      .filter((part) => part && !part.startsWith('type '))
      .map((part) => part.split(/\s+as\s+/)[0]);
    if (FORBIDDEN_MODULE.test(module)) found.push(module);
    if (named?.includes('call')) found.push(`call from ${module}`);
    if (REGISTER_API.test(module)) {
      const allowed = file.startsWith('./tiles/') && named?.every((name) => name === 'saveTileLayout');
      if (!allowed) found.push(module);
    }
  }
  return found;
}

describe('POS modes', () => {
  it('do not talk to the server directly', () => {
    const bad = Object.entries(sources)
      .filter(([file]) => !/\.test\.tsx?$/.test(file))
      .flatMap(([file, source]) => violations(file, source).map((v) => `${file}: ${v}`));
    expect(bad).toEqual([]);
  });

  it.each([
    "import { call } from '@ury/core';",
    "import axios from 'axios';",
    "import { syncOrder } from '../../../lib/order-api';",
    "import {\n  makeInvoice,\n} from '@/lib/invoice-api';",
    "import * as pay from '../../../lib/payment-api';",
    "const p = await import('../../../lib/print');",
    "import { previewOrderTotals } from '../../../lib/register-api';",
    "fetch('/api/method/x')",
  ])('catches %s', (source) => {
    expect(violations('./classic/index.tsx', source)).not.toEqual([]);
  });

  it('lets Tiles, and only Tiles, save its layout', () => {
    const source = "import { saveTileLayout, type TileLayout } from '../../../lib/register-api';";
    expect(violations('./tiles/index.tsx', source)).toEqual([]);
    expect(violations('./floor/index.tsx', source)).not.toEqual([]);
  });

  it('allows type imports', () => {
    expect(violations('./floor/index.tsx', "import type { POSInvoice } from '../../../lib/order-api';")).toEqual([]);
  });
});
