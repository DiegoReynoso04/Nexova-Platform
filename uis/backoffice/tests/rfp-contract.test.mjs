// El vocabulario de /rfp en el frontend (types/rfp.ts, lib/rfp-format.ts) coincide con el compartido
// por la API y el pipeline (packages/shared/nexova_shared/rfp/vocabulary.py), y sus páginas están
// protegidas por el guard.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, test } from 'node:test';

import { routeAccess } from '../lib/auth-routes.ts';
import { DEPARTMENT_NAMES, RULE_LABELS } from '../lib/rfp-format.ts';
import { RFP_PATH, rfpTicketHref } from '../lib/rfp-routes.ts';
import {
  CLIENT_HQS, DEPARTMENT_IDS, FAILURE_CAUSES, PIPELINE_STATES, RESPONSE_HANDOFF_STATUSES, RFP_CURRENCIES, SECTION_STATUSES, TICKET_STATUSES,
} from '../types/rfp.ts';

const VOCABULARY = readFileSync(new URL('../../../packages/shared/nexova_shared/rfp/vocabulary.py', import.meta.url), 'utf8').replaceAll('\r\n', '\n');

function sharedEnum(name) {
  const start = VOCABULARY.indexOf(`class ${name}(StrEnum):`);
  assert.ok(start >= 0, `${name} not found in vocabulary.py`);
  const block = VOCABULARY.slice(start).split('\n\n\n')[0];
  return [...block.matchAll(/^ {4}[A-Z_]+ = "([^"]+)"$/gm)].map((match) => match[1]);
}

describe('vocabulario de /rfp = nexova_shared.rfp', () => {
  for (const [name, values] of [
    ['TicketStatus', TICKET_STATUSES],
    ['SectionStatus', SECTION_STATUSES],
    ['PipelineState', PIPELINE_STATES],
    ['ResponseHandoffStatus', RESPONSE_HANDOFF_STATUSES],
    ['FailureCause', FAILURE_CAUSES],
    ['DepartmentId', DEPARTMENT_IDS],
    ['ClientHq', CLIENT_HQS],
    ['Currency', RFP_CURRENCIES],
  ]) {
    test(name, () => assert.deepEqual([...values], sharedEnum(name)));
  }

  test('nombres de los departamentos', () => {
    const names = [...VOCABULARY.matchAll(/^ {8}name="([^"]+)",$/gm)].map((match) => match[1]);
    assert.deepEqual(Object.values(DEPARTMENT_NAMES), names);
  });
});

test('cada regla del evaluador de cumplimiento tiene su etiqueta', () => {
  const source = readFileSync(new URL('../../../data/pipelines/rfp_response/compliance.py', import.meta.url), 'utf8');
  const rules = [...source.matchAll(/^ {4}Rule\("([^"]+)"/gm)].map((match) => match[1]);
  assert.equal(rules.length, 6);
  assert.deepEqual(Object.keys(RULE_LABELS), rules);
});

test('la bandeja y el detalle son rutas protegidas', () => {
  const protectedAccess = routeAccess('/suppliers');
  assert.equal(routeAccess(RFP_PATH), protectedAccess);
  assert.equal(routeAccess(rfpTicketHref('0a6b4f5e-3c1d-4f55-9a53-6f0d9b1c7e10')), protectedAccess);
  assert.equal(rfpTicketHref('a/b'), '/rfp/a%2Fb');
});
