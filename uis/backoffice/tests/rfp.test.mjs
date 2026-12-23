// Recepción de RFPs (/rfp): normalizadores, servicio con el cliente real y un transporte falso, y las
// sesiones de los hooks (actualización automática y subida), sin montar React. Los textos los prueba
// Jest en __tests__/utils/rfp-format.test.ts.

import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { createLiveSession, initialLiveState, liveReducer } from '../hooks/rfp-live-data.ts';
import { INITIAL_UPLOAD_STATE, createUploadSession, uploadReducer } from '../hooks/use-rfp-inbox.ts';
import { ApiAbortError, createApiClient } from '../lib/api-client.ts';
import { ACTIVE_POLL_MS, FAILED_POLL_MS, nextPollMs } from '../lib/rfp-format.ts';
import { UnexpectedResponseError, normalizeRfpTicket, normalizeRfpTicketList } from '../services/normalizers.ts';
import { RfpServiceError, createRfpService, precheckPdf } from '../services/rfp.service.ts';
import { BASE_URL, LEAK, hangingFetch, jsonResponse, offlineFetch, recordingFetch, textResponse } from './support/http-fakes.mjs';

const tick = () => new Promise((resolve) => setImmediate(resolve));
const TICKET_ID = '0a6b4f5e-3c1d-4f55-9a53-6f0d9b1c7e10';

function summary(overrides = {}) {
  return {
    ticket_id: TICKET_ID,
    original_filename: 'solicitud.pdf',
    status: 'analizando',
    pipeline: { state: 'queued', attempts: 0, error_cause: null, error_at: null },
    client_name: null,
    departments: [],
    handoff_p3_status: null,
    created_at: '2031-05-01T10:00:00Z',
    updated_at: '2031-05-01T10:00:00Z',
    ...overrides,
  };
}

const PENDING_DETAIL = {
  ...summary(),
  rfp_id: null,
  classification: null,
  document: null,
  metadata: null,
  department_sections: [],
  summary: null,
  handoff_status: null,
  last_run: null,
  last_response_run: null,
};

const COMPLETE_DETAIL = {
  ...PENDING_DETAIL,
  status: 'analisis_completo',
  pipeline: { state: null, attempts: 1, error_cause: null, error_at: null },
  client_name: 'Almendra Logística S.L.',
  departments: ['seleccion'],
  classification: { is_rfp: true, confidence: 0.98, reason: 'Pide una propuesta.' },
  document: {
    markdown_chars: 900,
    markdown_words: 140,
    markdown_tokens_estimated: 225,
    readability: { flesch_kincaid_grade: 11.2, gunning_fog: 12, flesch_reading_ease: 40.5 },
    readability_note: null,
  },
  metadata: {
    client_name: 'Almendra Logística S.L.',
    client_hq: 'España',
    currency: 'EUR',
    services_requested: ['Selección'],
    scope: [],
    deadline: null,
    budget_range: null,
  },
  department_sections: [
    {
      department_id: 'seleccion',
      name: 'Talent Selection Operations',
      owner: 'Javier Almeida',
      key_aspects: [{ aspect: 'roles', label: 'Roles a cubrir', value: '7 jefes de almacén', source_ids: ['F2'] }],
      open_questions: ['¿Qué plazo?'],
      source_excerpts: [{ id: 'F2', start: 10, end: 60, preview: 'Selección de 7 jefes de almacén' }],
      draft: null,
    },
  ],
  summary: {
    overview: 'Almendra pide selección.',
    workstreams: [{ department_id: 'seleccion', name: 'Talent Selection Operations', owner: 'Javier Almeida', request: 'Plan.', asks: [] }],
    open_questions: ['¿Presupuesto?'],
    conflicts: [{ topic: 'Moneda', description: 'Distinta.', values: [{ source: 'Sede', value: 'EUR' }] }],
    unmapped_requests: [{ request: 'Carretillas', reason: 'Nadie lo ofrece.' }],
  },
  handoff_status: 'pending',
  last_run: {
    run_id: TICKET_ID,
    attempt: 1,
    outcome: 'completed',
    started_at: '2031-05-01T10:00:00Z',
    finished_at: '2031-05-01T10:00:22.500Z',
    nodes: [{ name: 'convert', duration_ms: 1, ok: true }, { name: 'classify', duration_ms: 2, ok: true }],
    departments: ['seleccion'],
    llm_calls: 5,
  },
};

describe('normalizadores', () => {
  test('la lista y el detalle en curso', () => {
    assert.deepEqual(normalizeRfpTicketList([summary()]), [summary()]);
    assert.deepEqual(normalizeRfpTicketList([]), []);
    const detail = normalizeRfpTicket(PENDING_DETAIL);
    assert.equal(detail.summary, null);
    assert.equal(detail.last_run, null);
  });

  test('el análisis completo, sin los detalles internos', () => {
    const detail = normalizeRfpTicket(COMPLETE_DETAIL);
    assert.deepEqual(detail.last_run, { attempt: 1, duration_ms: 22_500, steps: 2, llm_calls: 5 });
    assert.deepEqual(detail.department_sections[0].source_excerpts, [{ id: 'F2', preview: 'Selección de 7 jefes de almacén' }]);
    assert.deepEqual(detail.summary, COMPLETE_DETAIL.summary);
    assert.equal('handoff_status' in detail, false);
  });

  test('un borrador con su evaluación, y uno que se está escribiendo', () => {
    const [section] = COMPLETE_DETAIL.department_sections;
    const evaluation = {
      department_id: 'seleccion',
      readability: { pass: false, score: null, details: 'El texto es demasiado corto.' },
      relevance: { pass: true, missing_aspects: [] },
      compliance: { pass: false, rule_ids: ['guarantee-90-days'], violations: ['Falta la garantía.'], checked_rule_ids: ['guarantee-90-days'] },
      overall_pass: false,
      feedback_for_generator: '- Falta la garantía.',
    };
    const draft = { section_status: 'needs_human_review', iteration: 3, max_iterations: 3, content: '<b>Hola</b>', evaluation, updated_at: null };
    const read = (value) => normalizeRfpTicket({ ...COMPLETE_DETAIL, department_sections: [{ ...section, draft: value }] }).department_sections[0].draft;
    const parsed = read(draft);
    assert.equal(parsed.content, '<b>Hola</b>');
    assert.deepEqual(parsed.evaluation.compliance, { pass: false, rule_ids: ['guarantee-90-days'], violations: ['Falta la garantía.'] });
    assert.equal('feedback_for_generator' in parsed.evaluation, false);
    assert.equal(read({ ...draft, section_status: 'generating', iteration: 1, content: null, evaluation: null }).content, null);
    for (const wrong of [{ ...draft, section_status: LEAK }, { ...draft, evaluation: { ...evaluation, compliance: LEAK } }]) {
      assert.throws(() => read(wrong), (error) => error instanceof UnexpectedResponseError && !error.message.includes(LEAK));
    }
  });

  test('rechaza lo que no cumple el contrato, sin repetir valores', () => {
    for (const body of [
      { ...COMPLETE_DETAIL, status: LEAK },
      { ...COMPLETE_DETAIL, departments: [LEAK] },
      { ...COMPLETE_DETAIL, pipeline: { state: 'failed', attempts: 1, error_cause: LEAK, error_at: null } },
      { ...COMPLETE_DETAIL, metadata: { ...COMPLETE_DETAIL.metadata, currency: LEAK } },
      { ...COMPLETE_DETAIL, summary: { ...COMPLETE_DETAIL.summary, open_questions: [1] } },
      { ...COMPLETE_DETAIL, last_run: { ...COMPLETE_DETAIL.last_run, finished_at: LEAK } },
      [COMPLETE_DETAIL],
      null,
    ]) {
      assert.throws(() => normalizeRfpTicket(body), (error) => {
        assert.ok(error instanceof UnexpectedResponseError);
        assert.doesNotMatch(error.message, new RegExp(LEAK));
        return true;
      });
    }
    assert.throws(() => normalizeRfpTicketList({ tickets: [] }), UnexpectedResponseError);
  });
});

// --- Servicio -------------------------------------------------------------------------------------

function clientWith(fetchImpl) {
  return createApiClient({ fetch: fetchImpl, getBaseUrl: () => BASE_URL, getToken: () => 'test-token' });
}

function serviceWith(makeResponse) {
  const transport = recordingFetch(makeResponse);
  return { service: createRfpService({ client: clientWith(transport.fetch), timeouts: { uploadMs: 1_000, readMs: 1_000 } }), transport };
}

const uiError = (kind) => (error) => {
  assert.ok(error instanceof RfpServiceError, error?.name);
  assert.deepEqual(error.uiError, { kind });
  assert.doesNotMatch(error.message, new RegExp(LEAK));
  return true;
};

const pdf = (name = 'solicitud.pdf') => new File(['%PDF-1.4'], name, { type: 'application/pdf' });

describe('servicio', () => {
  test('sube el PDF en `file` y devuelve el id del ticket', async () => {
    const { service, transport } = serviceWith(() => jsonResponse(202, { ticket_id: TICKET_ID, status: 'analizando' }));
    assert.equal(await service.uploadRfp(pdf()), TICKET_ID);
    const [call] = transport.calls;
    assert.equal(call.url, `${BASE_URL}/rfp/tickets`);
    assert.equal(call.init.method, 'POST');
    assert.equal(call.init.body.get('file').name, 'solicitud.pdf');
    assert.equal(call.init.headers.Authorization, 'Bearer test-token');
  });

  test('un archivo que no es PDF, o demasiado grande, no sale del navegador', async () => {
    const { service, transport } = serviceWith(() => jsonResponse(202, {}));
    await assert.rejects(service.uploadRfp(pdf('solicitud.docx')), uiError('not_a_pdf'));
    assert.equal(transport.calls.length, 0);
    assert.deepEqual(precheckPdf({ name: 'A.PDF', size: 2 * 1024 * 1024 }), { kind: 'file_too_large' });
    assert.equal(precheckPdf({ name: 'A.PDF', size: 1000 }), null);
  });

  test('lee la lista y el detalle', async () => {
    const list = serviceWith(() => jsonResponse(200, [summary()]));
    assert.equal((await list.service.listRfpTickets()).length, 1);
    const detail = serviceWith(() => jsonResponse(200, COMPLETE_DETAIL));
    assert.equal((await detail.service.getRfpTicket(TICKET_ID)).client_name, 'Almendra Logística S.L.');
    assert.equal(detail.transport.calls[0].url, `${BASE_URL}/rfp/tickets/${TICKET_ID}`);
  });

  for (const [status, kind] of [
    [400, 'invalid_pdf'], [413, 'file_too_large'], [415, 'not_a_pdf'], [404, 'not_found'], [422, 'not_found'],
    [401, 'session_expired'], [503, 'unavailable'], [500, 'server_error'], [418, 'unexpected_response'],
  ]) {
    test(`${status} → ${kind}, sin el detalle de la API`, async () => {
      const { service } = serviceWith(() => jsonResponse(status, { detail: LEAK, code: 'x' }));
      await assert.rejects(service.getRfpTicket(TICKET_ID), uiError(kind));
    });
  }

  test('red, timeout y cuerpos ilegibles', async () => {
    const offline = createRfpService({ client: clientWith(offlineFetch()) });
    await assert.rejects(offline.listRfpTickets(), uiError('network'));
    const slow = createRfpService({ client: clientWith(hangingFetch()), timeouts: { uploadMs: 10, readMs: 10 } });
    await assert.rejects(slow.listRfpTickets(), uiError('timeout'));
    const { service } = serviceWith(() => textResponse(200, LEAK));
    await assert.rejects(service.listRfpTickets(), uiError('unexpected_response'));
  });
});

// --- Actualización automática --------------------------------------------------------------------------

function fakeClock() {
  const timers = new Map();
  let next = 1;
  return {
    timers,
    setTimer: (callback, ms) => {
      timers.set(next, { callback, ms });
      return next++;
    },
    clearTimer: (id) => timers.delete(id),
    async fire() {
      const [[id, timer]] = timers;
      timers.delete(id);
      timer.callback();
      await tick();
    },
  };
}

function live(read) {
  const clock = fakeClock();
  const box = { state: initialLiveState() };
  const session = createLiveSession((action) => { box.state = liveReducer(box.state, action); }, { read, nextDelayMs: nextPollMs }, clock);
  return { clock, box, session };
}

const waits = (clock) => [...clock.timers.values()].map((timer) => timer.ms);
const failed = summary({ pipeline: { state: 'failed', attempts: 4, error_cause: 'timeout', error_at: null } });
const done = summary({ status: 'descartado', pipeline: { state: null, attempts: 1, error_cause: null, error_at: null } });

describe('la bandeja se actualiza sola', () => {
  test('mientras haya un análisis pendiente, y para cuando terminan todos', async () => {
    const answers = [[summary(), done], [done, done]];
    const { clock, box, session } = live(async () => answers.shift());
    session.activate();
    await tick();
    assert.deepEqual(waits(clock), [ACTIVE_POLL_MS]);
    await clock.fire();
    assert.deepEqual(box.state, { data: [done, done], loading: false, error: null });
    assert.equal(clock.timers.size, 0);
  });

  test('un análisis fallido se consulta más despacio: solo cambia si lo reprocesan', async () => {
    const { clock, session } = live(async () => [failed, done]);
    session.activate();
    await tick();
    assert.deepEqual(waits(clock), [FAILED_POLL_MS]);
  });

  test('un fallo al actualizar conserva la lista y sigue intentándolo', async () => {
    const answers = [async () => [summary()], async () => { throw new RfpServiceError({ kind: 'network' }); }];
    const { clock, box, session } = live(() => answers.shift()());
    session.activate();
    await tick();
    await clock.fire();
    assert.equal(box.state.data.length, 1);
    assert.deepEqual(box.state.error, { kind: 'network' });
    assert.deepEqual(waits(clock), [FAILED_POLL_MS]);
  });

  test('sin datos espera a «Reintentar», y con la sesión caducada no insiste', async () => {
    const { clock, box, session } = live(async () => { throw new RfpServiceError({ kind: 'unavailable' }); });
    session.activate();
    await tick();
    assert.equal(clock.timers.size, 0);
    assert.deepEqual(box.state.error, { kind: 'unavailable' });
    const answers = [async () => [summary()], async () => { throw new RfpServiceError({ kind: 'session_expired' }); }];
    const expired = live(() => answers.shift()());
    expired.session.activate();
    await tick();
    await expired.clock.fire();
    assert.equal(expired.clock.timers.size, 0);
  });

  test('al salir se cancela la petición y la espera; una respuesta tardía se descarta', async () => {
    const signals = [];
    let answer;
    const { clock, box, session } = live(({ signal }) => {
      signals.push(signal);
      return new Promise((resolve) => { answer = resolve; });
    });
    session.activate();
    session.dispose();
    answer([summary()]);
    await tick();
    assert.equal(signals[0].aborted, true);
    assert.equal(box.state.data, null);
    assert.equal(clock.timers.size, 0);
  });
});

// --- Subida -----------------------------------------------------------------------------------------------

describe('subida de varios PDF', () => {
  function uploader(upload) {
    const box = { state: INITIAL_UPLOAD_STATE, uploaded: 0 };
    const session = createUploadSession((action) => { box.state = uploadReducer(box.state, action); }, {
      upload,
      onUploaded: () => { box.uploaded += 1; },
    });
    session.activate();
    return { box, session };
  }

  test('uno rechazado no impide subir los demás', async () => {
    const { box, session } = uploader(async (file) => {
      if (file.name === 'b.pdf') throw new RfpServiceError({ kind: 'invalid_pdf' });
      return `ticket-${file.name}`;
    });
    await session.upload([pdf('a.pdf'), pdf('b.pdf'), pdf('c.pdf')]);
    assert.equal(box.state.uploading, null);
    assert.equal(box.uploaded, 2);
    assert.deepEqual(box.state.results.map((item) => [item.filename, item.ticketId, item.error?.kind ?? null]), [
      ['a.pdf', 'ticket-a.pdf', null], ['b.pdf', null, 'invalid_pdf'], ['c.pdf', 'ticket-c.pdf', null],
    ]);
  });

  test('un segundo envío se ignora mientras hay otro en curso; al salir se cancela', async () => {
    const started = [];
    const { box, session } = uploader((file, { signal }) => {
      started.push(file.name);
      return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(new ApiAbortError())));
    });
    const first = session.upload([pdf('a.pdf'), pdf('b.pdf')]);
    await session.upload([pdf('c.pdf')]);
    assert.deepEqual(started, ['a.pdf']);
    assert.equal(box.state.uploading, 'a.pdf');
    session.dispose();
    await first;
    assert.deepEqual(started, ['a.pdf']);
    assert.deepEqual(box.state.results, []);
  });
});
