import { describe, expect, it } from 'vitest';
import en from './locales/en.json';

const sources = import.meta.glob('../{register,components,pages,lib,store}/**/*.{ts,tsx}', {
	query: '?raw',
	import: 'default',
	eager: true,
}) as Record<string, string>;

const has = (key: string) =>
	['', '_one', '_other'].some(
		(suffix) =>
			typeof `${key}${suffix}`
				.split('.')
				.reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], en) === 'string',
	);

describe('translation keys used in code', () => {
	it('all exist in en.json, because t() shows the raw key when one is missing', () => {
		const missing = new Set<string>();
		for (const [file, source] of Object.entries(sources)) {
			if (/\.test\.tsx?$/.test(file)) continue;
			for (const [, key] of source.matchAll(/\bt\(\s*['"]([\w-]+(?:\.[\w-]+)+)['"]/g)) {
				if (!has(key)) missing.add(`${key} (${file})`);
			}
		}
		expect([...missing]).toEqual([]);
	});
});
